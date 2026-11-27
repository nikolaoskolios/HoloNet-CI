from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from HoloNetCiApp.enums import Role, UserStatus
from HoloNetCiApp.exceptions import BadRequestError, NotFoundError
from HoloNetCiApp.models import Users
from HoloNetCiApp.services import users as user_service
from .conftest import PASSWORD
from .test_auth import login
from .test_test_results import submission

NEW_ENDPOINTS = [
    ('patch', '/admin/user/1/role'),
    ('patch', '/admin/user/1/deactivate'),
    ('patch', '/admin/user/1/reactivate'),
    ('put', '/admin/user/1/password'),
]


class TestNewEndpointsAreAdminOnly:
    @pytest.mark.parametrize('method,path', NEW_ENDPOINTS)
    def test_unauthenticated_is_401(self, client, method, path):
        assert getattr(client, method)(path).status_code == 401

    @pytest.mark.parametrize('method,path', NEW_ENDPOINTS)
    @pytest.mark.parametrize('role', ['viewer', 'tester'])
    def test_non_admin_is_403(self, client, make_user, auth_headers, method, path, role):
        headers = auth_headers(make_user(f'{role}_n', role=role))
        assert getattr(client, method)(path, headers=headers).status_code == 403


@pytest.fixture
def two_admins(make_user):
    return make_user('admin1', role='admin'), make_user('admin2', role='admin')


class TestStatus:
    def test_status_is_derived_and_filterable(self, client, make_user, admin_user, auth_headers):
        make_user('pending_u', is_active=False)
        gone = make_user('gone_u')
        headers = auth_headers(admin_user)
        client.patch(f'/admin/user/{gone.id}/deactivate', headers=headers)

        def names(query):
            return {u['username'] for u in client.get(f'/admin/user?{query}', headers=headers).json()}

        assert names('status=active') == {'admin1'}
        assert names('status=pending') == {'pending_u'}
        assert names('status=deactivated') == {'gone_u'}
        assert names('is_active=false') == {'pending_u', 'gone_u'}  # the old filter still works
        assert names('') == {'admin1', 'pending_u', 'gone_u'}

    def test_responses_carry_status_and_timestamp(self, client, make_user, admin_user, auth_headers):
        user = make_user('someone')
        headers = auth_headers(admin_user)
        listing = {u['username']: u for u in client.get('/admin/user', headers=headers).json()}
        assert listing['someone']['status'] == 'active' and listing['someone']['deactivated_at'] is None
        body = client.patch(f'/admin/user/{user.id}/deactivate', headers=headers).json()
        assert body['status'] == 'deactivated' and body['deactivated_at'] is not None

    def test_unknown_status_filter_is_422(self, client, admin_user, auth_headers):
        assert client.get('/admin/user?status=banana', headers=auth_headers(admin_user)).status_code == 422


