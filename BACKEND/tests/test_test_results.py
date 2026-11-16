import pytest
from HoloNetCiApp.models import TestResults


def entry(total=10, failed=0, errors=0, skipped=0):
    return {'total': total, 'failed': failed, 'errors': errors, 'skipped': skipped}


def submission(build='build-1', **overrides):
    body = {'build': build, 'test_date': '2026-10-07', 'test_scores': {'OCC-Check-DSP': entry()}}
    return {**body, **overrides}


def get_row(db, build):
    db.expire_all()
    return db.query(TestResults).filter(TestResults.build == build).one()


class TestSubmitAccess:
    def test_unauthenticated_is_401(self, client):
        assert client.post('/test-results/', json=submission()).status_code == 401

    def test_viewer_cannot_submit(self, client, viewer_user, auth_headers):
        response = client.post('/test-results/', json=submission(), headers=auth_headers(viewer_user))
        assert response.status_code == 403

    @pytest.mark.parametrize('role', ['tester', 'admin'])
    def test_tester_and_admin_can_submit(self, client, make_user, auth_headers, role):
        user = make_user(f'{role}_x', role=role)
        response = client.post('/test-results/', json=submission(), headers=auth_headers(user))
        assert response.status_code == 200


class TestSubmitValidation:
    def test_unknown_test_name_rejected(self, client, tester_user, auth_headers):
        body = submission(test_scores={'not-a-real-test': entry()})
        assert client.post('/test-results/', json=body, headers=auth_headers(tester_user)).status_code == 422

    def test_failed_errors_skipped_cannot_exceed_total(self, client, tester_user, auth_headers):
        body = submission(test_scores={'OCC-Check-DSP': entry(total=5, failed=3, errors=2, skipped=1)})
        assert client.post('/test-results/', json=body, headers=auth_headers(tester_user)).status_code == 422

    def test_negative_counts_rejected(self, client, tester_user, auth_headers):
        body = submission(test_scores={'OCC-Check-DSP': entry(failed=-1)})
        assert client.post('/test-results/', json=body, headers=auth_headers(tester_user)).status_code == 422

    def test_short_build_name_rejected(self, client, tester_user, auth_headers):
        assert client.post('/test-results/', json=submission(build='ab'),
                           headers=auth_headers(tester_user)).status_code == 422

    def test_missing_test_scores_rejected(self, client, tester_user, auth_headers):
        body = submission()
        del body['test_scores']
        assert client.post('/test-results/', json=body, headers=auth_headers(tester_user)).status_code == 422


class TestSubmitUpsert:
    def test_first_submission_creates_row(self, client, db, tester_user, auth_headers):
        client.post('/test-results/', json=submission(build_type='Release', build_metadata={'jira': ['A-1']}),
                    headers=auth_headers(tester_user))
        row = get_row(db, 'build-1')
        assert row.build_type == 'Release'
        assert row.build_metadata == {'jira': ['A-1']}
        assert row.test_scores == {'OCC-Check-DSP': entry()}
        assert row.owner_id == tester_user.id

    def test_second_test_merges_into_same_row(self, client, db, tester_user, auth_headers):
        headers = auth_headers(tester_user)
        client.post('/test-results/', json=submission(), headers=headers)
        client.post('/test-results/',
                    json=submission(test_scores={'OCC-Check-WBM': entry(failed=5)}), headers=headers)
        assert db.query(TestResults).count() == 1
        assert set(get_row(db, 'build-1').test_scores) == {'OCC-Check-DSP', 'OCC-Check-WBM'}

    def test_several_tests_in_one_call(self, client, db, tester_user, auth_headers):
        body = submission(test_scores={'OCC-Check-DSP': entry(), 'OCC-Check-WBM': entry()})
        client.post('/test-results/', json=body, headers=auth_headers(tester_user))
        assert len(get_row(db, 'build-1').test_scores) == 2

    def test_resubmitting_a_test_replaces_its_entry(self, client, db, tester_user, auth_headers):
        headers = auth_headers(tester_user)
        client.post('/test-results/', json=submission(), headers=headers)
        client.post('/test-results/',
                    json=submission(test_scores={'OCC-Check-DSP': entry(total=20, failed=4)}), headers=headers)
        assert get_row(db, 'build-1').test_scores['OCC-Check-DSP'] == entry(total=20, failed=4)

    def test_build_type_kept_when_not_provided(self, client, db, tester_user, auth_headers):
        headers = auth_headers(tester_user)
        client.post('/test-results/', json=submission(build_type='Release'), headers=headers)
        client.post('/test-results/', json=submission(test_scores={'OCC-Check-WBM': entry()}), headers=headers)
        assert get_row(db, 'build-1').build_type == 'Release'

    def test_build_type_overwritten_when_provided(self, client, db, tester_user, auth_headers):
        headers = auth_headers(tester_user)
        client.post('/test-results/', json=submission(build_type='Nightly'), headers=headers)
        client.post('/test-results/', json=submission(build_type='Release'), headers=headers)
        assert get_row(db, 'build-1').build_type == 'Release'

    def test_build_metadata_merges(self, client, db, tester_user, auth_headers):
        headers = auth_headers(tester_user)
        client.post('/test-results/', json=submission(build_metadata={'jira': ['A-1']}), headers=headers)
        client.post('/test-results/', json=submission(build_metadata={'branch': 'main'}), headers=headers)
        assert get_row(db, 'build-1').build_metadata == {'jira': ['A-1'], 'branch': 'main'}

    def test_owner_is_not_overwritten_by_later_submitter(self, client, db, tester_user, admin_user, auth_headers):
        client.post('/test-results/', json=submission(), headers=auth_headers(tester_user))
        client.post('/test-results/', json=submission(test_scores={'OCC-Check-WBM': entry()}),
                    headers=auth_headers(admin_user))
        assert get_row(db, 'build-1').owner_id == tester_user.id

    def test_different_builds_are_separate_rows(self, client, db, tester_user, auth_headers):
        headers = auth_headers(tester_user)
        client.post('/test-results/', json=submission('build-1'), headers=headers)
        client.post('/test-results/', json=submission('build-2'), headers=headers)
        assert db.query(TestResults).count() == 2


