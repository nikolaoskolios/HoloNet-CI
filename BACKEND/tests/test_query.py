import pytest
from sqlalchemy import text
from HoloNetCiApp.models import TestResults
from .test_test_results import entry

# build-A: DSP 100%, WBM 50%          -> overall 75, Nightly, 2026-10-01
# build-B: DSP 80% (2 failed)         -> overall 80, Release, 2026-10-05
# build-C: WBM 0%, ldap 100%          -> overall 50, Release, 2026-10-09
BUILDS = {
    'build-A': ('2026-10-01', 'Nightly', {'OCC-Check-DSP': entry(10, 0), 'OCC-Check-WBM': entry(10, 5)}),
    'build-B': ('2026-10-05', 'Release', {'OCC-Check-DSP': entry(10, 2)}),
    'build-C': ('2026-10-09', 'Release', {'OCC-Check-WBM': entry(10, 10),
                                          'ldap_api_217_contacts_postgres_2.0': entry(4, 0)}),
}


@pytest.fixture
def seeded(client, tester_user, viewer_user, auth_headers):
    for build, (test_date, build_type, scores) in BUILDS.items():
        client.post('/test-results/', headers=auth_headers(tester_user),
                    json={'build': build, 'test_date': test_date, 'build_type': build_type, 'test_scores': scores})

    def query(q, **params):
        response = client.get('/test-results/query', params={'q': q, **params}, headers=auth_headers(viewer_user))
        return response

    def builds(q, **params):
        response = query(q, **params)
        assert response.status_code == 200, response.text
        return sorted(item['build'] for item in response.json()['items'])

    query.builds = builds
    return query


class TestFilters:
    def test_overall_rate(self, seeded):
        assert seeded.builds('overall_test_rate < 78') == ['build-A', 'build-C']

    def test_bare_test_name_is_pass_rate(self, seeded):
        assert seeded.builds('OCC-Check-DSP > 90') == ['build-A']

    def test_test_metric_suffix(self, seeded):
        assert seeded.builds('OCC-Check-DSP.failed >= 2') == ['build-B']
        assert seeded.builds('OCC-Check-WBM.total = 10') == ['build-A', 'build-C']
        assert seeded.builds('OCC-Check-DSP.pass_rate = 80') == ['build-B']

    def test_test_name_containing_a_dot(self, seeded):
        assert seeded.builds('ldap_api_217_contacts_postgres_2.0 > 50') == ['build-C']
        assert seeded.builds('ldap_api_217_contacts_postgres_2.0.total = 4') == ['build-C']

    def test_build_type_and_build(self, seeded):
        assert seeded.builds('build_type = "Release"') == ['build-B', 'build-C']
        assert seeded.builds('build == "build-A"') == ['build-A']
        assert seeded.builds('build != "build-A"') == ['build-B', 'build-C']

    def test_contains_operator_is_case_insensitive(self, seeded):
        assert seeded.builds('build ~ "BUILD-b"') == ['build-B']
        assert seeded.builds('build_type ~ "leas"') == ['build-B', 'build-C']

    def test_contains_escapes_like_wildcards(self, seeded):
        assert seeded.builds('build ~ "%"') == []
        assert seeded.builds('build ~ "_"') == []

    def test_date_comparisons(self, seeded):
        assert seeded.builds('test_date >= "2026-10-05"') == ['build-B', 'build-C']
        assert seeded.builds('test_date = "2026-10-01"') == ['build-A']

    def test_test_that_did_not_report_never_matches_even_with_not_equal(self, seeded):
        assert seeded.builds('OCC-Check-WBM != 50') == ['build-C']

    def test_unreported_test_has_null_counts_not_zero(self, seeded):
        # build-C never ran OCC-Check-DSP: it must not match "failed = 0" or "total = 0"
        assert seeded.builds('OCC-Check-DSP.failed = 0') == ['build-A']
        assert seeded.builds('OCC-Check-DSP.total = 0') == []
        assert seeded.builds('OCC-Check-WBM.skipped = 0') == ['build-A', 'build-C']

    def test_negative_number(self, seeded):
        assert seeded.builds('overall_test_rate > -1') == ['build-A', 'build-B', 'build-C']


