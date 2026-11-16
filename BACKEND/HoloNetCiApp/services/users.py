from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..enums import Role
from ..exceptions import (BadRequestError, ConflictError, ForbiddenError, NotFoundError,
                          UnauthorizedError)
from ..models import Users
from ..schemas.users import NewUserBase
from ..security import (hash_api_key, hash_password, new_api_key, normalize_identity,
                        verify_password)
from . import settings as settings_service


def commit_or_conflict(db: Session, detail: str = 'Username or email is already registered.') -> None:
    # The availability pre-check is racy; the DB unique constraints are the
    # real guard, so a lost race must surface as a conflict, not a 500.
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError(detail)


def ensure_username_and_email_available(db: Session, username: str, email: str) -> None:
    if db.query(Users).filter(Users.username == username).first() is not None:
        raise ConflictError('Username is already taken.')
    if db.query(Users).filter(Users.email == email).first() is not None:
        raise ConflictError('Email is already registered.')


def get_user(db: Session, user_id: int) -> Users:
    user = db.get(Users, user_id)
    if user is None:
        raise NotFoundError('User not found.')
    return user


def list_users(db: Session, is_active: Optional[bool] = None) -> list[Users]:
    query = db.query(Users)
    if is_active is not None:
        query = query.filter(Users.is_active.is_(is_active))
    return query.order_by(Users.id).all()


def list_active_admins(db: Session) -> list[Users]:
    return db.query(Users).filter(Users.role == Role.ADMIN.value, Users.is_active.is_(True)).all()


def create_user(db: Session, data: NewUserBase, role: Role, is_active: bool) -> Users:
    ensure_username_and_email_available(db, data.username, data.email)
    user = Users(
        email=data.email,
        username=data.username,
        first_name=data.first_name,
        last_name=data.last_name,
        role=role.value,
        hashed_password=hash_password(data.password),
        is_active=is_active,
        phone_number=data.phone_number,
    )
    db.add(user)
    commit_or_conflict(db)
    return user


def register_user(db: Session, data) -> Users:
    """Self-registration: always inactive until an admin approves."""
    if not settings_service.self_signup_enabled(db):
        raise ForbiddenError('Self-registration is currently disabled.')
    return create_user(db, data, role=Role(data.role), is_active=False)


def approve_user(db: Session, user_id: int) -> Users:
    user = get_user(db, user_id)
    if user.is_active:
        raise BadRequestError('User is already active.')
    user.is_active = True
    db.commit()
    return user


def delete_user(db: Session, user_id: int, acting_user_id: int) -> None:
    user = get_user(db, user_id)
    if user.id == acting_user_id:
        raise BadRequestError('You cannot delete your own account.')
    db.delete(user)
    db.commit()


def authenticate(db: Session, username: str, password: str) -> Users:
    user = db.query(Users).filter(Users.username == normalize_identity(username)).first()
    if user is None or not verify_password(password, user.hashed_password):
        raise UnauthorizedError('Could not validate user.')
    if not user.is_active:
        raise ForbiddenError('Account is not active. Awaiting administrator approval.')
    return user


def change_password(db: Session, user_id: int, current_password: str, new_password: str) -> None:
    user = get_user(db, user_id)
    if not verify_password(current_password, user.hashed_password):
        raise UnauthorizedError('Error on password change')
    user.hashed_password = hash_password(new_password)
    db.commit()


def change_email(db: Session, user_id: int, new_email: str) -> None:
    taken = db.query(Users).filter(Users.email == new_email, Users.id != user_id).first()
    if taken is not None:
        raise ConflictError('Email is already registered.')
    user = get_user(db, user_id)
    user.email = new_email
    commit_or_conflict(db, 'Email is already registered.')


def issue_api_key(db: Session, user_id: int) -> str:
    """Replace the user's API key. Only the hash is stored; the plaintext is returned once."""
    raw_key = new_api_key()
    user = get_user(db, user_id)
    user.api_key_hash = hash_api_key(raw_key)
    db.commit()
    return raw_key
