// The review block an AI extraction carries (backend
// app/services/ai_safety.py stores it as extracted_data._review).

export interface ExtractionReview {
  policy_version: string;
  requires_review: boolean;
  reasons: string[];
  values_not_found?: string[];
}

export function readExtractionReview(data: unknown): ExtractionReview | null {
  const review = (data as { _review?: unknown } | null)?._review as Partial<ExtractionReview> | undefined;
  if (!review || typeof review.requires_review !== "boolean" || !Array.isArray(review.reasons)) return null;
  return {
    policy_version: String(review.policy_version ?? ""),
    requires_review: review.requires_review,
    reasons: review.reasons.filter((reason): reason is string => typeof reason === "string"),
    values_not_found: Array.isArray(review.values_not_found)
      ? review.values_not_found.filter((value): value is string => typeof value === "string")
      : [],
  };
}

/** Removes the review block, so it is never sent back as data. */
export function withoutReview<T extends object>(data: T): T {
  const copy = { ...data } as T & { _review?: unknown };
  delete copy._review;
  return copy;
}
