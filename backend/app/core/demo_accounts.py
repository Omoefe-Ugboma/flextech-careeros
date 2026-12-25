"""Who is a demo account, and what one may do.

A demo account is known by its address. Nobody can receive email at
these addresses, so nobody else can verify an account with one. Every
rule below applies on the server, whatever the browser shows:

* it may read, sign out and renew its session, and nothing else
  (api/dependencies/auth.py);
* it may not use AI (services/ai_usage.py, services/processing/recovery.py);
* no email is ever sent to it (services/email.py), and its password
  cannot be reset or its address registered (api/auth.py);
* it is never a platform administrator (api/dependencies/authorization.py);
* its session is short, and shows nothing about other visitors.

Design: docs/demo/demo-access-design.md.
"""

from dataclasses import dataclass
from datetime import timedelta

from app.core.errors import AppError

DOMAIN = "demo.example.com"
# From scripts/seed_demo.py, older than the domain rule. The last one is
# an organisation's address, not an account.
OLDER_ADDRESSES = frozenset(
    {"demo.candidate@example.com", "demo.employer@example.com", "hiring@demo-widgets.example.com"}
)

SESSION_LIFETIME = timedelta(hours=2)
ENTRIES_PER_VISITOR_PER_HOUR = 20
ENTRIES_PER_DAY = 300

READING = frozenset({"GET", "HEAD", "OPTIONS"})


def is_demo_address(email: str | None) -> bool:
    address = (email or "").strip().lower()
    domain = address.rpartition("@")[2]
    return domain == DOMAIN or domain.endswith(f".{DOMAIN}") or address in OLDER_ADDRESSES


class DemoViewOnly(AppError):
    status_code = 403
    code = "demo_view_only"
    message = "This demo account is view-only. Create your own account to try this."


@dataclass(frozen=True)
class Persona:
    """Someone a visitor can explore the demo as."""

    id: str
    email: str
    name: str
    title: str
    description: str


# The only accounts a visitor can open. The rest fill the platform.
PERSONAS = (
    Persona(
        "candidate",
        f"amara.vossbury@{DOMAIN}",
        "Amara Vossbury",
        "Experienced candidate",
        "Job matches, applications in progress and interview preparation.",
    ),
    Persona(
        "new_candidate",
        f"jonah.whitlowe@{DOMAIN}",
        "Jonah Whitlowe",
        "New candidate",
        "First steps: a CV waiting for review and jobs to explore.",
    ),
    Persona(
        "recruiter",
        f"idris.fenmoor@harbourline.{DOMAIN}",
        "Idris Fenmoor",
        "Recruiter",
        "Job adverts, and candidates who agreed to share a profile.",
    ),
    Persona(
        "company_admin",
        f"rosalind.tembrook@meadowgate.{DOMAIN}",
        "Rosalind Tembrook",
        "Company administrator",
        "Organisation profile, team, invitations and hiring overview.",
    ),
)
