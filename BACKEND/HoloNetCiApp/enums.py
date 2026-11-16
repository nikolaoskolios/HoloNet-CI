from enum import Enum


class Role(str, Enum):
    ADMIN = 'admin'
    TESTER = 'tester'
    VIEWER = 'viewer'


# Roles allowed to submit test results (via login or API key).
SUBMITTER_ROLES = (Role.TESTER, Role.ADMIN)
