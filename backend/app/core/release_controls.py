"""Demonstration mode and the real-candidate-data release controls (Phase 3).

CareerOS runs in one of two data modes, chosen by the BACKEND setting
``DATA_MODE``; a frontend build flag can never enable real data.

* ``demo`` (the default, and the only mode allowed today): every page
  shows the synthetic-data banner, and each CV upload must carry the
  acknowledgement ``synthetic_data``. The API refuses an upload without
  it, so the rule holds for direct API calls too.
* ``live``: the banner is replaced by the owner's privacy notice, and
  each CV upload must carry ``privacy_notice:<version>`` for the CURRENT
  notice version. Settings refuse ``live`` outside ``APP_ENV=test``
  unless ``REAL_DATA_RELEASE_APPROVED`` below is True, and refuse it
  anywhere without ``PRIVACY_NOTICE_URL`` and ``PRIVACY_NOTICE_VERSION``.

Switching a deployment to real data therefore needs BOTH a reviewed code
change (setting ``REAL_DATA_RELEASE_APPROVED = True``, after the owner's
written approval that every condition in ``RELEASE_CONDITIONS`` is met)
AND a configuration change. Demonstrations can always go back to
``DATA_MODE=demo`` without a code change.

The conditions restate findings and decisions already recorded in
``docs/quality/ENTERPRISE_READINESS_PHASE2.md`` and the operations
checklist. They are not legal advice and add no legal requirement.
"""

from __future__ import annotations

# Set to True only in a reviewed commit that cites the owner's written
# approval. Never change this to make a test pass: tests use APP_ENV=test.
REAL_DATA_RELEASE_APPROVED = False

# Set to True only in a reviewed commit that cites the owner's written
# approval of docs/privacy/retention-and-deletion-policy.md. Until then
# ACCOUNT_PURGE_ENABLED is refused outside APP_ENV=test (condition G-1).
RETENTION_POLICY_APPROVED = False

DEMO = "demo"
LIVE = "live"
SYNTHETIC_ACKNOWLEDGEMENT = "synthetic_data"

# (id, condition, where it is tracked)
RELEASE_CONDITIONS: tuple[tuple[str, str, str], ...] = (
    ("S-1", "Restricted database roles deployed in production and verified", "docs/deployment-database-roles.md"),
    ("S-2", "Trusted client IP header configured and verified on Fly", "docs/deployment/enterprise-operations-checklist.md"),
    ("G-1", "Retention and deletion policy approved; purge enabled by a reviewed change", "docs/privacy/retention-and-deletion-policy.md"),
    ("G-2", "Legal-hold procedure agreed", "operations checklist, decision 8"),
    ("N-1", "Privacy notice and data-processing wording approved by the owner (and legal, as they decide)", "PRIVACY_NOTICE_URL / PRIVACY_NOTICE_VERSION"),
    ("AI-4", "Live AI extraction evaluation run and accepted", "backend/evals/README.md"),
    ("P-2", "Alerting on readiness and error rate in place", "docs/deployment/release-runbook.md"),
    ("P-5", "Restore drill done and backup window recorded", "docs/deployment/release-runbook.md"),
)  # fmt: skip


def live_mode_problem(
    *, data_mode: str, app_env: str, notice_url: str | None, notice_version: str | None
) -> str | None:
    """Why this configuration may not run, or None. Used by Settings."""
    if data_mode == DEMO:
        return None
    if data_mode != LIVE:
        return "DATA_MODE must be 'demo' or 'live'."
    if app_env != "test" and not REAL_DATA_RELEASE_APPROVED:
        return (
            "DATA_MODE=live is refused: real candidate data has not been approved for release "
            "(app/core/release_controls.py, REAL_DATA_RELEASE_APPROVED)."
        )
    if not notice_url or not notice_version:
        return "DATA_MODE=live requires PRIVACY_NOTICE_URL and PRIVACY_NOTICE_VERSION."
    if not notice_url.startswith("https://") and app_env != "test":
        return "PRIVACY_NOTICE_URL must be an https:// address."
    return None


def live_safeguard_problem(*, data_mode: str, app_env: str, second_factor: bool, purge: bool) -> str | None:
    """Protections real candidate data may not run without."""
    if data_mode != LIVE or app_env == "test":
        return None
    if not second_factor:
        return "DATA_MODE=live requires ADMIN_SECOND_FACTOR_REQUIRED=true."
    if not purge:
        return "DATA_MODE=live requires ACCOUNT_PURGE_ENABLED=true."
    return None


def required_acknowledgement(data_mode: str, notice_version: str | None) -> str:
    """The exact value a CV upload must carry in this mode."""
    if data_mode == LIVE:
        return f"privacy_notice:{notice_version}"
    return SYNTHETIC_ACKNOWLEDGEMENT
