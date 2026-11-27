from .database import Base
from .enums import Role, UserStatus
from sqlalchemy import CheckConstraint, Column, DateTime, Integer, String, Boolean, Float, Date, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB


class Users(Base):
    __tablename__ = 'users'
    # Usernames and emails are always stored lowercase, so the plain UNIQUE
    # constraints are effectively case-insensitive. Enforced here so no write
    # path (API, seed script, manual SQL) can bypass it.
    __table_args__ = (
        CheckConstraint('username = lower(username)', name='username_lowercase'),
        CheckConstraint('email = lower(email)', name='email_lowercase'),
        CheckConstraint('NOT (is_active AND deactivated_at IS NOT NULL)', name='deactivated_implies_inactive'),
        CheckConstraint('role IN (' + ', '.join(f"'{r.value}'" for r in Role) + ')', name='role_valid'),
    )

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True)
    username = Column(String, unique=True)
    first_name = Column(String)
    last_name = Column(String)
    hashed_password = Column(String)
    is_active = Column(Boolean, default=True)
    role = Column(String)
    phone_number = Column(String)
    api_key_hash = Column(String, unique=True, nullable=True)
    deactivated_at = Column(DateTime(timezone=True), nullable=True)

    @property
    def status(self) -> UserStatus:
        if self.is_active:
            return UserStatus.ACTIVE
        return UserStatus.DEACTIVATED if self.deactivated_at is not None else UserStatus.PENDING

class TestResults(Base):
    __tablename__ = 'test_results'
    __test__ = False  # not a pytest test class, despite the name

    id = Column(Integer, primary_key=True, index=True)
    test_date = Column(Date)
    build = Column(String, unique=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    overall_test_rate = Column(Float, nullable=True)
    build_type = Column(String, nullable=True)
    build_metadata = Column(JSONB, nullable=True)
    test_scores = Column(JSONB, nullable=True)


class AppSettings(Base):
    __tablename__ = 'app_settings'

    id = Column(Integer, primary_key=True)
    self_signup_enabled = Column(Boolean, default=True, nullable=False)
