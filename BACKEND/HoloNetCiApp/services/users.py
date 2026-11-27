from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..enums import Role, UserStatus
from ..exceptions import (BadRequestError, ConflictError, ForbiddenError, NotFoundError,
                          UnauthorizedError)
from ..models import Users
from ..schemas.users import NewUserBase
from ..security import (hash_api_key, hash_password, new_api_key, normalize_identity,
                        verify_password)
from . import settings as settings_service


# Arbitrary constant identifying the 'last active admin' advisory lock.
ADMIN_GUARD_LOCK_KEY = 7_310_001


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


def list_users(db: Session, is_active: Optional[bool] = None,
               status: Optional[UserStatus] = None) -> list[Users]:
    query = db.query(Users)
    if is_active is not None:
        query = query.filter(Users.is_active.is_(is_active))
    if status is UserStatus.ACTIVE:
        query = query.filter(Users.is_active.is_(True))
    elif status is UserStatus.PENDING:
        query = query.filter(Users.is_active.is_(False), Users.deactivated_at.is_(None))
    elif status is UserStatus.DEACTIVATED:
        query = query.filter(Users.is_active.is_(False), Users.deactivated_at.is_not(None))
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


def _ensure_not_last_active_admin(db: Session, user: Users) -> None:
    """Refuse to remove the last active admin (demote / deactivate / delete).

    The acting admin can't target themselves, so this only fires when two admins
    act on each other concurrently. A transaction-scoped advisory lock serialises
    them (released on commit/rollback): the second request blocks, then counts the
    admins left after the first one committed, and is refused. One global lock
    rather than row locks, so there is no lock-ordering deadlock to reason about.
    """
    if user.role != Role.ADMIN.value or not user.is_active:
        return
    db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': ADMIN_GUARD_LOCK_KEY})
    active_admins = (db.query(Users)
                     .filter(Users.role == Role.ADMIN.value, Users.is_active.is_(True))
                     .count())
    if active_admins <= 1:
        raise BadRequestError('At least one active administrator is required.')


def approve_user(db: Session, user_id: int) -> Users:
    user = get_user(db, user_id)
    if user.status is UserStatus.ACTIVE:
        raise BadRequestError('User is already active.')
    if user.status is UserStatus.DEACTIVATED:
        raise BadRequestError('User was deactivated; reactivate them instead of approving.')
    user.is_active = True
    db.commit()
    return user


def deactivate_user(db: Session, user_id: int, acting_user_id: int) -> Users:
    user = get_user(db, user_id)
    if user.id == acting_user_id:
        raise BadRequestError('You cannot deactivate your own account.')
    if user.status is not UserStatus.ACTIVE:
        raise BadRequestError('Only active users can be deactivated.')
    _ensure_not_last_active_admin(db, user)
    user.is_active = False
    user.deactivated_at = datetime.now(timezone.utc)
    db.commit()
    return user


def reactivate_user(db: Session, user_id: int) -> Users:
    user = get_user(db, user_id)
    if user.status is not UserStatus.DEACTIVATED:
        raise BadRequestError('Only deactivated users can be reactivated.')
    user.is_active = True
    user.deactivated_at = None
    db.commit()
    return user


def change_role(db: Session, user_id: int, role: Role, acting_user_id: int) -> Users:
    user = get_user(db, user_id)
    if user.id == acting_user_id:
        raise BadRequestError('You cannot change your own role.')
    if user.role == role.value:
        return user
    if user.role == Role.ADMIN.value:
        _ensure_not_last_active_admin(db, user)
    user.role = role.value
    db.commit()
    return user


def reset_password(db: Session, user_id: int, new_password: str) -> Users:
    user = get_user(db, user_id)
    user.hashed_password = hash_password(new_password)
    db.commit()
    return user


def delete_user(db: Session, user_id: int, acting_user_id: int) -> None:
    user = get_user(db, user_id)
    if user.id == acting_user_id:
        raise BadRequestError('You cannot delete your own account.')
    _ensure_not_last_active_admin(db, user)
    db.delete(user)
    db.commit()


def authenticate(db: Session, username: str, password: str) -> Users:
    user = db.query(Users).filter(Users.username == normalize_identity(username)).first()
    if user is None or not verify_password(password, user.hashed_password):
        raise UnauthorizedError('Could not validate user.')
    if user.status is UserStatus.DEACTIVATED:
        raise ForbiddenError('Account has been deactivated. Contact an administrator.')
    if user.status is UserStatus.PENDING:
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
