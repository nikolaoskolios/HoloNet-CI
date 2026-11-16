from .conftest import PASSWORD
from .test_auth import login


def test_requires_auth(client):
    assert client.get('/user/').status_code == 401


def test_get_own_profile(client, viewer_user, auth_headers):
    body = client.get('/user/', headers=auth_headers(viewer_user)).json()
    assert body['username'] == viewer_user.username
    assert body['role'] == 'viewer'
    assert 'hashed_password' not in body


class TestChangePassword:
    def test_success(self, client, viewer_user, auth_headers):
        response = client.put('/user/password', headers=auth_headers(viewer_user),
                              json={'password': PASSWORD, 'new_password': 'brand-new-pass1'})
        assert response.status_code == 204
        assert login(client, viewer_user.username, 'brand-new-pass1').status_code == 200
        assert login(client, viewer_user.username, PASSWORD).status_code == 401

    def test_wrong_current_password(self, client, viewer_user, auth_headers):
        response = client.put('/user/password', headers=auth_headers(viewer_user),
                              json={'password': 'not-my-password', 'new_password': 'brand-new-pass1'})
        assert response.status_code == 401

    def test_new_password_too_short(self, client, viewer_user, auth_headers):
        response = client.put('/user/password', headers=auth_headers(viewer_user),
                              json={'password': PASSWORD, 'new_password': 'short'})
        assert response.status_code == 422


class TestChangeEmail:
    def test_success(self, client, db, viewer_user, auth_headers):
        response = client.put('/user/email', headers=auth_headers(viewer_user),
                              json={'email': 'new@example.com'})
        assert response.status_code == 204
        db.refresh(viewer_user)
        assert viewer_user.email == 'new@example.com'

    def test_email_already_used_by_someone_else(self, client, viewer_user, tester_user, auth_headers):
        response = client.put('/user/email', headers=auth_headers(viewer_user),
                              json={'email': tester_user.email})
        assert response.status_code == 400

    def test_keeping_own_email_is_fine(self, client, viewer_user, auth_headers):
        response = client.put('/user/email', headers=auth_headers(viewer_user),
                              json={'email': viewer_user.email})
        assert response.status_code == 204
