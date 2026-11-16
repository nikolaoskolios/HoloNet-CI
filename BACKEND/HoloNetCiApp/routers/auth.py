from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.security import OAuth2PasswordRequestForm
from starlette import status

from .. import notifications
from ..dependencies import db_dependency, user_dependency
from ..rate_limit import limiter
from ..schemas.auth import ApiKeyResponse, Token
from ..schemas.users import SelfRegisterRequest
from ..security import create_access_token
from ..services import users as user_service

router = APIRouter(
    prefix='/auth',
    tags=['auth']
)

AUTH_RATE_LIMIT = '15/minute'
ACCESS_TOKEN_LIFETIME = timedelta(minutes=20)


@router.post("/", status_code=status.HTTP_201_CREATED)
@limiter.limit(AUTH_RATE_LIMIT)
async def register(request: Request, db: db_dependency, background_tasks: BackgroundTasks,
                   register_request: SelfRegisterRequest):
    user = user_service.register_user(db, register_request)
    notifications.notify_admins_of_signup(background_tasks, user_service.list_active_admins(db), user)


@router.post("/token", response_model=Token)
@limiter.limit(AUTH_RATE_LIMIT)
async def login_for_access_token(request: Request,
                                 form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
                                 db: db_dependency):
    user = user_service.authenticate(db, form_data.username, form_data.password)
    token = create_access_token(user.username, user.id, user.role, ACCESS_TOKEN_LIFETIME)
    return {'access_token': token, 'token_type': 'bearer'}


@router.post("/api-key", response_model=ApiKeyResponse)
@limiter.limit(AUTH_RATE_LIMIT)
async def generate_api_key(request: Request, db: db_dependency, user: user_dependency):
    """Generate a new long-lived API key for the logged-in user, replacing
    any previous one. The plaintext key is only ever returned here - only
    its hash is stored, so save it somewhere safe."""
    return {'api_key': user_service.issue_api_key(db, user['id'])}