class TestDeactivate:
    def test_deactivates_and_stamps_the_time(self, client, db, viewer_user, admin_user, auth_headers):
        before = datetime.now(timezone.utc)
        response = client.patch(f'/admin/user/{viewer_user.id}/deactivate', headers=auth_headers(admin_user))
        assert response.status_code == 200
        db.refresh(viewer_user)
        assert viewer_user.is_active is False and viewer_user.status is UserStatus.DEACTIVATED
        assert before - timedelta(seconds=5) <= viewer_user.deactivated_at <= datetime.now(timezone.utc)

    def test_existing_token_stops_working_immediately(self, client, viewer_user, admin_user, auth_headers):
        headers = auth_headers(viewer_user)
        assert client.get('/user/', headers=headers).status_code == 200
        client.patch(f'/admin/user/{viewer_user.id}/deactivate', headers=auth_headers(admin_user))
        assert client.get('/user/', headers=headers).status_code == 401

    def test_login_says_deactivated_not_pending(self, client, viewer_user, admin_user, auth_headers, make_user):
        make_user('pending_u', is_active=False)
        client.patch(f'/admin/user/{viewer_user.id}/deactivate', headers=auth_headers(admin_user))
        gone = login(client, viewer_user.username)
        pending = login(client, 'pending_u')
        assert gone.status_code == pending.status_code == 403
        assert 'deactivated' in gone.json()['detail']
        assert 'approval' in pending.json()['detail'] and 'deactivated' not in pending.json()['detail']

    def test_api_key_stops_working(self, client, tester_user, admin_user, auth_headers):
        key = client.post('/auth/api-key', headers=auth_headers(tester_user)).json()['api_key']
        headers = {'X-API-Key': key}
        assert client.post('/test-results/', json=submission(), headers=headers).status_code == 200
        client.patch(f'/admin/user/{tester_user.id}/deactivate', headers=auth_headers(admin_user))
        assert client.post('/test-results/', json=submission(), headers=headers).status_code == 401

    def test_their_results_are_kept(self, client, db, tester_user, admin_user, auth_headers):
        client.post('/test-results/', json=submission(), headers=auth_headers(tester_user))
        client.patch(f'/admin/user/{tester_user.id}/deactivate', headers=auth_headers(admin_user))
        row = client.get('/test-results/', headers=auth_headers(admin_user)).json()['items'][0]
        assert row['owner_id'] == tester_user.id

    def test_identity_stays_reserved(self, client, viewer_user, admin_user, auth_headers, sent_emails):
        client.patch(f'/admin/user/{viewer_user.id}/deactivate', headers=auth_headers(admin_user))
        body = {'username': viewer_user.username, 'email': 'other@example.com', 'first_name': 'a',
                'last_name': 'b', 'password': PASSWORD, 'role': 'viewer', 'phone_number': '1'}
        assert client.post('/auth/', json=body).status_code == 400

    def test_cannot_deactivate_yourself(self, client, db, admin_user, make_user, auth_headers):
        make_user('admin2', role='admin')
        response = client.patch(f'/admin/user/{admin_user.id}/deactivate', headers=auth_headers(admin_user))
        assert response.status_code == 400
        db.refresh(admin_user)
        assert admin_user.is_active is True

    @pytest.mark.parametrize('already', ['pending', 'deactivated'])
    def test_only_active_users_can_be_deactivated(self, client, make_user, admin_user, auth_headers, already):
        target = make_user('target', is_active=False)
        headers = auth_headers(admin_user)
        if already == 'deactivated':
            target.is_active = True
            client.patch(f'/admin/user/{target.id}/deactivate', headers=headers)
        assert client.patch(f'/admin/user/{target.id}/deactivate', headers=headers).status_code == 400

    def test_missing_user_is_404(self, client, admin_user, auth_headers):
        assert client.patch('/admin/user/999999/deactivate', headers=auth_headers(admin_user)).status_code == 404


class TestReactivate:
    def test_restores_access_and_clears_the_stamp(self, client, db, viewer_user, admin_user, auth_headers):
        headers = auth_headers(admin_user)
        client.patch(f'/admin/user/{viewer_user.id}/deactivate', headers=headers)
        body = client.patch(f'/admin/user/{viewer_user.id}/reactivate', headers=headers).json()
        assert body['status'] == 'active' and body['deactivated_at'] is None
        assert login(client, viewer_user.username).status_code == 200

    def test_only_deactivated_users_can_be_reactivated(self, client, make_user, viewer_user, admin_user, auth_headers):
        pending = make_user('pending_u', is_active=False)
        headers = auth_headers(admin_user)
        assert client.patch(f'/admin/user/{viewer_user.id}/reactivate', headers=headers).status_code == 400
        assert client.patch(f'/admin/user/{pending.id}/reactivate', headers=headers).status_code == 400

    def test_missing_user_is_404(self, client, admin_user, auth_headers):
        assert client.patch('/admin/user/999999/reactivate', headers=auth_headers(admin_user)).status_code == 404

    def test_round_trip_can_repeat(self, client, viewer_user, admin_user, auth_headers):
        headers = auth_headers(admin_user)
        for _ in range(2):
            assert client.patch(f'/admin/user/{viewer_user.id}/deactivate', headers=headers).status_code == 200
            assert client.patch(f'/admin/user/{viewer_user.id}/reactivate', headers=headers).status_code == 200


