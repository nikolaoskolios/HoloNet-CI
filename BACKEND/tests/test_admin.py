import pytest
from HoloNetCiApp.models import AppSettings, TestResults, Users
from .conftest import PASSWORD
from .test_auth import login


def new_user_payload(username='created', role='tester', **overrides):
    payload = {'username': username, 'email': f'{username}@example.com', 'first_name': 'A',
               'last_name': 'B', 'password': PASSWORD, 'role': role, 'phone_number': '1'}
    return {**payload, **overrides}


ADMIN_ENDPOINTS = [
    ('get', '/admin/user'),
    ('post', '/admin/user'),
    ('delete', '/admin/user/1'),
    ('patch', '/admin/user/1/approve'),
    ('get', '/admin/settings/signup'),
    ('put', '/admin/settings/signup'),
    ('get', '/admin/test-results'),
    ('put', '/admin/test-results/1'),
    ('delete', '/admin/test-results/1'),
]


class TestAdminOnly:
    @pytest.mark.parametrize('method,path', ADMIN_ENDPOINTS)
    def test_unauthenticated_is_401(self, client, method, path):
        assert getattr(client, method)(path).status_code == 401

    @pytest.mark.parametrize('method,path', ADMIN_ENDPOINTS)
    @pytest.mark.parametrize('role', ['viewer', 'tester'])
    def test_non_admin_is_403(self, client, make_user, auth_headers, method, path, role):
        headers = auth_headers(make_user(f'{role}_n', role=role))
        assert getattr(client, method)(path, headers=headers).status_code == 403


class TestCreateUser:
    @pytest.mark.parametrize('role', ['admin', 'viewer', 'tester'])
    def test_creates_active_user_with_any_role(self, client, db, admin_user, auth_headers, role):
        response = client.post('/admin/user', json=new_user_payload(role=role),
                               headers=auth_headers(admin_user))
        assert response.status_code == 201
        user = db.query(Users).filter(Users.username == 'created').one()
        assert user.is_active is True and user.role == role
        assert login(client, 'created').status_code == 200

    def test_invalid_role_rejected(self, client, admin_user, auth_headers):
        response = client.post('/admin/user', json=new_user_payload(role='root'),
                               headers=auth_headers(admin_user))
        assert response.status_code == 422

    def test_duplicate_username_is_400(self, client, admin_user, viewer_user, auth_headers):
        response = client.post('/admin/user',
                               json=new_user_payload(username=viewer_user.username, email='x@example.com'),
                               headers=auth_headers(admin_user))
        assert response.status_code == 400


class TestListUsers:
    def test_filters_by_active_state(self, client, make_user, admin_user, auth_headers):
        make_user('pending', is_active=False)
        headers = auth_headers(admin_user)
        everyone = {u['username'] for u in client.get('/admin/user', headers=headers).json()}
        pending = {u['username'] for u in client.get('/admin/user?is_active=false', headers=headers).json()}
        active = {u['username'] for u in client.get('/admin/user?is_active=true', headers=headers).json()}
        assert everyone == {'admin1', 'pending'}
        assert pending == {'pending'}
        assert active == {'admin1'}

    def test_response_never_exposes_password_hash(self, client, admin_user, auth_headers):
        user = client.get('/admin/user', headers=auth_headers(admin_user)).json()[0]
        assert 'hashed_password' not in user and 'api_key_hash' not in user


class TestApprove:
    def test_activates_and_emails_the_requester(self, client, db, make_user, admin_user, auth_headers, sent_emails):
        pending = make_user('pending', is_active=False, email='pending@example.com')
        response = client.patch(f'/admin/user/{pending.id}/approve', headers=auth_headers(admin_user))
        assert response.status_code == 204
        db.refresh(pending)
        assert pending.is_active is True
        assert [mail['to'] for mail in sent_emails] == ['pending@example.com']

    def test_already_active_is_400_and_sends_nothing(self, client, viewer_user, admin_user, auth_headers, sent_emails):
        response = client.patch(f'/admin/user/{viewer_user.id}/approve', headers=auth_headers(admin_user))
        assert response.status_code == 400
        assert sent_emails == []

    def test_missing_user_is_404(self, client, admin_user, auth_headers):
        assert client.patch('/admin/user/999999/approve', headers=auth_headers(admin_user)).status_code == 404


