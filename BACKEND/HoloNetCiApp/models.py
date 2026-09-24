from .database import Base
from sqlalchemy import Column, Integer, String, Boolean, Float, Date, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB


class Users(Base):
    __tablename__ = 'users'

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

class TestResults(Base):
    __tablename__ = 'test_results'
    __test__ = False  # not a pytest test class, despite the name

    id = Column(Integer, primary_key=True, index=True)
    test_date = Column(Date)
    build = Column(String, unique=True)
    owner_id = Column(Integer, ForeignKey("users.id"))
    overall_test_rate = Column(Float, nullable=True)
    build_type = Column(String, nullable=True)
    build_metadata = Column(JSONB, nullable=True)
    test_scores = Column(JSONB, nullable=True)
