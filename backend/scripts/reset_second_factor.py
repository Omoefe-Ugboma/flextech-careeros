"""Remove an administrator's second factor (lost app AND lost recovery
codes). Signs the account out everywhere; audited. Check by another
route that the person asking really is the administrator.

    python -m scripts.reset_second_factor person@example.com \
        --reason "Lost phone, identity checked by call" --operator "Jane Doe"
"""

import sys

from sqlalchemy.orm import Session

from app.models.user import User
from app.services.auth import second_factor
from scripts.platform_admin_provisioning import ProvisioningRefused, _clean, _eligible_user, run


def reset(db: Session, email: str, reason: str, operator: str) -> User:
    reason = _clean(reason, "reason", 10)
    operator = _clean(operator, "operator name", 2)
    user = _eligible_user(db, email)
    if not second_factor.reset_by_operator(db, user, operator, reason):
        raise ProvisioningRefused("This account has no second factor.")
    return user


if __name__ == "__main__":
    sys.exit(run(reset, verb="reset two-step sign-in", done="two-step sign-in removed, and signed out everywhere:"))