class TestBooleanLogic:
    def test_and(self, seeded):
        assert seeded.builds('build_type = "Release" AND overall_test_rate > 60') == ['build-B']

    def test_or(self, seeded):
        assert seeded.builds('build = "build-A" OR build = "build-C"') == ['build-A', 'build-C']

    def test_and_binds_tighter_than_or(self, seeded):
        assert seeded.builds('build = "build-A" OR build_type = "Release" AND overall_test_rate > 60') \
            == ['build-A', 'build-B']

    def test_parentheses_override_precedence(self, seeded):
        assert seeded.builds('(build = "build-A" OR build_type = "Release") AND overall_test_rate > 60') \
            == ['build-A', 'build-B']

    def test_keywords_are_case_insensitive(self, seeded):
        assert seeded.builds('build = "build-A" or build = "build-B"') == ['build-A', 'build-B']

    def test_mixed_test_and_base_fields(self, seeded):
        assert seeded.builds('overall_test_rate < 92 AND OCC-Check-DSP.failed > 0') == ['build-B']


class TestPaginationAndAccess:
    def test_pagination_and_total(self, seeded):
        response = seeded('overall_test_rate >= 0', skip=1, limit=1).json()
        assert response['total'] == 3
        assert [item['build'] for item in response['items']] == ['build-B']

    def test_response_has_full_record(self, seeded):
        item = seeded('build = "build-B"').json()['items'][0]
        assert item['test_scores'] == {'OCC-Check-DSP': entry(10, 2)}
        assert item['overall_test_rate'] == 80

    def test_requires_auth(self, client):
        assert client.get('/test-results/query', params={'q': 'build = "x"'}).status_code == 401

    def test_q_is_required(self, client, viewer_user, auth_headers):
        assert client.get('/test-results/query', headers=auth_headers(viewer_user)).status_code == 422

    def test_known_tests_endpoint(self, client, viewer_user, auth_headers):
        tests = client.get('/test-results/tests', headers=auth_headers(viewer_user)).json()
        assert {'name': 'OCC-Check-DSP', 'label': 'OCC DSP Check'} in tests


class TestInvalidQueries:
    @pytest.mark.parametrize('q', [
        'bogus_field = 1',
        'OCC-Check-DSP.nonsense > 1',
        'not-a-test > 1',
        'build = 5',
        'build = "x" extra',
        'overall_test_rate = "high"',
        'overall_test_rate ~ 5',
        'test_date ~ "2026"',
        'test_date = "yesterday"',
        '(build = "x"',
        'build = "x")',
        'build = "x" AND',
        'build =',
        'build "x"',
        '= "x"',
        'build = "x" AND OR build = "y"',
        'build = "unterminated',
        'build = @',
        '   ',
        '(' * 11 + 'build = "x"' + ')' * 11,
        'build = "' + 'x' * 600 + '"',
    ])
    def test_returns_422_with_message(self, seeded, q):
        response = seeded(q)
        assert response.status_code == 422, q
        assert response.json()['detail'].startswith('Invalid query')

    def test_nesting_within_limit_is_fine(self, seeded):
        assert seeded.builds('(' * 10 + 'build = "build-A"' + ')' * 10) == ['build-A']

    def test_sql_injection_is_inert(self, client, db, seeded):
        response = seeded('build = "x\'; DROP TABLE users; --"')
        assert response.status_code == 200
        assert response.json()['total'] == 0
        assert db.query(TestResults).count() == 3  # nothing dropped or altered
        assert db.execute(text("SELECT to_regclass('users')")).scalar() == 'users'

    def test_injection_via_field_name_is_rejected(self, seeded):
        assert seeded('build; DROP TABLE users = 1').status_code == 422
