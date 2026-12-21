
import "./JobMatchResults.css";
import type {
  CandidateJobMatchResponse,
  MatchCriterionName,
  MatchCriterionScore,
  MatchCriterionStatus,
  MatchFit,
  MatchGap,
  MatchOutcome,
  MatchScoring,
} from "../../types/job";

type Data = Record<string, unknown>;

const CRITERIA: { name: MatchCriterionName; label: string }[] = [
  { name: "skills", label: "Required skills" },
  { name: "qualifications", label: "Qualifications" },
  { name: "experience", label: "Professional experience" },
];

const CRITERION_STATUS_LABELS: Record<MatchCriterionStatus, string> = {
  assessed: "Assessed",
  met: "Met",
  not_met: "Not met",
  unknown: "Unknown",
  not_required: "Not required",
};

const OUTCOME_LABELS: Record<MatchOutcome, string> = {
  verified_match: "Verified match",
  partial_match: "Partial match",
  missing_evidence: "Missing evidence",
  unmet_mandatory: "Mandatory requirement not met",
  not_assessable: "Not assessable",
  not_required: "Not required",
};

const FIT_LABELS: Record<MatchFit, string> = {
  strong: "Strong fit",
  partial: "Partial fit",
  weak: "Weak fit",
  unassessed: "Not assessed",
};

function readOutcome(value: unknown): MatchOutcome | undefined {
  return typeof value === "string" && Object.hasOwn(OUTCOME_LABELS, value)
    ? (value as MatchOutcome)
    : undefined;
}

// Statuses that contribute to the overall score.
const COUNTED_STATUSES = new Set<MatchCriterionStatus>([
  "assessed",
  "met",
  "not_met",
]);

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

// Scores, completeness, weights and coverage are all percentages.
function isPercentage(value: unknown): value is number {
  return isFiniteNumber(value) && value >= 0 && value <= 100;
}

function readCriterion(value: unknown): MatchCriterionScore | null {
  const criterion = asObject(value);
  const status = criterion.status;
  const weight = criterion.weight;

  // Object.hasOwn rejects inherited names such as "constructor".
  if (
    !isPercentage(weight) ||
    typeof status !== "string" ||
    !Object.hasOwn(CRITERION_STATUS_LABELS, status)
  ) {
    return null;
  }

  const weightedScore = criterion.weighted_score;

  return {
    weight,
    assessment: isPercentage(criterion.assessment)
      ? criterion.assessment
      : null,
    // Points counted can never exceed the criterion's weight.
    weighted_score:
      isFiniteNumber(weightedScore) &&
      weightedScore >= 0 &&
      weightedScore <= weight
        ? weightedScore
        : null,
    status: status as MatchCriterionStatus,
    outcome: readOutcome(criterion.outcome),
    reason: typeof criterion.reason === "string" ? criterion.reason : undefined,
  };
}

function readGaps(value: unknown): MatchGap[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.flatMap((item) => {
    const gap = asObject(item);
    const outcome = readOutcome(gap.outcome);
    const criterion = CRITERIA.find(({ name }) => name === gap.criterion);
    return outcome && criterion && typeof gap.reason === "string"
      ? [{ criterion: criterion.name, outcome, reason: gap.reason }]
      : [];
  });
}

// The scoring breakdown is read defensively: a saved record that lacks
// it, or has an unexpected shape, is shown as "unavailable" rather than
// with invented numbers.
function readScoring(value: unknown): MatchScoring | null {
  const scoring = asObject(value);
  const status = scoring.status;

  if (
    !isPercentage(scoring.assessment_completeness) ||
    !(status === "complete" || status === "incomplete" || status === "unassessed")
  ) {
    return null;
  }

  const criteria: MatchScoring["criteria"] = {};
  const rawCriteria = asObject(scoring.criteria);

  for (const { name } of CRITERIA) {
    const criterion = readCriterion(rawCriteria[name]);

    if (criterion) {
      criteria[name] = criterion;
    }
  }

  return {
    overall_score: isPercentage(scoring.overall_score)
      ? scoring.overall_score
      : null,
    assessment_completeness: scoring.assessment_completeness,
    status,
    criteria,
    model_version:
      typeof scoring.model_version === "string"
        ? scoring.model_version
        : undefined,
    fit:
      typeof scoring.fit === "string" && Object.hasOwn(FIT_LABELS, scoring.fit)
        ? (scoring.fit as MatchFit)
        : undefined,
    requires_review: scoring.requires_review === true,
    mandatory_gaps: readGaps(scoring.mandatory_gaps),
    explanations: asStringArray(scoring.explanations),
  };
}

function formatPercent(value: number): string {
  return `${value.toFixed(1)}%`;
}