class TestDeleteUser:
    def test_delete_user(self, client, db, viewer_user, admin_user, auth_headers):
        response = client.delete(f'/admin/user/{viewer_user.id}', headers=auth_headers(admin_user))
        assert response.status_code == 204
        assert db.query(Users).filter(Users.id == viewer_user.id).first() is None

    def test_reject_pending_signup_by_deleting_it(self, client, db, make_user, admin_user, auth_headers):
        pending = make_user('pending', is_active=False)
        client.delete(f'/admin/user/{pending.id}', headers=auth_headers(admin_user))
        assert db.query(Users).filter(Users.username == 'pending').first() is None

    def test_cannot_delete_yourself(self, client, admin_user, auth_headers):
        response = client.delete(f'/admin/user/{admin_user.id}', headers=auth_headers(admin_user))
        assert response.status_code == 400

    def test_missing_user_is_404(self, client, admin_user, auth_headers):
        assert client.delete('/admin/user/999999', headers=auth_headers(admin_user)).status_code == 404


class TestSignupSetting:
    def test_defaults_to_enabled(self, client, admin_user, auth_headers):
        response = client.get('/admin/settings/signup', headers=auth_headers(admin_user))
        assert response.json() == {'self_signup_enabled': True}

    def test_toggle_persists(self, client, db, admin_user, auth_headers):
        headers = auth_headers(admin_user)
        response = client.put('/admin/settings/signup', json={'self_signup_enabled': False}, headers=headers)
        assert response.json() == {'self_signup_enabled': False}
        assert db.get(AppSettings, 1).self_signup_enabled is False
        client.put('/admin/settings/signup', json={'self_signup_enabled': True}, headers=headers)
        assert client.get('/admin/settings/signup', headers=headers).json() == {'self_signup_enabled': True}

    def test_invalid_body_rejected(self, client, admin_user, auth_headers):
        response = client.put('/admin/settings/signup', json={'self_signup_enabled': 'maybe'},
                              headers=auth_headers(admin_user))
        assert response.status_code == 422


class TestAdminTestResults:
    def seed(self, client, tester_user, auth_headers):
        body = {'build': 'build-1', 'test_date': '2026-10-07', 'build_type': 'Nightly',
                'test_scores': {'OCC-Check-DSP': {'total': 10, 'failed': 0, 'errors': 0, 'skipped': 0},
                                'OCC-Check-WBM': {'total': 10, 'failed': 0, 'errors': 0, 'skipped': 0}}}
        client.post('/test-results/', json=body, headers=auth_headers(tester_user))
        return client

    def row(self, db):
        db.expire_all()
        return db.query(TestResults).filter(TestResults.build == 'build-1').one()

    def test_list_all(self, client, db, tester_user, admin_user, auth_headers):
        self.seed(client, tester_user, auth_headers)
        response = client.get('/admin/test-results', headers=auth_headers(admin_user))
        assert [r['build'] for r in response.json()] == ['build-1']

    def test_update_replaces_scores_and_recomputes_rate(self, client, db, tester_user, admin_user, auth_headers):
        self.seed(client, tester_user, auth_headers)
        row_id = self.row(db).id
        body = {'test_date': '2026-11-01', 'build_type': 'Release', 'build_metadata': {'note': 'fixed'},
                'test_scores': {'OCC-Check-DSP': {'total': 4, 'failed': 1, 'errors': 0, 'skipped': 0}}}
        response = client.put(f'/admin/test-results/{row_id}', json=body, headers=auth_headers(admin_user))
        assert response.status_code == 204
        row = self.row(db)
        assert set(row.test_scores) == {'OCC-Check-DSP'}
        assert row.overall_test_rate == 75
        assert row.build_type == 'Release' and row.build_metadata == {'note': 'fixed'}
        assert row.build == 'build-1'

    def test_update_validates_test_names(self, client, db, tester_user, admin_user, auth_headers):
        self.seed(client, tester_user, auth_headers)
        body = {'test_date': '2026-11-01', 'test_scores': {'bogus': {'total': 1, 'failed': 0, 'errors': 0, 'skipped': 0}}}
        response = client.put(f'/admin/test-results/{self.row(db).id}', json=body, headers=auth_headers(admin_user))
        assert response.status_code == 422

    def test_update_missing_is_404(self, client, admin_user, auth_headers):
        body = {'test_date': '2026-11-01', 'test_scores': {}}
        assert client.put('/admin/test-results/999999', json=body, headers=auth_headers(admin_user)).status_code == 404

    def test_delete(self, client, db, tester_user, admin_user, auth_headers):
        self.seed(client, tester_user, auth_headers)
        response = client.delete(f'/admin/test-results/{self.row(db).id}', headers=auth_headers(admin_user))
        assert response.status_code == 204
        assert db.query(TestResults).count() == 0

    def test_delete_missing_is_404(self, client, admin_user, auth_headers):
        assert client.delete('/admin/test-results/999999', headers=auth_headers(admin_user)).status_code == 404
