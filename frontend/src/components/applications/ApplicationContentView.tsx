import { sectionLabel } from "../../lib/applicationLabels";
import type { ApplicationContent, EvidenceSource } from "../../types/application";
import "./ApplicationReview.css";

type Props = {
  content: ApplicationContent;
  // The cited CV entries, when known. Approval records in the history
  // have none: their quotes are then labelled "From your CV".
  evidenceSources: Record<string, EvidenceSource> | null;
  // h3 on the detail page; h4 inside the history.
  headingLevel?: 3 | 4;
};

// Read-only display of a cover letter and its fit points, each with the
// job requirement it addresses and the CV evidence it cites, so the
// candidate can judge whether the evidence supports it.
export default function ApplicationContentView({
  content,
  evidenceSources,
  headingLevel = 3,
}: Props) {
  const Heading = headingLevel === 4 ? "h4" : "h3";

  return (
    <div className="application-content-view">
      <Heading>Cover letter</Heading>
      <div className="application-cover-letter">{content.cover_letter}</div>

      <Heading>How you fit the role</Heading>
      {content.fit_points.length === 0 ? (
        <p className="application-muted">No fit points.</p>
      ) : (
        <ol className="application-fit-points">
          {content.fit_points.map((point) => (
            <li key={point.id}>
              <p className="application-fit-statement">{point.text}</p>
              <p className="application-fit-requirement">
                Requirement: {point.requirement.text}
              </p>
              {point.evidence.length > 0 && (
                <ul className="application-evidence">
                  {point.evidence.map((reference, index) => {
                    const source = evidenceSources?.[reference.source_id];
                    return (
                      <li key={`${reference.source_id}-${index}`}>
                        <q>{reference.quote}</q>
                        <span className="application-evidence-source">
                          {" "}
                          From your CV
                          {source ? `: ${sectionLabel(source.section)}` : ""}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
