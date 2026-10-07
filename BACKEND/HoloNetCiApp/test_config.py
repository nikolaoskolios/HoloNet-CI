import json
from pathlib import Path

_TESTS_PATH = Path(__file__).resolve().parent / 'config' / 'tests.json'
TESTS = json.loads(_TESTS_PATH.read_text())
KNOWN_TEST_NAMES = {t['name'] for t in TESTS}