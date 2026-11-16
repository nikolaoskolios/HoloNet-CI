"""Session freshness, identity normalisation, email validation, FK behaviour."""
from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from HoloNetCiApp.models import TestResults, Users
from HoloNetCiApp.security import create_access_token
from HoloNetCiApp.services import users as user_service
from .test_auth import login, register_payload
from .test_test_results import get_row, submission


class TestTokenIsNotTrustedForRoleOrState:
    def test_demotion_takes_effect_immediately(self, client, db, admin_user, auth_headers):
        headers = auth_headers(admin_user)  # token minted while still an admin
        assert client.get('/admin/user', headers=headers).status_code == 200
        admin_user.role = 'viewer'
        db.commit()
        assert client.get('/admin/user', headers=headers).status_code == 403

    def test_forged_role_claim_is_ignored(self, client, viewer_user):
        token = create_access_token(viewer_user.username, viewer_user.id, 'admin', timedelta(minutes=5))
        response = client.get('/admin/user', headers={'Authorization': f'Bearer {token}'})
        assert response.status_code == 403

    def test_deactivation_takes_effect_immediately(self, client, db, viewer_user, auth_headers):
        headers = auth_headers(viewer_user)
        assert client.get('/user/', headers=headers).status_code == 200
        viewer_user.is_active = False
        db.commit()
        assert client.get('/user/', headers=headers).status_code == 401

    def test_deleted_user_token_stops_working(self, client, db, viewer_user, auth_headers):
        headers = auth_headers(viewer_user)
        db.delete(viewer_user)
        db.commit()
        assert client.get('/user/', headers=headers).status_code == 401

    def test_promotion_takes_effect_immediately(self, client, db, viewer_user, auth_headers):
        headers = auth_headers(viewer_user)
        assert client.get('/admin/user', headers=headers).status_code == 403
        viewer_user.role = 'admin'
        db.commit()
        assert client.get('/admin/user', headers=headers).status_code == 200

    def test_garbage_and_expired_tokens_are_401(self, client, viewer_user):
        assert client.get('/user/', headers={'Authorization': 'Bearer not.a.jwt'}).status_code == 401
        expired = create_access_token(viewer_user.username, viewer_user.id, 'viewer', timedelta(minutes=-1))
        assert client.get('/user/', headers={'Authorization': f'Bearer {expired}'}).status_code == 401


class TestForbiddenVersusUnauthenticated:
    def test_no_token_is_401_not_403(self, client):
        assert client.get('/admin/user').status_code == 401

    def test_wrong_role_is_403_not_401(self, client, viewer_user, auth_headers):
        assert client.get('/admin/user', headers=auth_headers(viewer_user)).status_code == 403


class TestCaseInsensitiveIdentity:
    def test_registration_is_stored_lowercase(self, client, db, sent_emails):
        client.post('/auth/', json=register_payload(username='  MiXed ', email='MiXed@Example.COM'))
        user = db.query(Users).one()
        assert (user.username, user.email) == ('mixed', 'mixed@example.com')

    def test_case_variant_username_is_a_duplicate(self, client, make_user, sent_emails):
        make_user('alice')
        response = client.post('/auth/', json=register_payload(username='ALICE', email='other@example.com'))
        assert response.status_code == 400

    def test_case_variant_email_is_a_duplicate(self, client, make_user, sent_emails):
        make_user('alice', email='alice@example.com')
        response = client.post('/auth/', json=register_payload(username='bob', email='Alice@Example.com'))
        assert response.status_code == 400

    def test_login_ignores_username_case(self, client, make_user):
        make_user('alice')
        assert login(client, 'ALICE').status_code == 200

    def test_admin_create_user_is_lowercased_too(self, client, db, admin_user, auth_headers):
        body = {**register_payload(username='Bob', role='tester', email='BOB@Example.com')}
        assert client.post('/admin/user', json=body, headers=auth_headers(admin_user)).status_code == 201
        assert db.query(Users).filter(Users.username == 'bob').one().email == 'bob@example.com'

    def test_change_email_is_lowercased_and_case_variant_dup_rejected(self, client, db, viewer_user, tester_user, auth_headers):
        headers = auth_headers(viewer_user)
        assert client.put('/user/email', json={'email': tester_user.email.upper()}, headers=headers).status_code == 400
        assert client.put('/user/email', json={'email': 'NEW@Example.com'}, headers=headers).status_code == 204
        db.refresh(viewer_user)
        assert viewer_user.email == 'new@example.com'

    def test_database_itself_rejects_uppercase(self, db):
        db.add(Users(username='Upper', email='upper@example.com', first_name='a', last_name='b',
                     hashed_password='x', role='viewer', is_active=True))
        with pytest.raises(IntegrityError):
            db.flush()


