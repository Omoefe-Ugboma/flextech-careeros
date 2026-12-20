"""Remove the platform_admin role from an account (audited). Refused for
the last remaining platform administrator.

    python -m scripts.revoke_platform_admin person@example.com \
        --reason "Left the operations team" --operator "Jane Doe"
"""

import sys

from scripts.platform_admin_provisioning import revoke, run

if __name__ == "__main__":
    sys.exit(run(revoke))
