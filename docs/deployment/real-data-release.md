# Demonstration mode and the real-data release

**Status: demonstration mode only.** Real candidate data is not approved. Nothing in Phase 3 changes production.

## How the mode is controlled

| Layer | Demonstration (`DATA_MODE=demo`, the default) | Approved production (`DATA_MODE=live`) |
|---|---|---|
| Backend setting | Always allowed | Refused outside `APP_ENV=test` unless `REAL_DATA_RELEASE_APPROVED = True` in `backend/app/core/release_controls.py` (a reviewed code change). Always needs `PRIVACY_NOTICE_URL` (https) and `PRIVACY_NOTICE_VERSION` |
| Banner | "Demo: synthetic data only…" on every page | The owner's privacy notice is linked instead |
| CV upload (UI) | Checkbox: "I confirm this CV contains synthetic test data only…" | Checkbox: "I have read the privacy notice (version N)…", linking the owner's notice |
| CV upload (API) | Refused (422) unless `data_acknowledgement=synthetic_data`. Checked before the file is stored | Refused unless `data_acknowledgement=privacy_notice:<current version>`. A new notice version invalidates older acknowledgements |
| Evidence | Each accepted upload writes the audit event `cv.upload_acknowledged` with the mode and the acknowledgement |
| Frontend build flag | `VITE_DEMO_MODE=true` can only **add** the banner; the frontend never enables real data | |

The frontend reads the mode from `GET /api/v1/config` (public). While that is loading, or if it fails, the banner is shown and uploads are paused.

Future demonstrations: set `DATA_MODE=demo` (or leave it unset). No code change is needed.

## Release conditions

`RELEASE_CONDITIONS` in `release_controls.py` lists them. Each is tracked where shown and must be signed off by the product owner before the code-level approval is set.

| Id | Condition | Tracked in |
|---|---|---|
| S-1 | Restricted database roles deployed in production and verified | `docs/deployment-database-roles.md` |
| S-2 | Trusted client IP header configured and verified on Fly | operations checklist |
| G-1 | Retention and deletion policy approved; purge enabled by a reviewed change | `docs/privacy/retention-and-deletion-policy.md` |
| G-2 | Legal-hold procedure agreed | operations checklist, decision 8 |
| N-1 | Privacy notice and data-processing wording approved by the owner (and legal, as they decide) | `PRIVACY_NOTICE_URL`, `PRIVACY_NOTICE_VERSION` |
| AI-4 | Live AI extraction evaluation run and accepted | `backend/evals/README.md` |
| P-2 | Alerting on readiness and error rate in place | `release-runbook.md` |
| P-5 | Restore drill done and backup window recorded | `release-runbook.md` |

The list restates findings already in the readiness assessment. It is not legal advice and adds no legal requirement; the owner and their advisers decide what the notice says and whether anything else is needed.

## Switching to live (later, after approval)

1. The owner confirms in writing that every condition above is met.
2. A reviewed commit sets `REAL_DATA_RELEASE_APPROVED = True` and cites that approval.
3. The operator sets `DATA_MODE=live`, `PRIVACY_NOTICE_URL` and `PRIVACY_NOTICE_VERSION` on the deployment, and rebuilds the frontend with `VITE_DEMO_MODE=false` (otherwise the banner stays, by design).
4. Smoke check: `GET /api/v1/config` reports `live`; the banner is gone; an upload without the acknowledgement is refused.

Rolling back to a demonstration is step 3 in reverse: `DATA_MODE=demo`.

## Tests

- Backend `tests/test_release_controls.py`: settings refusals, the public configuration in both modes, and the upload gate through direct API calls in both modes, with the audit evidence.
- Frontend `src/__tests__/DataMode.test.tsx`: banner in demo, live, failure and build-flag cases; the upload acknowledgement in both modes and when the configuration is unavailable.
- Browser `e2e/cv-retry.spec.ts`: the confirmation is part of a real upload.
