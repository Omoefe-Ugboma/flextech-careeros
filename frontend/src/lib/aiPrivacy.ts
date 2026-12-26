// The one statement about what AI features send, used by every page that
// offers one. It must match backend tests/test_contact_masking.py: hiding contact
// details is not hiding who someone is, and reading an uploaded CV sends the full text.
export const AI_PRIVACY_NOTE =
  "Uses AI from OpenAI. Email addresses and recognised phone numbers are masked before your text is sent, but names, locations and other identifying information may still be processed by OpenAI.";
