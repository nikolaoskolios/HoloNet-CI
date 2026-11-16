from typing import Annotated, Optional

from fastapi import Depends, HTTPException
from fastapi.security import APIKeyHeader, OAuth2PasswordBearer
from sqlalchemy.orm import Session
from starlette import status

from .database import SessionLocal
from .enums import Role, SUBMITTER_ROLES
from .models import Users
from .security import decode_access_token, hash_api_key

oauth2_bearer = OAuth2PasswordBearer(tokenUrl='auth/token')
oauth2_bearer_optional = OAuth2PasswordBearer(tokenUrl='auth/token', auto_error=False)
api_key_header = APIKeyHeader(name='X-API-Key', auto_error=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


db_dependency = Annotated[Session, Depends(get_db)]


def _identity(user: Users) -> dict:
    return {'username': user.username, 'id': user.id, 'user_role': user.role}


async def get_current_user(token: Annotated[str, Depends(oauth2_bearer)], db: db_dependency) -> dict:
    unauthorized = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Could not validate user.')
    payload = decode_access_token(token)
    if payload is None or payload.get('id') is None:
        raise unauthorized

    # The token only proves who the caller is. Role and active state come from
    # the database on every request, so demotions, deactivations and deletions
    # take effect immediately instead of when the token expires.
    user = db.get(Users, payload['id'])
    if user is None or not user.is_active:
        raise unauthorized
    return _identity(user)


async def get_current_user_or_api_key(
        db: db_dependency,
        token: Annotated[Optional[str], Depends(oauth2_bearer_optional)] = None,
        api_key: Annotated[Optional[str], Depends(api_key_header)] = None) -> dict:
    if token is not None:
        return await get_current_user(token, db)

    if api_key is not None:
        user = db.query(Users).filter(Users.api_key_hash == hash_api_key(api_key)).first()
        if user is not None and user.is_active:
            return _identity(user)

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Could not validate credentials.')


async def require_admin(user: Annotated[dict, Depends(get_current_user)]) -> dict:
    if user['user_role'] != Role.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='Administrator access required.')
    return user


async def require_submitter(user: Annotated[dict, Depends(get_current_user_or_api_key)]) -> dict:
    if user['user_role'] not in SUBMITTER_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail='Tester or administrator access required.')
    return user


user_dependency = Annotated[dict, Depends(get_current_user)]
admin_dependency = Annotated[dict, Depends(require_admin)]
# tester/admin only; accepts a login JWT or an X-API-Key header (CI systems).
submitter_dependency = Annotated[dict, Depends(require_submitter)]
