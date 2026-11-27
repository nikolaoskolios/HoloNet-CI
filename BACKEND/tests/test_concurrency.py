"""Real concurrency: two database connections, committed data, no rollback fixture."""
import threading
from datetime import datetime, timezone

import pytest

from HoloNetCiApp.database import SessionLocal
from HoloNetCiApp.exceptions import BadRequestError
from HoloNetCiApp.models import Users
from HoloNetCiApp.services import users as user_service
from .conftest import _PASSWORD_HASH


@pytest.fixture
def two_committed_admins():
    session = SessionLocal()
    admins = [Users(username=f'race_admin{i}', email=f'race{i}@example.com', first_name='a', last_name='b',
                    hashed_password=_PASSWORD_HASH, role='admin', is_active=True) for i in (1, 2)]
    session.add_all(admins)
    session.commit()
    ids = [a.id for a in admins]
    session.close()
    yield ids
    cleanup = SessionLocal()
    cleanup.query(Users).filter(Users.username.like('race\\_admin%')).delete(synchronize_session=False)
    cleanup.commit()
    cleanup.close()


def test_two_admins_cannot_deactivate_each_other_at_the_same_time(two_committed_admins):
    first_id, second_id = two_committed_admins

    # Request 1: admin1 deactivates admin2. Run the guard and the update, but
    # hold the transaction open, exactly as if it were mid-flight.
    outcome = {}

    def request2():
        session = SessionLocal()
        try:
            user_service.deactivate_user(session, first_id, acting_user_id=second_id)
            outcome['result'] = 'deactivated'
        except BadRequestError:
            outcome['result'] = 'refused'
        finally:
            session.close()

    request1 = SessionLocal()
    thread = threading.Thread(target=request2, daemon=True)
    try:
        target = request1.get(Users, second_id)
        user_service._ensure_not_last_active_admin(request1, target)
        target.is_active = False
        target.deactivated_at = datetime.now(timezone.utc)
        request1.flush()

        # Request 2: admin2 deactivates admin1, concurrently.
        thread.start()
        thread.join(timeout=1.5)
        blocked = thread.is_alive()
        request1.commit()
    finally:
        # Always release request 1's locks, even if an assertion above failed,
        # so a failure here can never hang the suite or the fixture cleanup.
        request1.rollback()
        request1.close()
    thread.join(timeout=10)

    assert blocked, 'request 2 should be blocked waiting for request 1 to finish'
    assert not thread.is_alive()
    assert outcome['result'] == 'refused'

    check = SessionLocal()
    still_active = check.query(Users).filter(Users.id.in_(two_committed_admins), Users.is_active.is_(True)).count()
    check.close()
    assert still_active == 1, 'exactly one admin must remain active, never zero'
