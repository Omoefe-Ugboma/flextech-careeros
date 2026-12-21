// What a person should check before relying on an AI extraction
// (backend app/services/ai_safety.py stores it as extracted_data._review).
// The checks behind it are signals for a human, not a guarantee: this
// note never claims a document is safe, only what to look at.
import { readExtractionReview } from "../../lib/extractionReview";
import { Alert } from "../ui/primitives";

const REASONS: Record<string, string> = {
  hidden_characters_removed: "The document contained hidden characters, which were removed before processing.",
  instruction_like_text: "The document contains text that reads like instructions to an AI system.",
  values_not_found_in_document: "Some extracted details could not be found in the document's text.",
};

export default function ExtractionReviewNote({ data, subject }: { data: unknown; subject: string }) {
  const review = readExtractionReview(data);
  if (!review?.requires_review) return null;
  return (
    <Alert tone="warning" title={`Check this ${subject} carefully before relying on it`}>
      <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
        {review.reasons.map((reason) => (
          <li key={reason}>{REASONS[reason] ?? reason}</li>
        ))}
      </ul>
      {review.values_not_found && review.values_not_found.length > 0 && (
        <p style={{ margin: "6px 0 0" }}>Not found in the document: {review.values_not_found.join("; ")}</p>
      )}
    </Alert>
  );
}
