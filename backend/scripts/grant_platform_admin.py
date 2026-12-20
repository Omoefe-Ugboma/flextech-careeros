"""Grant the platform_admin role to an existing, verified account (audited).

    python -m scripts.grant_platform_admin person@example.com \
        --reason "Operations on-call, approved in ticket OPS-123" --operator "Jane Doe"

See scripts/platform_admin_provisioning.py for the rules.
"""

import sys

from scripts.platform_admin_provisioning import grant, run

if __name__ == "__main__":
    sys.exit(run(grant))
