"""The service layer is plain Python: no FastAPI, no HTTP status codes."""
import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from HoloNetCiApp.enums import Role
from HoloNetCiApp.exceptions import (BadRequestError, ConflictError, ForbiddenError, NotFoundError,
                                     UnauthorizedError, UnprocessableError)
from HoloNetCiApp.models import AppSettings, Users
from HoloNetCiApp.schemas.users import AdminCreateUserRequest, SelfRegisterRequest
from HoloNetCiApp.services import settings as settings_service
from HoloNetCiApp.services import test_results as result_service
from HoloNetCiApp.services import users as user_service
from .conftest import PASSWORD


def new_user_data(username='svc_user', role='viewer', cls=SelfRegisterRequest, **overrides):
    return cls(**{'username': username, 'email': f'{username}@example.com', 'first_name': 'A',
                  'last_name': 'B', 'password': PASSWORD, 'phone_number': '1', 'role': role, **overrides})


class TestRoleIsAClosedSet:
    def test_self_registration_schema_rejects_admin(self):
        with pytest.raises(ValidationError):
            new_user_data(role='admin')

    def test_self_registration_schema_accepts_viewer_and_tester(self):
        assert new_user_data(role='viewer').role is Role.VIEWER
        assert new_user_data(role='tester').role is Role.TESTER

    def test_admin_schema_accepts_all_roles_and_nothing_else(self):
        for role in Role:
            assert new_user_data(cls=AdminCreateUserRequest, role=role.value).role is role
        with pytest.raises(ValidationError):
            new_user_data(cls=AdminCreateUserRequest, role='root')

    def test_database_itself_rejects_an_unknown_role(self, db):
        db.add(Users(username='rogue', email='rogue@example.com', first_name='a', last_name='b',
                     hashed_password='x', role='superuser', is_active=True))
        with pytest.raises(IntegrityError):
            db.flush()

    def test_role_is_stored_as_a_plain_string(self, db):
        user = user_service.create_user(db, new_user_data(), role=Role.TESTER, is_active=True)
        assert user.role == 'tester' and type(user.role) is str


class TestUserService:
    def test_register_creates_an_inactive_user(self, db):
        user = user_service.register_user(db, new_user_data())
        assert user.is_active is False

    def test_register_is_forbidden_when_signup_disabled(self, db):
        settings_service.set_self_signup(db, False)
        with pytest.raises(ForbiddenError):
            user_service.register_user(db, new_user_data())

    def test_duplicate_raises_conflict(self, db):
        user_service.create_user(db, new_user_data(), role=Role.VIEWER, is_active=True)
        with pytest.raises(ConflictError):
            user_service.create_user(db, new_user_data(), role=Role.VIEWER, is_active=True)

    def test_approve_rules(self, db):
        pending = user_service.register_user(db, new_user_data())
        assert user_service.approve_user(db, pending.id).is_active is True
        with pytest.raises(BadRequestError):
            user_service.approve_user(db, pending.id)
        with pytest.raises(NotFoundError):
            user_service.approve_user(db, 999999)

    def test_authenticate_outcomes(self, db):
        user_service.create_user(db, new_user_data(), role=Role.VIEWER, is_active=True)
        user_service.register_user(db, new_user_data('pending_one'))
        assert user_service.authenticate(db, 'SVC_USER', PASSWORD).username == 'svc_user'
        with pytest.raises(UnauthorizedError):
            user_service.authenticate(db, 'svc_user', 'wrong-password')
        with pytest.raises(UnauthorizedError):
            user_service.authenticate(db, 'nobody', PASSWORD)
        with pytest.raises(ForbiddenError):
            user_service.authenticate(db, 'pending_one', PASSWORD)

    def test_cannot_delete_yourself(self, db):
        user = user_service.create_user(db, new_user_data(), role=Role.ADMIN, is_active=True)
        with pytest.raises(BadRequestError):
            user_service.delete_user(db, user.id, acting_user_id=user.id)

    def test_only_active_admins_are_listed_for_notification(self, db):
        user_service.create_user(db, new_user_data('adm_on'), role=Role.ADMIN, is_active=True)
        user_service.create_user(db, new_user_data('adm_off'), role=Role.ADMIN, is_active=False)
        user_service.create_user(db, new_user_data('plain'), role=Role.VIEWER, is_active=True)
        assert [u.username for u in user_service.list_active_admins(db)] == ['adm_on']

    def test_missing_settings_row_means_signup_is_enabled(self, db):
        db.query(AppSettings).delete()
        assert settings_service.self_signup_enabled(db) is True


class TestResultService:
    def test_invalid_query_is_an_unprocessable_error(self, db):
        with pytest.raises(UnprocessableError, match='Invalid query'):
            result_service.query_results(db, 'bogus = 1', 0, 10)

    def test_missing_result_is_not_found(self, db):
        with pytest.raises(NotFoundError):
            result_service.get_result(db, 999999)
        with pytest.raises(NotFoundError):
            result_service.delete_result(db, 999999)


class TestDomainErrorsBecomeJsonResponses:
    @pytest.mark.parametrize('error,status', [
        (BadRequestError, 400), (UnauthorizedError, 401), (ForbiddenError, 403),
        (NotFoundError, 404), (ConflictError, 400), (UnprocessableError, 422)])
    def test_status_codes(self, error, status):
        assert error('boom').status_code == status and error('boom').detail == 'boom'

    def test_handler_renders_detail(self, client, admin_user, auth_headers):
        response = client.delete('/admin/user/999999', headers=auth_headers(admin_user))
        assert response.status_code == 404 and response.json() == {'detail': 'User not found.'}
