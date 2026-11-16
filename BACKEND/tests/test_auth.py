from HoloNetCiApp.models import AppSettings, Users
from .conftest import PASSWORD


def register_payload(username='newbie', role='viewer', **overrides):
    payload = {'username': username, 'email': f'{username}@example.com', 'first_name': 'New',
               'last_name': 'User', 'password': PASSWORD, 'role': role, 'phone_number': '123'}
    return {**payload, **overrides}


def login(client, username, password=PASSWORD):
    return client.post('/auth/token', data={'username': username, 'password': password})


class TestLogin:
    def test_success_returns_token(self, client, viewer_user):
        response = login(client, viewer_user.username)
        assert response.status_code == 200
        assert response.json()['token_type'] == 'bearer'

    def test_wrong_password_is_401(self, client, viewer_user):
        assert login(client, viewer_user.username, 'wrong-password').status_code == 401

    def test_unknown_user_is_401(self, client):
        assert login(client, 'nobody').status_code == 401

    def test_inactive_account_is_403(self, client, make_user):
        make_user('pending', is_active=False)
        assert login(client, 'pending').status_code == 403


class TestSelfRegistration:
    def test_creates_inactive_account(self, client, db, sent_emails):
        assert client.post('/auth/', json=register_payload()).status_code == 201
        user = db.query(Users).filter(Users.username == 'newbie').one()
        assert user.is_active is False
        assert user.role == 'viewer'

    def test_tester_role_allowed(self, client, sent_emails):
        assert client.post('/auth/', json=register_payload(role='tester')).status_code == 201

    def test_cannot_register_as_admin(self, client, sent_emails):
        assert client.post('/auth/', json=register_payload(role='admin')).status_code == 422

    def test_unknown_role_rejected(self, client, sent_emails):
        assert client.post('/auth/', json=register_payload(role='superuser')).status_code == 422

    def test_short_password_rejected(self, client, sent_emails):
        assert client.post('/auth/', json=register_payload(password='short')).status_code == 422

    def test_duplicate_username_is_400(self, client, viewer_user, sent_emails):
        response = client.post('/auth/', json=register_payload(username=viewer_user.username,
                                                               email='other@example.com'))
        assert response.status_code == 400

    def test_duplicate_email_is_400(self, client, viewer_user, sent_emails):
        response = client.post('/auth/', json=register_payload(email=viewer_user.email))
        assert response.status_code == 400

    def test_blocked_when_signup_disabled(self, client, db, sent_emails):
        db.get(AppSettings, 1).self_signup_enabled = False
        db.commit()
        assert client.post('/auth/', json=register_payload()).status_code == 403

    def test_emails_only_active_admins(self, client, make_user, sent_emails):
        make_user('admin_on', role='admin', email='on@example.com')
        make_user('admin_off', role='admin', is_active=False, email='off@example.com')
        make_user('a_viewer', role='viewer', email='viewer@example.com')
        client.post('/auth/', json=register_payload())
        assert [mail['to'] for mail in sent_emails] == ['on@example.com']
        assert 'newbie' in sent_emails[0]['body']

    def test_pending_user_cannot_log_in_until_approved(self, client, admin_user, auth_headers, sent_emails):
        client.post('/auth/', json=register_payload())
        assert login(client, 'newbie').status_code == 403
        pending_id = client.get('/admin/user?is_active=false',
                                headers=auth_headers(admin_user)).json()[0]['id']
        client.patch(f'/admin/user/{pending_id}/approve', headers=auth_headers(admin_user))
        assert login(client, 'newbie').status_code == 200


class TestApiKey:
    SUBMISSION = {'build': 'api-key-build', 'test_date': '2026-01-01',
                  'test_scores': {'OCC-Check-DSP': {'total': 1, 'failed': 0, 'errors': 0, 'skipped': 0}}}

    def test_generate_and_use_key_to_submit(self, client, tester_user, auth_headers):
        key = client.post('/auth/api-key', headers=auth_headers(tester_user)).json()['api_key']
        response = client.post('/test-results/', json=self.SUBMISSION, headers={'X-API-Key': key})
        assert response.status_code == 200

    def test_key_is_stored_hashed(self, client, db, tester_user, auth_headers):
        key = client.post('/auth/api-key', headers=auth_headers(tester_user)).json()['api_key']
        db.refresh(tester_user)
        assert tester_user.api_key_hash and tester_user.api_key_hash != key

    def test_new_key_replaces_old(self, client, tester_user, auth_headers):
        old = client.post('/auth/api-key', headers=auth_headers(tester_user)).json()['api_key']
        client.post('/auth/api-key', headers=auth_headers(tester_user))
        response = client.post('/test-results/', json=self.SUBMISSION, headers={'X-API-Key': old})
        assert response.status_code == 401

    def test_invalid_key_is_401(self, client):
        response = client.post('/test-results/', json=self.SUBMISSION, headers={'X-API-Key': 'bogus'})
        assert response.status_code == 401

    def test_inactive_users_key_is_rejected(self, client, db, tester_user, auth_headers):
        key = client.post('/auth/api-key', headers=auth_headers(tester_user)).json()['api_key']
        tester_user.is_active = False
        db.commit()
        response = client.post('/test-results/', json=self.SUBMISSION, headers={'X-API-Key': key})
        assert response.status_code == 401

    def test_generating_a_key_requires_login(self, client):
        assert client.post('/auth/api-key').status_code == 401
