"""Test setup: a dedicated Postgres test database, built from the real Alembic
migrations (so the overall_test_rate trigger is exercised), with every test
wrapped in a transaction that is rolled back. The dev database is never touched.
"""
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / '.env')

# Must happen before the app is imported: database.py reads DATABASE_URL at import time.
_dev_url = make_url(os.environ['DATABASE_URL'])
_test_url = make_url(os.environ.get('TEST_DATABASE_URL') or _dev_url.set(database=f'{_dev_url.database}_test'))
assert _test_url.database.endswith('_test'), 'Refusing to run tests against a non-test database'
os.environ['DATABASE_URL'] = _test_url.render_as_string(hide_password=False)

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from HoloNetCiApp.database import engine
from HoloNetCiApp.main import app
from HoloNetCiApp.models import Users
from HoloNetCiApp.rate_limit import limiter
from HoloNetCiApp import dependencies, notifications
from HoloNetCiApp.security import create_access_token, hash_password

PASSWORD = 'correct-horse-1'
_PASSWORD_HASH = hash_password(PASSWORD)  # hashed once; bcrypt is deliberately slow


@pytest.fixture(scope='session', autouse=True)
def _database():
    admin_engine = create_engine(_dev_url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    with admin_engine.connect() as conn:
        exists = conn.execute(text('SELECT 1 FROM pg_database WHERE datname = :n'),
                              {'n': _test_url.database}).first()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{_test_url.database}"'))
    admin_engine.dispose()

    # Wipe the schema rather than 'alembic downgrade base': a run that was
    # interrupted, or a migration edited after being applied, must never be
    # able to wedge the suite.
    test_engine = create_engine(_test_url, isolation_level='AUTOCOMMIT')
    with test_engine.connect() as conn:
        conn.execute(text('DROP SCHEMA public CASCADE'))
        conn.execute(text('CREATE SCHEMA public'))
    test_engine.dispose()

    config = Config(str(BACKEND_DIR / 'alembic.ini'))
    config.set_main_option('script_location', str(BACKEND_DIR / 'alembic'))
    command.upgrade(config, 'head')
    yield
    engine.dispose()


@pytest.fixture
def db():
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode='create_savepoint')
    yield session
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def client(db):
    def override_get_db():
        yield db

    app.dependency_overrides[dependencies.get_db] = override_get_db
    limiter.enabled = False
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def sent_emails(monkeypatch):
    sent = []

    def record(to, subject, body):
        sent.append({'to': to, 'subject': subject, 'body': body})

    monkeypatch.setattr(notifications, 'send_email', record)
    return sent


@pytest.fixture
def make_user(db):
    def _make(username, role='viewer', is_active=True, email=None):
        user = Users(username=username, email=email or f'{username}@example.com',
                     first_name='First', last_name='Last', phone_number='123',
                     hashed_password=_PASSWORD_HASH, role=role, is_active=is_active)
        db.add(user)
        db.commit()
        return user
    return _make


@pytest.fixture
def auth_headers():
    def _headers(user):
        token = create_access_token(user.username, user.id, user.role, timedelta(minutes=5))
        return {'Authorization': f'Bearer {token}'}
    return _headers


@pytest.fixture
def admin_user(make_user):
    return make_user('admin1', role='admin')


@pytest.fixture
def tester_user(make_user):
    return make_user('tester1', role='tester')


@pytest.fixture
def viewer_user(make_user):
    return make_user('viewer1', role='viewer')
