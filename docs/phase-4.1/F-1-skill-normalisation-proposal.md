# F-1 proposal: skill normalisation for matching

- **Status:** proposal only, 2026-12-16. Not implemented.
- **F-1 is an open, tracked issue.**
- **The approved Phase 4.1 implementation is unchanged.**

## Problem

Live run L-3 showed that job skills are extracted verbatim, qualifiers and punctuation included. For example:
- "Strong SQL."
- "Power BI or a similar BI tool."

CV skills are usually bare ("SQL"). So "SQL" on a CV and "Strong SQL." in a job do not match exactly, even though they mean the same skill. The extraction itself is correct: it is faithful to the source. The gap is in matching.

## Principle

**Keep the original extracted text exactly as it is; add a canonical form beside it, used only for matching.**
- The candidate and employer always see the original wording.
- Evidence quotes and fit points keep using the original wording.
- Normalisation is **deterministic code**, not another AI call: no cost, no new data sent, and testable.

## Proposed design

1. **A pure function** `normalise_skill(raw) -> NormalisedSkill` returns:
   - `raw`: the unchanged input;
   - `canonical`: the matching key, for example `sql`;
   - `qualifier`: an optional level word, for example `strong` or `advanced`;
   - `years`: an optional number, for example `5`;
   - `alternatives`: other canonical skills named as acceptable alternatives;
   - `normaliser_version`: so results can be recomputed if the rules change.
2. **Steps, in order:**
   1. Trim, collapse whitespace, and remove trailing punctuation.
   2. Lower-case for comparison only.
   3. Lift out the experience pattern ("5+ years of …" → `years=5`) and the proficiency qualifiers (strong, advanced, solid, good, excellent, expert, proficient in, working knowledge of, experience with, familiarity with).
   4. Split stated alternatives on "or", "/" and brackets, for example "Power BI or a similar BI tool".
   5. Map aliases through a small reviewed dictionary, for example postgres → postgresql, js → javascript, ms excel → excel, k8s → kubernetes.
   6. **No guessing:** an unknown term keeps its cleaned text as its canonical key. Nothing is invented or broadened, so "SQL" never becomes "databases".
3. **Applied to both sides:** CV skills and job skills, at matching time. Canonical values can be computed on read; they need not be stored, which avoids a migration. If stored later, they would sit beside the original fields with the normaliser version.
4. **Matching** compares canonical keys. A job skill is met if its canonical key, or any of its alternatives, is in the CV's canonical set. Qualifiers and years are shown as context only, never used to reject a candidate automatically.

## Examples

| Original text (kept as is) | Canonical | Qualifier | Years | Alternatives |
|---|---|---|---|---|
| SQL | `sql` | — | — | — |
| Strong SQL. | `sql` | strong | — | — |
| Advanced SQL | `sql` | advanced | — | — |
| 5+ years of SQL | `sql` | — | 5 | — |
| SQL (PostgreSQL or MySQL) | `sql` | — | — | `postgresql`, `mysql` |
| Postgres | `postgresql` | — | — | — |
| Power BI or a similar BI tool. | `power bi` | — | — | any BI tool (stated, not expanded) |
| Excellent communication skills | `communication` | excellent | — | — |
| Kdb+ (unknown to the dictionary) | `kdb+` | — | — | — |

## Testing (when implemented)

- A table-driven unit test for every example above, plus edge cases:
  - empty input;
  - punctuation only;
  - Unicode;
  - very long input;
  - several qualifiers;
  - "or" inside a product name.
- A property test that `raw` is always returned unchanged.
- Matching tests: CV "SQL" meets job "Strong SQL." and "Advanced SQL"; CV "Python" does not meet job "SQL".
- No change to extraction prompts, stored extracted data, evidence checks or generation.

## Scope and cost

- **Size:** small: one new module, its tests, and one call site in matching.
- **Cost:** no new AI calls and no new personal data sent.
- **Risk:** the alias dictionary needs review, so it starts small and grows on evidence.
- **Scheduling:** needs its own plan and approval in a later phase.
