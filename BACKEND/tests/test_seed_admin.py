import sys
from unittest import mock

import pytest
from HoloNetCiApp import seed_admin
from HoloNetCiApp.models import Users
from .conftest import PASSWORD
from .test_auth import login


@pytest.fixture
def run_seed(db, monkeypatch):
    # Route the script through the rolled-back test session instead of a real commit.
    monkeypatch.setattr(seed_admin, 'SessionLocal', lambda: db)
    monkeypatch.setattr(db, 'close', lambda: None)

    def run(*argv, password=PASSWORD, confirm=None):
        with mock.patch('getpass.getpass', side_effect=[password, confirm if confirm is not None else password]), \
             mock.patch.object(sys, 'argv', ['seed_admin', *argv]):
            return seed_admin.main()
    return run


def test_creates_an_active_admin_who_can_log_in(client, db, run_seed):
    assert run_seed('--username', 'boss', '--email', 'boss@example.com') == 0
    user = db.query(Users).one()
    assert (user.role, user.is_active) == ('admin', True)
    assert login(client, 'boss').status_code == 200


def test_username_and_email_are_lowercased(db, run_seed):
    assert run_seed('--username', 'BOSS', '--email', 'Boss@Example.COM') == 0
    user = db.query(Users).one()
    assert (user.username, user.email) == ('boss', 'boss@example.com')


def test_password_is_stored_hashed(db, run_seed):
    run_seed('--username', 'boss', '--email', 'boss@example.com')
    assert db.query(Users).one().hashed_password != PASSWORD


@pytest.mark.parametrize('email', ['nope', 'a@', '@example.com'])
def test_invalid_email_is_refused(db, run_seed, email):
    assert run_seed('--username', 'boss', '--email', email) == 1
    assert db.query(Users).count() == 0


def test_short_password_is_refused(db, run_seed):
    assert run_seed('--username', 'boss', '--email', 'boss@example.com', password='short') == 1
    assert db.query(Users).count() == 0


def test_mismatched_confirmation_is_refused(db, run_seed):
    assert run_seed('--username', 'boss', '--email', 'boss@example.com', confirm='different-pass1') == 1
    assert db.query(Users).count() == 0


def test_duplicate_username_or_email_is_refused(make_user, db, run_seed):
    make_user('boss', email='boss@example.com')
    assert run_seed('--username', 'BOSS', '--email', 'other@example.com') == 1
    assert run_seed('--username', 'someone', '--email', 'Boss@Example.com') == 1
    assert db.query(Users).count() == 1
