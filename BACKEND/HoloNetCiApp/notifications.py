"""Builds and schedules the app's emails. Services never send mail themselves."""
from typing import Iterable

from fastapi import BackgroundTasks

from .email_utils import send_email
from .models import Users


def notify_admins_of_signup(background_tasks: BackgroundTasks, admins: Iterable[Users], new_user: Users) -> None:
    for admin in admins:
        background_tasks.add_task(
            send_email, admin.email, 'HoloNet-CI: new account awaiting approval',
            f'{new_user.first_name} {new_user.last_name} ({new_user.username}, {new_user.email}) '
            f'registered as {new_user.role} and is waiting for approval.')


def notify_user_approved(background_tasks: BackgroundTasks, user: Users) -> None:
    background_tasks.add_task(
        send_email, user.email, 'HoloNet-CI: your account has been approved',
        f'Hi {user.first_name}, your account ({user.username}) has been '
        f'validated by an administrator. You can now log in.')
