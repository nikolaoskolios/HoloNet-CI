from sqlalchemy.orm import Session

from ..models import AppSettings

SETTINGS_ROW_ID = 1


def get_settings(db: Session) -> AppSettings:
    return db.get(AppSettings, SETTINGS_ROW_ID)


def self_signup_enabled(db: Session) -> bool:
    settings = get_settings(db)
    return settings is None or settings.self_signup_enabled


def set_self_signup(db: Session, enabled: bool) -> AppSettings:
    settings = get_settings(db)
    settings.self_signup_enabled = enabled
    db.commit()
    return settings
