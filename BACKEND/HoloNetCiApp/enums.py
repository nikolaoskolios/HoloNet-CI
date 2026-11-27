from enum import Enum


class Role(str, Enum):
    ADMIN = 'admin'
    TESTER = 'tester'
    VIEWER = 'viewer'


class UserStatus(str, Enum):
    """Derived from is_active + deactivated_at, never stored."""
    PENDING = 'pending'          # self-registered, awaiting admin approval
    ACTIVE = 'active'
    DEACTIVATED = 'deactivated'  # access removed by an admin; reversible


# Roles allowed to submit test results (via login or API key).
SUBMITTER_ROLES = (Role.TESTER, Role.ADMIN)