class TestEmailValidation:
    BAD = ['not-an-email', 'a@', '@example.com', 'two@@example.com', 'spaces in@example.com', '']

    @pytest.mark.parametrize('email', BAD)
    def test_registration_rejects(self, client, sent_emails, email):
        assert client.post('/auth/', json=register_payload(email=email)).status_code == 422

    @pytest.mark.parametrize('email', BAD)
    def test_admin_create_rejects(self, client, admin_user, auth_headers, email):
        response = client.post('/admin/user', json=register_payload(role='tester', email=email),
                               headers=auth_headers(admin_user))
        assert response.status_code == 422

    @pytest.mark.parametrize('email', BAD)
    def test_change_email_rejects(self, client, viewer_user, auth_headers, email):
        assert client.put('/user/email', json={'email': email}, headers=auth_headers(viewer_user)).status_code == 422

    def test_short_username_rejected(self, client, sent_emails):
        assert client.post('/auth/', json=register_payload(username='ab')).status_code == 422


class TestLostRaceIsA400NotA500:
    """The availability pre-check is racy; simulate losing the race by disabling it."""

    @pytest.fixture(autouse=True)
    def disable_precheck(self, monkeypatch):
        monkeypatch.setattr(user_service, 'ensure_username_and_email_available', lambda *a, **k: None)

    def test_self_registration(self, client, make_user, sent_emails):
        make_user('taken')
        response = client.post('/auth/', json=register_payload(username='taken', email='fresh@example.com'))
        assert response.status_code == 400

    def test_admin_create(self, client, make_user, admin_user, auth_headers):
        make_user('taken')
        response = client.post('/admin/user', json=register_payload(username='taken', role='tester',
                                                                     email='fresh@example.com'),
                               headers=auth_headers(admin_user))
        assert response.status_code == 400

    def test_session_is_usable_afterwards(self, client, make_user, admin_user, auth_headers):
        make_user('taken')
        headers = auth_headers(admin_user)
        client.post('/admin/user', json=register_payload(username='taken', role='tester'), headers=headers)
        assert client.get('/admin/user', headers=headers).status_code == 200


class TestDeletingAUserWhoOwnsResults:
    def test_delete_succeeds_and_results_survive_without_owner(self, client, db, tester_user, admin_user, auth_headers):
        client.post('/test-results/', json=submission(), headers=auth_headers(tester_user))
        response = client.delete(f'/admin/user/{tester_user.id}', headers=auth_headers(admin_user))
        assert response.status_code == 204
        row = get_row(db, 'build-1')
        assert row.owner_id is None
        assert row.test_scores

    def test_orphaned_result_is_still_readable_and_manageable(self, client, db, tester_user, admin_user, auth_headers):
        client.post('/test-results/', json=submission(), headers=auth_headers(tester_user))
        client.delete(f'/admin/user/{tester_user.id}', headers=auth_headers(admin_user))
        headers = auth_headers(admin_user)
        listing = client.get('/test-results/', headers=headers).json()
        assert listing['items'][0]['owner_id'] is None
        row_id = get_row(db, 'build-1').id
        assert client.get(f'/test-results/{row_id}', headers=headers).status_code == 200
        assert client.delete(f'/admin/test-results/{row_id}', headers=headers).status_code == 204
        assert db.query(TestResults).count() == 0

    def test_a_new_submitter_can_still_update_the_orphaned_build(self, client, db, tester_user, admin_user, auth_headers):
        client.post('/test-results/', json=submission(), headers=auth_headers(tester_user))
        client.delete(f'/admin/user/{tester_user.id}', headers=auth_headers(admin_user))
        response = client.post('/test-results/', json=submission(), headers=auth_headers(admin_user))
        assert response.status_code == 200
        assert get_row(db, 'build-1').owner_id is None  # ownership is never reassigned on conflict
