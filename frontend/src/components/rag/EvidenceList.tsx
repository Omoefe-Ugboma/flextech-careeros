import { Badge } from "../ui/primitives";
import { closeness, KIND_LABEL, orderRequirements, type JobEvidence } from "../../lib/assistantApi";

// Per-requirement CV evidence found by meaning, not keywords. Nothing
// here is generated: every item is quoted from the approved CV, and a
// requirement without evidence is shown as something to check.

export default function EvidenceList({ evidence, subject = "your" }: { evidence: JobEvidence; subject?: "your" | "their" }) {
  const requirements = orderRequirements(evidence.requirements);
  if (requirements.length === 0) {
    return <p className="text-sm text-muted">This job lists no skills or qualifications to compare.</p>;
  }
  return (
    <div className="stack">
      <p className="text-sm text-secondary" style={{ margin: 0 }}>
        Related evidence found for <strong>{evidence.supported}</strong> of <strong>{evidence.total}</strong> requirements.
        Items are quoted from {subject} approved CV and matched by meaning; check each one, as related is not the same as equivalent.
      </p>
      <ul className="list" aria-label="Requirements and CV evidence">
        {requirements.map((item, index) => (
          <li key={`${item.kind}-${index}`} className="list-item stack-sm" style={{ alignItems: "stretch", paddingInline: 0 }}>
            <div className="row" style={{ justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
              <span>
                <span className="text-strong">{item.requirement}</span>{" "}
                <span className="text-xs text-muted">{KIND_LABEL[item.kind]}</span>
              </span>
              {item.supported ? <Badge tone="green" dot>Evidence found</Badge> : <Badge tone="amber" dot>No evidence found</Badge>}
            </div>
            {item.evidence.length > 0 ? (
              <ul style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 4 }}>
                {item.evidence.map((e) => {
                  const near = closeness(e.similarity);
                  return (
                    <li key={e.reference} className="text-sm">
                      <span className="text-muted">{e.label}:</span> “{e.text}” <Badge tone={near.tone}>{near.label}</Badge>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-sm text-muted" style={{ margin: 0 }}>
                Nothing in {subject} approved CV relates to this requirement.
              </p>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
