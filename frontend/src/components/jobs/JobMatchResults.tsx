
import "./JobMatchResults.css";
import type { CandidateJobMatchResponse } from "../../types/job";

type Data = Record<string, unknown>;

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

function formatStatus(value: unknown): string {
  if (typeof value !== "string") return "Not available";
  return value.replaceAll("_", " ");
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
}

function EducationEvidence({
  items,
  title,
}: {
  items: unknown;
  title: string;
}) {
  if (!Array.isArray(items) || items.length === 0) {
    return null;
  }

  return (
    <div className="qualification-evidence">
      <h5>{title}</h5>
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

export default function JobMatchResults({ match }: Props) {
  const results = asObject(match.match_results);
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
          <p>Assessment based on your active, approved CV.</p>
        </div>

        <div className="match-score">
          <strong>
            {match.match_score === null
              ? "N/A"
              : `${match.match_score.toFixed(1)}%`}
          </strong>
          <span>Overall match</span>
        </div>
      </header>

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

              const academicEvidence =
                academic.evidence ??
                academic.related_evidence ??
                requirement.related_evidence;

              const relatedEvidence =
                academic.related_evidence ??
                requirement.related_evidence;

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
                        items={academicEvidence}
                        title="Education records"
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
                        items={academicEvidence}
                        title="Matching academic evidence"
                      />

                      {Array.isArray(relatedEvidence) &&
                        relatedEvidence.length > 0 && (
                          <EducationEvidence
                            items={relatedEvidence}
                            title="Related education records for review"
                          />
                        )}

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
