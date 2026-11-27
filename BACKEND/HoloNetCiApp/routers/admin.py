from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Path
from starlette import status

from .. import notifications
from ..dependencies import admin_dependency, db_dependency
from ..enums import UserStatus
from ..schemas.settings import SignupSettings
from ..schemas.test_results import AdminUpdateTestResultRequest, TestResultResponse
from ..schemas.users import (AdminCreateUserRequest, AdminResetPasswordRequest, ChangeRoleRequest,
                             UserResponse)
from ..services import settings as settings_service
from ..services import test_results as result_service
from ..services import users as user_service

router = APIRouter(
    prefix='/admin',
    tags=['admin']
)


# --- test results -----------------------------------------------------------

@router.get("/test-results", status_code=status.HTTP_200_OK, response_model=List[TestResultResponse])
async def read_all_test_results(admin: admin_dependency, db: db_dependency):
    return result_service.list_all(db)


@router.put("/test-results/{test_result_id}", status_code=status.HTTP_204_NO_CONTENT)
async def update_test_result(admin: admin_dependency, db: db_dependency,
                             request: AdminUpdateTestResultRequest,
                             test_result_id: int = Path(gt=0)):
    result_service.replace_result(db, test_result_id, request)


@router.delete("/test-results/{test_result_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_result(admin: admin_dependency, db: db_dependency, test_result_id: int = Path(gt=0)):
    result_service.delete_result(db, test_result_id)


# --- users ------------------------------------------------------------------

@router.get("/user", status_code=status.HTTP_200_OK, response_model=List[UserResponse])
async def read_all_users(admin: admin_dependency, db: db_dependency,
                         is_active: Optional[bool] = None, status: Optional[UserStatus] = None):
    return user_service.list_users(db, is_active, status)


@router.post("/user", status_code=status.HTTP_201_CREATED)
async def create_user(admin: admin_dependency, db: db_dependency, request: AdminCreateUserRequest):
    user_service.create_user(db, request, role=request.role, is_active=True)


@router.delete("/user/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(admin: admin_dependency, db: db_dependency, user_id: int = Path(gt=0)):
    user_service.delete_user(db, user_id, acting_user_id=admin['id'])


@router.patch("/user/{user_id}/approve", status_code=status.HTTP_204_NO_CONTENT)
async def approve_user(admin: admin_dependency, db: db_dependency,
                       background_tasks: BackgroundTasks, user_id: int = Path(gt=0)):
    user = user_service.approve_user(db, user_id)
    notifications.notify_user_approved(background_tasks, user)


@router.patch("/user/{user_id}/role", status_code=status.HTTP_200_OK, response_model=UserResponse)
async def change_user_role(admin: admin_dependency, db: db_dependency, request: ChangeRoleRequest,
                           user_id: int = Path(gt=0)):
    return user_service.change_role(db, user_id, request.role, acting_user_id=admin['id'])


@router.patch("/user/{user_id}/deactivate", status_code=status.HTTP_200_OK, response_model=UserResponse)
async def deactivate_user(admin: admin_dependency, db: db_dependency, user_id: int = Path(gt=0)):
    return user_service.deactivate_user(db, user_id, acting_user_id=admin['id'])


@router.patch("/user/{user_id}/reactivate", status_code=status.HTTP_200_OK, response_model=UserResponse)
async def reactivate_user(admin: admin_dependency, db: db_dependency, user_id: int = Path(gt=0)):
    return user_service.reactivate_user(db, user_id)


@router.put("/user/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_user_password(admin: admin_dependency, db: db_dependency, background_tasks: BackgroundTasks,
                              request: AdminResetPasswordRequest, user_id: int = Path(gt=0)):
    user = user_service.reset_password(db, user_id, request.new_password)
    notifications.notify_password_reset(background_tasks, user)


# --- settings ---------------------------------------------------------------

@router.get("/settings/signup", status_code=status.HTTP_200_OK, response_model=SignupSettings)
async def get_signup_setting(admin: admin_dependency, db: db_dependency):
    return settings_service.get_settings(db)


@router.put("/settings/signup", status_code=status.HTTP_200_OK, response_model=SignupSettings)
async def set_signup_setting(admin: admin_dependency, db: db_dependency, request: SignupSettings):
    return settings_service.set_self_signup(db, request.self_signup_enabled)