class TestApproveVersusReactivate:
    def test_approve_refuses_a_deactivated_user(self, client, viewer_user, admin_user, auth_headers, sent_emails):
        headers = auth_headers(admin_user)
        client.patch(f'/admin/user/{viewer_user.id}/deactivate', headers=headers)
        response = client.patch(f'/admin/user/{viewer_user.id}/approve', headers=headers)
        assert response.status_code == 400 and 'reactivate' in response.json()['detail']
        assert sent_emails == []

    def test_approve_still_works_for_pending(self, client, make_user, admin_user, auth_headers, sent_emails):
        pending = make_user('pending_u', is_active=False)
        assert client.patch(f'/admin/user/{pending.id}/approve', headers=auth_headers(admin_user)).status_code == 204
        assert len(sent_emails) == 1


class TestChangeRole:
    def test_changes_role_and_returns_the_user(self, client, viewer_user, admin_user, auth_headers):
        response = client.patch(f'/admin/user/{viewer_user.id}/role', json={'role': 'tester'},
                                headers=auth_headers(admin_user))
        assert response.status_code == 200 and response.json()['role'] == 'tester'

    def test_takes_effect_on_an_existing_token_immediately(self, client, viewer_user, admin_user, auth_headers):
        viewer_headers = auth_headers(viewer_user)
        body = submission()
        assert client.post('/test-results/', json=body, headers=viewer_headers).status_code == 403
        client.patch(f'/admin/user/{viewer_user.id}/role', json={'role': 'tester'}, headers=auth_headers(admin_user))
        assert client.post('/test-results/', json=body, headers=viewer_headers).status_code == 200

    def test_promote_to_admin_and_demote_again(self, client, viewer_user, admin_user, auth_headers):
        admin_headers, user_headers = auth_headers(admin_user), auth_headers(viewer_user)
        client.patch(f'/admin/user/{viewer_user.id}/role', json={'role': 'admin'}, headers=admin_headers)
        assert client.get('/admin/user', headers=user_headers).status_code == 200
        client.patch(f'/admin/user/{viewer_user.id}/role', json={'role': 'viewer'}, headers=admin_headers)
        assert client.get('/admin/user', headers=user_headers).status_code == 403

    def test_same_role_is_a_harmless_no_op(self, client, viewer_user, admin_user, auth_headers):
        response = client.patch(f'/admin/user/{viewer_user.id}/role', json={'role': 'viewer'},
                                headers=auth_headers(admin_user))
        assert response.status_code == 200 and response.json()['role'] == 'viewer'

    def test_cannot_change_your_own_role(self, client, admin_user, make_user, auth_headers):
        make_user('admin2', role='admin')
        response = client.patch(f'/admin/user/{admin_user.id}/role', json={'role': 'viewer'},
                                headers=auth_headers(admin_user))
        assert response.status_code == 400

    @pytest.mark.parametrize('role', ['root', '', None, 'ADMIN'])
    def test_invalid_role_is_422(self, client, viewer_user, admin_user, auth_headers, role):
        response = client.patch(f'/admin/user/{viewer_user.id}/role', json={'role': role},
                                headers=auth_headers(admin_user))
        assert response.status_code == 422

    def test_missing_user_is_404(self, client, admin_user, auth_headers):
        response = client.patch('/admin/user/999999/role', json={'role': 'viewer'}, headers=auth_headers(admin_user))
        assert response.status_code == 404

    def test_pending_users_can_have_their_role_corrected_before_approval(self, client, db, make_user, admin_user, auth_headers):
        pending = make_user('pending_u', role='viewer', is_active=False)
        client.patch(f'/admin/user/{pending.id}/role', json={'role': 'tester'}, headers=auth_headers(admin_user))
        db.refresh(pending)
        assert (pending.role, pending.is_active) == ('tester', False)


