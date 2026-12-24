# CV parser memory exhaustion: fix and evidence

Commit `f485da0`, 2026-12-23. **Live in production since 2026-12-23 12:38 UTC (v21).** Rolling back to v20 would bring back `pypdf` 7.0.0 without a memory limit.

## Status

| Issue | Status on `rebuild-v2` | Basis |
|---|---|---|
| [CVE-2026-150312](https://github.com/py-pdf/pypdf/security/advisories/GHSA-vxwm-8m4v-3m2w) | FIXED | Fixed upstream in 7.2.0; 7.4.2 is installed in the release image; crafted files refused; `pip-audit` clean |
| [GHSA-q6rc-4jr6-xr5p](https://github.com/py-pdf/pypdf/security/advisories/GHSA-q6rc-4jr6-xr5p) (no CVE) | FIXED | Fixed upstream in 7.3.1; same evidence |
| [CVE-2026-156183](https://nvd.nist.gov/vuln/detail/CVE-2026-156183) | **MITIGATED, NOT FIXED** | No release contains the fix ([PR 4676](https://github.com/py-pdf/pypdf/pull/4676), merged, unreleased). The memory limit contains the effect |
| Crafted Word file (found here, no advisory) | MITIGATED | 4.8 MB file, inside every archive limit; a slightly larger version used 1.8 GB when parsed without a limit |

A clean `pip-audit` says nothing about CVE-2026-156183: on 2026-12-22 its database did not list `pypdf` 7.4.2 as affected. The upstream advisory linked from the CVE says 7.4.1 is fixed; measurement agrees with the CVE record that 7.4.2 is not.

**To close CVE-2026-156183:** adopt the first official release that contains PR 4676, run `tests/test_cv_parse_memory.py`, and repeat the measurement without the limit. Keep the limit afterwards.

## Controls

All in `backend/app/services/cv/text_extractor.py`, for PDF and Word files alike:

- 128 MB of address space per parser (`RLIMIT_AS`), a hard limit fixed in code, not a setting.
- No new processes or threads (`RLIMIT_NPROC` 0), because each process would get its own allowance.
- At most two parsers in v21, one from v1.0; `CV_PARSE_MAX_PROCESSES` above 2 is refused at start-up. The app runs as one process, so this covers the machine.
- If the limits cannot be set, the document is refused, not parsed.
- A parser that runs over 20 seconds is killed (`SIGKILL`, which cannot be ignored).

They rely on Linux and on the app running as an ordinary user (`careeros`, no capabilities), as the image does. They do not apply when the backend runs directly on Windows or macOS.

## Without a limit

Peak memory of one parser, 2026-12-22. The live machine has 472 MB, about 294 MB of it free, and no swap.

| Version | CVE-2026-150312 files | GHSA-q6rc files | CVE-2026-156183 files |
|---|---|---|---|
| `pypdf` 7.2.0 | 322 MB | 2,182 MB | 2,864 MB |
| `pypdf` 7.4.2 | 322 MB | 146 MB | 2,672 MB |
| PR 4676 (unreleased) | 269 MB | 152 MB | 307 MB |
| PDFium 5.16.0 | 136 MB | 139 MB | 2,648 MB |

Files that ran past 60 seconds have no figure. Changing the library alone does not solve the problem.

## The release image under attack

Image `careeros-rel:f485da0` with the settings in `fly.toml`, its normal start-up and user, 472 MB, no swap, one CPU, real uploads over HTTP. The daily AI limit was raised for the test only. Memory is the whole container, without reclaimable file cache.

| Phase | Peak | Parsers |
|---|---|---|
| Idle, after the smoke check | 179 MB | 0 |
| Crafted files one at a time | 216 MB | 1 |
| Realistic CVs one at a time | 168 MB | 1 |
| Two CVs near 5 MB at once | 210 MB | 2 |
| 6 attacks at once | 283 MB | 2 |
| **16 attacks at once** | **314 MB** | 2 |
| Idle afterwards | 149 MB | 0 |

- All crafted files were refused. No out-of-memory kill, no restart, no traceback, no claim left behind. 397 of 397 health checks answered, the slowest in 0.23 s.
- All seven realistic CVs were read before and after the attacks: 20 pages, 600 paragraphs, and photo CVs just under 5 MB in both formats.
- **Safety margin:** 158 MB in the container (472 less 314). On the live machine, which also holds the operating system, v21 settles at **264 MB** available when idle (measured for 26 minutes; an earlier estimate used 294 MB, measured on v20). The same increase of 165 MB would leave about **99 MB**. If both parsers reached their full 128 MB, about 8 MB would remain, before any upload buffers: that case is tight and has not been observed.
- Sampling was several times a second, so a shorter peak could be missed; the last figure is the bound that does not depend on sampling.

Fly's kernel (6.12.122-fly) was checked on the live machine with a short process that limited only itself: 256 MB refused, limits could not be raised, fork refused.

## On the live machine (v21, 2026-12-23)

Files uploaded one at a time through the API with the synthetic demo account; the test uploads were then deleted.

- Refused as unreadable, each in under a second: four crafted PDFs covering all three groups, the crafted Word file and a malformed PDF.
- Read and processed: one normal PDF and one normal Word CV.
- Available memory was 222 MB with the test program running and never below 166 MB. No out-of-memory kill, no restart, 57 of 57 health checks answered.

## What remains

- During an attack, other people's uploads can wait up to 20 seconds and then fail as "busy". They can retry. In the test, 6 of 16 simultaneous uploads ended this way.
- A genuine CV that needs more than 128 MB is refused as unreadable. None of the realistic files came close: they also passed at 96 MB.
- Two crafted files at once were tested only on the release image, not on the live machine.

## Tests

`backend/tests/test_cv_parse_memory.py` (34 tests; 14 need Linux and run in CI), with the files built by `hostile_documents.py`. With only the limit removed, on the same image, eight of them failed, and two parsers together reached 3,019 MB. Most crafted files still end as "refused" then, by running out of time, so the memory tests are the ones that protect the limit.