function formatPoints(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function formatAssessmentDate(value: string): string | null {
  const date = new Date(value);

  return Number.isNaN(date.getTime())
    ? null
    : date.toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      });
}

function asObject(value: unknown): Data {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Data)
    : {};
}

function asStringArray(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string")
    : [];
}

// Sentence case ("not_required" -> "Not required"), matching the
// criterion labels in the score breakdown.
function formatStatus(value: unknown): string {
  if (typeof value !== "string" || value === "") return "Not available";
  const words = value.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function Status({ value }: { value: unknown }) {
  const status = typeof value === "string" ? value : "unknown";

  return (
    <span className={`match-status match-status-${status}`}>
      {formatStatus(status)}
    </span>
  );
}

interface Props {
  match: CandidateJobMatchResponse;
  // False when the assessment was made with a CV that is no longer the
  // candidate's active, approved CV.
  usesActiveCV: boolean;
}

function EducationEvidence({
  items,
  title,
  variant,
}: {
  items: unknown;
  title: string;
  variant: "matched" | "related";
}) {
  if (!Array.isArray(items) || items.length === 0) {
    return null;
  }

  return (
    <div className={`qualification-evidence qualification-evidence-${variant}`}>
      <h5>{title}</h5>

      {variant === "related" && (
        <p className="qualification-evidence-note">
          These records are in a related field. They have not been confirmed
          as meeting the requirement and need human review.
        </p>
      )}

      <ul>
        {items.map((item, index) => {
          const evidence = asObject(item);

          return (
            <li key={index}>
              <strong>
                {String(evidence.qualification ?? "Qualification")}
              </strong>

              {typeof evidence.field_of_study === "string" &&
                ` in ${evidence.field_of_study}`}

              {typeof evidence.institution === "string" &&
                ` — ${evidence.institution}`}

              {typeof evidence.graduation_year === "string" &&
                ` (${evidence.graduation_year})`}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ScoreBreakdown({ scoring }: { scoring: MatchScoring | null }) {
  if (!scoring) {
    return (
      <section className="match-result-section match-score-breakdown">
        <h3>How this score was calculated</h3>
        <p>
          The score breakdown is not available for this assessment. Run the
          match again to see how each criterion was assessed.
        </p>
      </section>
    );
  }

  return (
    <section className="match-result-section match-score-breakdown">
      <h3>How this score was calculated</h3>

      <table className="match-criteria-table">
        <thead>
          <tr>
            <th scope="col">Criterion</th>
            <th scope="col">Weight</th>
            <th scope="col">Status</th>
            <th scope="col">Points counted</th>
          </tr>
        </thead>
        <tbody>
          {CRITERIA.map(({ name, label }) => {
            const criterion = scoring.criteria[name];

            if (!criterion) {
              return (
                <tr key={name}>
                  <th scope="row">{label}</th>
                  <td>Not available</td>
                  <td>Not available</td>
                  <td>Not available</td>
                </tr>
              );
            }

            // A counted criterion whose points are missing or invalid is
            // reported as unavailable, not as "Not counted".
            const counted = COUNTED_STATUSES.has(criterion.status);

            return (
              <tr key={name}>
                <th scope="row">{label}</th>
                <td>{formatPoints(criterion.weight)}%</td>
                <td>
                  {criterion.outcome ? (
                    <>
                      <span
                        className={`match-status match-outcome-${criterion.outcome}`}
                      >
                        {OUTCOME_LABELS[criterion.outcome]}
                      </span>
                      {criterion.reason && (
                        <span className="match-reason">{criterion.reason}</span>
                      )}
                    </>
                  ) : (
                    <>
                      <span
                        className={`match-status match-status-${criterion.status}`}
                      >
                        {CRITERION_STATUS_LABELS[criterion.status]}
                      </span>
                      {criterion.status === "assessed" &&
                        (criterion.assessment !== null
                          ? ` (${formatPercent(criterion.assessment)} coverage)`
                          : " (coverage not available)")}
                    </>
                  )}
                </td>
                <td>
                  {!counted
                    ? "Not counted"
                    : criterion.weighted_score !== null
                      ? `${formatPoints(criterion.weighted_score)} of ${formatPoints(criterion.weight)}`
                      : "Not available"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {scoring.model_version === "v2" ? (
        <p className="match-score-explanation">
          <strong>Missing evidence</strong> means the CV does not show the
          requirement; it counts as zero, never as a match.{" "}
          <strong>Not assessable</strong> means the requirement itself could
          not be measured; it is left out and a person should review it.
          Experience counts only roles relevant to the requirement. Preferred
          skills can add a small bonus but are never required.
        </p>
      ) : (
        <p className="match-score-explanation">
          The overall match is calculated only from the criteria that could be
          assessed. <strong>Unknown</strong> means there was not enough
          information to decide; <strong>Not required</strong> means the job
          does not ask for it. Both are left out of the score, so they neither
          raise nor lower it. Assessment completeness shows how much of the
          total weighting was assessed.
        </p>
      )}
    </section>
  );
}

export default function JobMatchResults({ match, usesActiveCV }: Props) {
  const results = asObject(match.match_results);
  const scoring = readScoring(results.scoring);

  const overallScore = isPercentage(match.match_score)
    ? match.match_score
    : null;

  const assessedOn = formatAssessmentDate(match.created_at);
  const skills = asObject(results.skills);
  const required = asObject(skills.required_skills);
  const preferred = asObject(skills.preferred_skills);
  const qualifications = asObject(results.qualifications);
  const experience = asObject(results.experience);

  const matchedSkills = asStringArray(required.matched_skills);
  const missingSkills = asStringArray(required.missing_skills);

  const matchedPreferred = asStringArray(
    preferred.matched_preferred_skills,
  );

  const missingPreferred = asStringArray(
    preferred.missing_preferred_skills,
  );

  const requiredCoverage =
    typeof required.required_skill_coverage === "number"
      ? required.required_skill_coverage
      : null;

  const preferredCoverage =
    typeof preferred.preferred_skill_coverage === "number"
      ? preferred.preferred_skill_coverage
      : null;

  const requirements = Array.isArray(qualifications.requirements)
    ? qualifications.requirements.map(asObject)
    : [];

  const requiredYears =
    typeof experience.required_years === "number"
      ? experience.required_years
      : null;

  const experienceDays =
    typeof experience.candidate_experience_days === "number"
      ? experience.candidate_experience_days
      : null;

  return (
    <section className="job-match-results" aria-live="polite">
      <header className="match-results-heading">
        <div>
          <h2>Job match results</h2>

          {usesActiveCV ? (
            <p>Assessment based on your active, approved CV.</p>
          ) : (
            <p className="match-earlier-cv" role="note">
              <strong>Based on an earlier CV.</strong> This assessment was made
              with a CV that is no longer your active, approved CV. Run the
              match again to assess your current CV.
            </p>
          )}

          <p className="match-assessed-on">
            Assessed{" "}
            {assessedOn ? (
              <time dateTime={match.created_at}>{assessedOn}</time>
            ) : (
              "on an unknown date"
            )}
          </p>
        </div>

        <div className="match-score">
          <strong>
            {overallScore === null ? "N/A" : formatPercent(overallScore)}
          </strong>
          <span>Overall match</span>
          {scoring?.fit && (
            <span className={`match-fit match-fit-${scoring.fit}`}>
              {FIT_LABELS[scoring.fit]}
            </span>
          )}

          <span className="match-completeness">
            {scoring
              ? `${formatPercent(scoring.assessment_completeness)} of criteria assessed`
              : "Completeness unavailable"}
          </span>
        </div>
      </header>

      {overallScore === null && (
        <p className="match-score-unavailable">
          {scoring?.status === "unassessed"
            ? "No overall score is shown because none of the scoring criteria could be assessed."
            : "The overall score is not available for this assessment."}
        </p>
      )}

      {overallScore !== null &&
        scoring !== null &&
        scoring.status === "incomplete" && (
          <p className="match-score-partial">
            This score is based on only{" "}
            {formatPercent(scoring.assessment_completeness)} of the assessment
            criteria. Criteria that could not be assessed are not included.
          </p>
        )}

      {scoring?.requires_review && (
        <p className="match-review" role="note">
          Part of this assessment needs a person&apos;s judgement (for example
          a related degree or &quot;equivalent experience&quot;). Treat the
          score as a guide, not a decision.
        </p>
      )}

      {scoring && (scoring.mandatory_gaps?.length ?? 0) > 0 && (
        <section className="match-result-section match-gaps">
          <h3>Gaps in mandatory requirements</h3>
          <ul>
            {scoring.mandatory_gaps?.map((gap) => (
              <li key={gap.criterion}>
                <strong>
                  {CRITERIA.find(({ name }) => name === gap.criterion)?.label}
                  :
                </strong>{" "}
                {OUTCOME_LABELS[gap.outcome]}. {gap.reason}
              </li>
            ))}
          </ul>
        </section>
      )}

      <ScoreBreakdown scoring={scoring} />

      <section className="match-result-section">
        <h3>Required skills</h3>

        {requiredCoverage !== null && (
          <p className="match-coverage">
            Skill coverage: <strong>{requiredCoverage.toFixed(1)}%</strong>
          </p>
        )}

        <div className="match-skill-columns">
          <div>
            <h4>Matched skills ({matchedSkills.length})</h4>

            {matchedSkills.length ? (
              <ul className="match-skill-list">
                {matchedSkills.map((skill) => (
                  <li className="skill-matched" key={skill}>
                    {skill}
                  </li>
                ))}
              </ul>
            ) : (
              <p>No matched required skills found.</p>
            )}
          </div>

          <div>
            <h4>Missing skills ({missingSkills.length})</h4>

            {missingSkills.length ? (
              <ul className="match-skill-list">
                {missingSkills.map((skill) => (
                  <li className="skill-missing" key={skill}>
                    {skill}
                  </li>
                ))}
              </ul>
            ) : (
              <p>No missing required skills.</p>
            )}
          </div>
        </div>
      </section>

      <section className="match-result-section">
        <h3>Preferred skills</h3>

        {preferredCoverage !== null && (
          <p className="match-coverage">
            Preferred skill coverage:{" "}
            <strong>{preferredCoverage.toFixed(1)}%</strong>
          </p>
        )}

        <div className="match-skill-columns">
          <div>
            <h4>Matched preferred skills</h4>

            {matchedPreferred.length ? (
              <ul className="match-skill-list">
                {matchedPreferred.map((skill) => (
                  <li className="skill-matched" key={skill}>
                    {skill}
                  </li>
                ))}
              </ul>
            ) : (
              <p>No matched preferred skills.</p>
            )}
          </div>

          <div>
            <h4>Missing preferred skills</h4>

            {missingPreferred.length ? (
              <ul className="match-skill-list">
                {missingPreferred.map((skill) => (
                  <li className="skill-missing" key={skill}>
                    {skill}
                  </li>
                ))}
              </ul>
            ) : (
              <p>No missing preferred skills.</p>
            )}
          </div>
        </div>
      </section>

      <section className="match-result-section">
        <h3>Qualifications</h3>

        <Status value={qualifications.status} />

        {requirements.length > 0 && (
          <ul className="match-requirements">
            {requirements.map((requirement, index) => {
              const academic = asObject(
                requirement.academic_requirement,
              );

              const equivalentExperience = asObject(
                requirement.equivalent_experience,
              );

              const hasSeparateRoutes =
                requirement.academic_requirement !== undefined;

              // Confirmed matches and related-field records are kept apart:
              // related records are never shown as matching evidence.
              const source = hasSeparateRoutes ? academic : requirement;
              const matchedEvidence = source.evidence;
              const relatedEvidence = source.related_evidence;

              return (
                <li
                  key={`${String(
                    requirement.requirement ?? "requirement",
                  )}-${index}`}
                >
                  <strong>
                    {String(
                      requirement.requirement ??
                        "Qualification requirement",
                    )}
                  </strong>

                  {!hasSeparateRoutes && (
                    <>
                      <Status value={requirement.status} />

                      {typeof requirement.reason === "string" && (
                        <p>{requirement.reason}</p>
                      )}

                      <EducationEvidence
                        items={matchedEvidence}
                        title="Matched by"
                        variant="matched"
                      />

                      <EducationEvidence
                        items={relatedEvidence}
                        title="Related, needs review"
                        variant="related"
                      />
                    </>
                  )}

                  {hasSeparateRoutes && (
                    <div className="qualification-route">
                      <h4>Academic qualification</h4>

                      <Status value={academic.status} />

                      {typeof academic.reason === "string" && (
                        <p>{academic.reason}</p>
                      )}

                      <EducationEvidence
                        items={matchedEvidence}
                        title="Matched by"
                        variant="matched"
                      />

                      <EducationEvidence
                        items={relatedEvidence}
                        title="Related, needs review"
                        variant="related"
                      />

                      <h4>Equivalent practical experience</h4>

                      <Status value={equivalentExperience.status} />

                      {typeof equivalentExperience.reason === "string" && (
                        <p>{equivalentExperience.reason}</p>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {typeof qualifications.reason === "string" && (
          <p>{qualifications.reason}</p>
        )}
      </section>

      <section className="match-result-section">
        <h3>Professional experience</h3>

        <Status value={experience.status} />

        <p>
          Required experience:{" "}
          <strong>
            {requiredYears === null
              ? "Not specified"
              : `${requiredYears} years`}
          </strong>
        </p>

        <p>
          Assessed candidate experience:{" "}
          <strong>
            {experienceDays === null
              ? "Not available"
              : `${(experienceDays / 365.25).toFixed(1)} years`}
          </strong>
        </p>

        {typeof experience.reason === "string" && (
          <p>{experience.reason}</p>
        )}
      </section>

      <p className="match-disclaimer">
        This assessment supports your job search. Review the job requirements
        and your CV before deciding whether to apply.
      </p>
    </section>
  );
}