class TestResetPassword:
    def test_new_password_works_and_old_one_does_not(self, client, viewer_user, admin_user, auth_headers, sent_emails):
        response = client.put(f'/admin/user/{viewer_user.id}/password', json={'new_password': 'brand-new-pass1'},
                              headers=auth_headers(admin_user))
        assert response.status_code == 204
        assert login(client, viewer_user.username, 'brand-new-pass1').status_code == 200
        assert login(client, viewer_user.username, PASSWORD).status_code == 401

    def test_user_is_emailed_without_the_password(self, client, viewer_user, admin_user, auth_headers, sent_emails):
        client.put(f'/admin/user/{viewer_user.id}/password', json={'new_password': 'brand-new-pass1'},
                   headers=auth_headers(admin_user))
        assert [m['to'] for m in sent_emails] == [viewer_user.email]
        assert 'brand-new-pass1' not in sent_emails[0]['subject'] + sent_emails[0]['body']

    def test_too_short_is_422_and_sends_nothing(self, client, viewer_user, admin_user, auth_headers, sent_emails):
        response = client.put(f'/admin/user/{viewer_user.id}/password', json={'new_password': 'short'},
                              headers=auth_headers(admin_user))
        assert response.status_code == 422 and sent_emails == []

    def test_missing_user_is_404(self, client, admin_user, auth_headers, sent_emails):
        response = client.put('/admin/user/999999/password', json={'new_password': 'brand-new-pass1'},
                              headers=auth_headers(admin_user))
        assert response.status_code == 404 and sent_emails == []

    def test_works_for_deactivated_users_without_reactivating_them(self, client, db, viewer_user, admin_user, auth_headers, sent_emails):
        headers = auth_headers(admin_user)
        client.patch(f'/admin/user/{viewer_user.id}/deactivate', headers=headers)
        assert client.put(f'/admin/user/{viewer_user.id}/password', json={'new_password': 'brand-new-pass1'},
                          headers=headers).status_code == 204
        db.refresh(viewer_user)
        assert viewer_user.is_active is False


class TestDeleteStillWorksWithTheGuards:
    def test_can_delete_another_admin_when_one_remains(self, client, db, two_admins, auth_headers):
        first, second = two_admins
        assert client.delete(f'/admin/user/{second.id}', headers=auth_headers(first)).status_code == 204
        assert db.get(Users, second.id) is None


class TestLastActiveAdminGuard:
    """Sequentially the self-guards already make this unreachable through the API
    (the acting admin is always an active admin). It protects against two admins
    acting on each other at once, so it is tested at the service level with an
    acting user who is not an admin."""

    def test_cannot_deactivate_the_last_active_admin(self, db, admin_user):
        with pytest.raises(BadRequestError, match='administrator'):
            user_service.deactivate_user(db, admin_user.id, acting_user_id=999999)
        assert db.get(Users, admin_user.id).is_active is True

    def test_cannot_delete_the_last_active_admin(self, db, admin_user):
        with pytest.raises(BadRequestError, match='administrator'):
            user_service.delete_user(db, admin_user.id, acting_user_id=999999)
        assert db.get(Users, admin_user.id) is not None

    def test_cannot_demote_the_last_active_admin(self, db, admin_user):
        with pytest.raises(BadRequestError, match='administrator'):
            user_service.change_role(db, admin_user.id, Role.VIEWER, acting_user_id=999999)
        assert db.get(Users, admin_user.id).role == 'admin'

    def test_inactive_admins_do_not_count(self, db, admin_user, make_user):
        make_user('admin_off', role='admin', is_active=False)
        with pytest.raises(BadRequestError):
            user_service.deactivate_user(db, admin_user.id, acting_user_id=999999)

    def test_allowed_when_another_active_admin_exists(self, db, two_admins):
        first, second = two_admins
        user_service.deactivate_user(db, first.id, acting_user_id=second.id)
        assert db.get(Users, first.id).is_active is False
        with pytest.raises(BadRequestError):  # now second is the last one
            user_service.deactivate_user(db, second.id, acting_user_id=999999)

    def test_non_admins_are_unaffected_by_the_guard(self, db, admin_user, viewer_user):
        user_service.deactivate_user(db, viewer_user.id, acting_user_id=admin_user.id)
        user_service.delete_user(db, viewer_user.id, acting_user_id=admin_user.id)

    def test_missing_user_is_not_found(self, db):
        with pytest.raises(NotFoundError):
            user_service.change_role(db, 999999, Role.VIEWER, acting_user_id=1)


class TestDatabaseInvariant:
    def test_an_active_user_cannot_carry_a_deactivation_stamp(self, db, viewer_user):
        viewer_user.deactivated_at = datetime.now(timezone.utc)
        with pytest.raises(IntegrityError):
            db.flush()
