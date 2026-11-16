from fastapi import APIRouter
from starlette import status

from ..dependencies import db_dependency, user_dependency
from ..schemas.users import ChangeEmailRequest, ChangePasswordRequest, UserResponse
from ..services import users as user_service

router = APIRouter(
    prefix='/user',
    tags=['user']
)


@router.get('/', status_code=status.HTTP_200_OK, response_model=UserResponse)
async def get_user(user: user_dependency, db: db_dependency):
    return user_service.get_user(db, user['id'])


@router.put("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(user: user_dependency, db: db_dependency, request: ChangePasswordRequest):
    user_service.change_password(db, user['id'], request.password, request.new_password)


@router.put("/email", status_code=status.HTTP_204_NO_CONTENT)
async def change_email(user: user_dependency, db: db_dependency, request: ChangeEmailRequest):
    user_service.change_email(db, user['id'], request.email)