class TestOverallTestRateTrigger:
    def rate(self, client, db, user, auth_headers, scores):
        client.post('/test-results/', json=submission(test_scores=scores), headers=auth_headers(user))
        return get_row(db, 'build-1').overall_test_rate

    def test_single_test_pass_rate(self, client, db, tester_user, auth_headers):
        scores = {'OCC-Check-DSP': entry(total=4, failed=1)}
        assert self.rate(client, db, tester_user, auth_headers, scores) == 75

    def test_average_of_per_test_rates_not_weighted(self, client, db, tester_user, auth_headers):
        scores = {'OCC-Check-DSP': entry(total=1000, failed=0), 'OCC-Check-WBM': entry(total=2, failed=1)}
        assert self.rate(client, db, tester_user, auth_headers, scores) == 75

    def test_failed_errors_and_skipped_all_count_against_the_rate(self, client, db, tester_user, auth_headers):
        scores = {'OCC-Check-DSP': entry(total=10, failed=1, errors=1, skipped=2)}
        assert self.rate(client, db, tester_user, auth_headers, scores) == 60

    def test_zero_total_test_is_excluded(self, client, db, tester_user, auth_headers):
        scores = {'OCC-Check-DSP': entry(total=0), 'OCC-Check-WBM': entry(total=4, failed=1)}
        assert self.rate(client, db, tester_user, auth_headers, scores) == 75

    def test_only_zero_total_tests_gives_null(self, client, db, tester_user, auth_headers):
        assert self.rate(client, db, tester_user, auth_headers, {'OCC-Check-DSP': entry(total=0)}) is None

    def test_recomputed_as_more_tests_arrive(self, client, db, tester_user, auth_headers):
        headers = auth_headers(tester_user)
        client.post('/test-results/', json=submission(), headers=headers)
        assert get_row(db, 'build-1').overall_test_rate == 100
        client.post('/test-results/',
                    json=submission(test_scores={'OCC-Check-WBM': entry(failed=5)}), headers=headers)
        assert get_row(db, 'build-1').overall_test_rate == 75


class TestRead:
    def seed(self, client, user, auth_headers, count=3):
        for i in range(count):
            client.post('/test-results/', json=submission(f'build-{i}'), headers=auth_headers(user))

    def test_requires_auth(self, client):
        assert client.get('/test-results/').status_code == 401
        assert client.get('/test-results/1').status_code == 401

    def test_viewer_can_read(self, client, viewer_user, tester_user, auth_headers):
        self.seed(client, tester_user, auth_headers)
        response = client.get('/test-results/', headers=auth_headers(viewer_user))
        assert response.status_code == 200
        assert response.json()['total'] == 3

    def test_list_is_newest_first(self, client, viewer_user, tester_user, auth_headers):
        self.seed(client, tester_user, auth_headers)
        builds = [r['build'] for r in client.get('/test-results/', headers=auth_headers(viewer_user)).json()['items']]
        assert builds == ['build-2', 'build-1', 'build-0']

    def test_pagination(self, client, viewer_user, tester_user, auth_headers):
        self.seed(client, tester_user, auth_headers, count=5)
        page = client.get('/test-results/?skip=1&limit=2', headers=auth_headers(viewer_user)).json()
        assert [r['build'] for r in page['items']] == ['build-3', 'build-2']
        assert page['total'] == 5

    @pytest.mark.parametrize('query', ['limit=0', 'limit=101', 'skip=-1'])
    def test_invalid_pagination_rejected(self, client, viewer_user, auth_headers, query):
        assert client.get(f'/test-results/?{query}', headers=auth_headers(viewer_user)).status_code == 422

    def test_get_one(self, client, db, viewer_user, tester_user, auth_headers):
        self.seed(client, tester_user, auth_headers, count=1)
        row_id = get_row(db, 'build-0').id
        body = client.get(f'/test-results/{row_id}', headers=auth_headers(viewer_user)).json()
        assert body['build'] == 'build-0'
        assert body['test_scores'] == {'OCC-Check-DSP': entry()}
        assert body['overall_test_rate'] == 100

    def test_get_missing_is_404(self, client, viewer_user, auth_headers):
        assert client.get('/test-results/999999', headers=auth_headers(viewer_user)).status_code == 404

    def test_get_non_positive_id_is_422(self, client, viewer_user, auth_headers):
        assert client.get('/test-results/0', headers=auth_headers(viewer_user)).status_code == 422
