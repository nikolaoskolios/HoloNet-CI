"""A small boolean query language for filtering TestResults.

Grammar (AND binds tighter than OR; parentheses override):

    expr       := or_expr
    or_expr    := and_expr (OR and_expr)*
    and_expr   := term (AND term)*
    term       := condition | "(" or_expr ")"
    condition  := FIELD OP VALUE
    OP         := "=" | "==" | "!=" | "<" | "<=" | ">" | ">=" | "~"
    VALUE      := "quoted string" | number

Fields:
    build, build_type          strings        (~ means case-insensitive "contains")
    test_date                  "YYYY-MM-DD"
    overall_test_rate          number
    <test name>                that test's pass rate (e.g. OCC-Check-DSP > 90)
    <test name>.<metric>       metric is total, failed, errors, skipped or pass_rate

A build where the referenced test has not reported yields NULL, so it never
matches the condition (not even with !=).

Examples:
    overall_test_rate < 92 AND OCC-Check-DSP.failed > 0
    build ~ "release" AND (OCC-Check-WBM < 50 OR OCC-Check-DSP < 50)

Field names are checked against a fixed whitelist (the base fields plus the
names in config/tests.json) and values are bound parameters, never interpolated
into SQL, so parsing user-supplied text is not an injection vector.
"""
import operator
import re
from datetime import date

from sqlalchemy import Float, and_, func, or_

from .models import TestResults
from .test_config import KNOWN_TEST_NAMES

MAX_QUERY_LENGTH = 500
MAX_NESTING_DEPTH = 10

TEST_METRICS = ('total', 'failed', 'errors', 'skipped', 'pass_rate')

# field name -> (value kind, column)
BASE_FIELDS = {
    'build': ('str', TestResults.build),
    'build_type': ('str', TestResults.build_type),
    'test_date': ('date', TestResults.test_date),
    'overall_test_rate': ('float', TestResults.overall_test_rate),
}

_COMPARISONS = {
    '=': operator.eq, '==': operator.eq, '!=': operator.ne,
    '<': operator.lt, '<=': operator.le, '>': operator.gt, '>=': operator.ge,
}

_TOKEN_RE = re.compile(r'''
    \s*(?:
        (?P<LPAREN>\()
      | (?P<RPAREN>\))
      | (?P<AND>(?i:AND)(?=\s|\())
      | (?P<OR>(?i:OR)(?=\s|\())
      | (?P<OP><=|>=|!=|==|=|<|>|~)
      | (?P<STRING>"(?:[^"\\]|\\.)*")
      | (?P<NUMBER>-?\d+(?:\.\d+)?(?![\w.-]))
      | (?P<FIELD>[A-Za-z_][A-Za-z0-9_.\-]*)
    )
''', re.VERBOSE)


class QuerySyntaxError(Exception):
    pass


def _tokenize(text: str):
    text = text.strip()
    tokens = []
    pos = 0
    while pos < len(text):
        match = _TOKEN_RE.match(text, pos)
        if not match or match.end() == pos:
            raise QuerySyntaxError(f"Unexpected character at position {pos}: {text[pos:pos + 10]!r}")
        pos = match.end()
        tokens.append((match.lastgroup, match.group().strip()))
    return tokens


def _test_metric(test_name: str, metric: str):
    def count(key):
        return TestResults.test_scores[(test_name, key)].as_float()

    if metric != 'pass_rate':
        return count(metric)
    passed = count('total') - count('failed') - count('errors') - count('skipped')
    return (passed / func.nullif(count('total'), 0) * 100).cast(Float)


def _resolve_field(name: str):
    """Return (value kind, SQL expression) for a field name, or raise."""
    if name in BASE_FIELDS:
        return BASE_FIELDS[name]
    if name in KNOWN_TEST_NAMES:
        return 'float', _test_metric(name, 'pass_rate')
    test_name, _, metric = name.rpartition('.')
    if test_name in KNOWN_TEST_NAMES and metric in TEST_METRICS:
        return 'float', _test_metric(test_name, metric)
    raise QuerySyntaxError(
        f"Unknown field '{name}'. Valid fields: {', '.join(BASE_FIELDS)}, or a test name "
        f"(optionally followed by .{'/.'.join(TEST_METRICS)}): {', '.join(sorted(KNOWN_TEST_NAMES))}"
    )


def _contains(column, value: str):
    escaped = value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return column.ilike(f'%{escaped}%', escape='\\')


class _Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.i = 0
        self.depth = 0

    def _peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def _advance(self):
        token = self._peek()
        self.i += 1
        return token

    def _expect(self, kind):
        token_kind, token_value = self._peek()
        if token_kind != kind:
            raise QuerySyntaxError(f"Expected {kind} but got {token_kind or 'end of input'} ({token_value!r})")
        return self._advance()

    def parse(self):
        if not self.tokens:
            raise QuerySyntaxError('Query is empty.')
        expr = self._parse_or()
        if self._peek()[0] is not None:
            raise QuerySyntaxError(f"Unexpected trailing token: {self._peek()[1]!r}")
        return expr

    def _parse_or(self):
        clauses = [self._parse_and()]
        while self._peek()[0] == 'OR':
            self._advance()
            clauses.append(self._parse_and())
        return clauses[0] if len(clauses) == 1 else or_(*clauses)

    def _parse_and(self):
        clauses = [self._parse_term()]
        while self._peek()[0] == 'AND':
            self._advance()
            clauses.append(self._parse_term())
        return clauses[0] if len(clauses) == 1 else and_(*clauses)

    def _parse_term(self):
        if self._peek()[0] == 'LPAREN':
            self._advance()
            self.depth += 1
            if self.depth > MAX_NESTING_DEPTH:
                raise QuerySyntaxError(f'Parentheses nested deeper than {MAX_NESTING_DEPTH} levels.')
            expr = self._parse_or()
            self._expect('RPAREN')
            self.depth -= 1
            return expr
        return self._parse_condition()

    def _parse_condition(self):
        _, field_name = self._expect('FIELD')
        kind, column = _resolve_field(field_name)

        _, op = self._expect('OP')

        value_kind, value_raw = self._advance()
        if value_kind == 'STRING':
            value = value_raw[1:-1].replace('\\"', '"')
        elif value_kind == 'NUMBER':
            value = float(value_raw)
        else:
            raise QuerySyntaxError(f"Expected a value but got {value_kind or 'end of input'} ({value_raw!r})")

        if kind == 'float':
            if isinstance(value, str):
                raise QuerySyntaxError(f"Field '{field_name}' expects a numeric value.")
        else:
            if not isinstance(value, str):
                raise QuerySyntaxError(f"Field '{field_name}' expects a quoted string value.")
        if kind == 'date':
            try:
                value = date.fromisoformat(value)
            except ValueError:
                raise QuerySyntaxError(f"Field '{field_name}' expects a date like \"2026-10-07\".")

        if op == '~':
            if kind != 'str':
                raise QuerySyntaxError("Operator '~' only works on text fields (build, build_type).")
            return _contains(column, value)
        return _COMPARISONS[op](column, value)


def parse_query_expression(text: str):
    """Parse a boolean filter expression into a SQLAlchemy filter clause.

    Raises QuerySyntaxError on invalid syntax, unknown fields, or a value
    type mismatch (e.g. a string compared against a numeric field).
    """
    if len(text) > MAX_QUERY_LENGTH:
        raise QuerySyntaxError(f'Query is longer than {MAX_QUERY_LENGTH} characters.')
    return _Parser(_tokenize(text)).parse()
