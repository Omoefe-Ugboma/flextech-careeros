import { useEffect, useId, useRef, useState } from "react";

import {
  draftIsDirty,
  keptInOrder,
  type Draft,
  type OutdatedDraft,
} from "../../lib/applicationReview";
import { MAX_COVER_LETTER_LENGTH } from "../../types/application";
import "./ApplicationReview.css";

function coverLetterProblem(text: string): string | null {
  const length = text.trim().length;
  if (length === 0) {
    return "The cover letter cannot be empty.";
  }
  if (length > MAX_COVER_LETTER_LENGTH) {
    const over = length - MAX_COVER_LETTER_LENGTH;
    return `The cover letter is ${over} character${over === 1 ? "" : "s"} too long.`;
  }
  return null;
}

type EditorProps = {
  draft: Draft;
  onChange: (draft: Draft) => void;
  onSave: () => void;
  onCancel: () => void;
  saving: boolean;
  // Why saving is unavailable (for example an unconfirmed outcome), or null.
  saveBlockedReason: string | null;
  // The approved version a save would clear, or null.
  clearsApprovalOfVersion: number | null;
};

export default function ApplicationEditor({
  draft,
  onChange,
  onSave,
  onCancel,
  saving,
  saveBlockedReason,
  clearsApprovalOfVersion,
}: EditorProps) {
  const id = useId();
  const textArea = useRef<HTMLTextAreaElement | null>(null);
  const keepButton = useRef<HTMLButtonElement | null>(null);
  const [confirming, setConfirming] = useState<"save" | "discard" | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    textArea.current?.focus();
  }, []);

  useEffect(() => {
    if (confirming) {
      keepButton.current?.focus();
    }
  }, [confirming]);

  const problem = coverLetterProblem(draft.coverLetter);
  const trimmedLength = draft.coverLetter.trim().length;
  const kept = keptInOrder(draft);
  const allRemoved = draft.baseContent.fit_points.length > 0 && kept.length === 0;

  // While a save is in progress the draft is locked: the request was
  // built from it, so it must not change until the outcome is known.
  function update(changes: Partial<Draft>) {
    if (saving) {
      return;
    }
    setMessage(null);
    setConfirming(null);
    onChange({ ...draft, ...changes });
  }

  function toggle(pointId: string, keep: boolean) {
    update({
      keptIds: keep
        ? [...draft.keptIds, pointId]
        : draft.keptIds.filter((kept) => kept !== pointId),
    });
  }

  function requestSave() {
    if (saving) {
      return;
    }
    if (problem) {
      // The problem is already shown beside the cover letter.
      textArea.current?.focus();
      return;
    }
    if (!draftIsDirty(draft)) {
      setMessage("No changes to save.");
      return;
    }
    if (clearsApprovalOfVersion !== null) {
      setConfirming("save");
      return;
    }
    onSave();
  }

  function requestCancel() {
    if (saving) {
      return;
    }
    if (draftIsDirty(draft)) {
      setConfirming("discard");
      return;
    }
    onCancel();
  }

  return (
    <div className="application-editor">
      <p className="application-muted">
        Editing version {draft.baseVersion}. You can change the cover letter
        and remove fit points. Fit points cannot be added or reworded.
      </p>

      <label className="application-editor-label" htmlFor={`${id}-letter`}>
        Cover letter
      </label>
      <textarea
        id={`${id}-letter`}
        ref={textArea}
        className="application-editor-letter"
        value={draft.coverLetter}
        onChange={(event) => update({ coverLetter: event.target.value })}
        disabled={saving}
        rows={14}
        aria-describedby={`${id}-count${problem ? ` ${id}-problem` : ""}`}
        aria-invalid={problem !== null}
      />
      <p
        id={`${id}-count`}
        className={`application-editor-count${problem ? " application-editor-over" : ""}`}
      >
        {trimmedLength} of {MAX_COVER_LETTER_LENGTH} characters
      </p>
      {problem && (
        <p id={`${id}-problem`} className="application-field-error">
          {problem}
        </p>
      )}

      <fieldset className="application-editor-points">
        <legend>Fit points to keep</legend>
        {draft.baseContent.fit_points.length === 0 ? (
          <p className="application-muted">There are no fit points.</p>
        ) : (
          <ul>
            {draft.baseContent.fit_points.map((point) => {
              const keep = draft.keptIds.includes(point.id);
              return (
                <li
                  key={point.id}
                  className={keep ? undefined : "application-editor-removed"}
                >
                  <input
                    type="checkbox"
                    id={`${id}-keep-${point.id}`}
                    checked={keep}
                    onChange={(event) => toggle(point.id, event.target.checked)}
                    disabled={saving}
                    aria-describedby={`${id}-req-${point.id}`}
                  />
                  <div>
                    <label htmlFor={`${id}-keep-${point.id}`}>
                      Keep: {point.text}
                    </label>
                    <p id={`${id}-req-${point.id}`} className="application-fit-requirement">
                      Requirement: {point.requirement.text}
                      {!keep && (
                        <strong className="application-editor-removal">
                          {" "}
                          Will be removed when you save.
                        </strong>
                      )}
                    </p>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {allRemoved && (
          <p className="application-hint" role="status">
            All fit points are set to be removed. Your application will have
            no fit points.
          </p>
        )}
      </fieldset>

      {message && (
        <p className="application-field-error" role="alert">
          {message}
        </p>
      )}
      {saveBlockedReason && (
        <p className="application-hint">{saveBlockedReason}</p>
      )}

      {confirming === null && (
        <div className="application-action-buttons">
          <button
            type="button"
            className="application-primary"
            onClick={requestSave}
            disabled={saving || saveBlockedReason !== null}
          >
            {saving ? "Saving..." : "Save changes"}
          </button>
          <button type="button" onClick={requestCancel} disabled={saving}>
            Cancel
          </button>
        </div>
      )}

      {confirming === "save" && (
        <div
          className="application-confirm"
          role="alertdialog"
          aria-labelledby={`${id}-save-title`}
          aria-describedby={`${id}-save-text`}
          onKeyDown={(event) => {
            if (event.key === "Escape") setConfirming(null);
          }}
        >
          <h2 id={`${id}-save-title`}>Save and clear your approval?</h2>
          <p id={`${id}-save-text`}>
            You approved version {clearsApprovalOfVersion}. Saving these changes
            creates a new version and clears that approval; you can approve the
            new version afterwards.
          </p>
          <div className="application-action-buttons">
            <button
              type="button"
              className="application-primary"
              onClick={() => {
                setConfirming(null);
                onSave();
              }}
              disabled={saving || saveBlockedReason !== null}
            >
              Save changes
            </button>
            <button type="button" ref={keepButton} onClick={() => setConfirming(null)}>
              Keep editing
            </button>
          </div>
        </div>
      )}

      {confirming === "discard" && (
        <div
          className="application-confirm"
          role="alertdialog"
          aria-labelledby={`${id}-discard-title`}
          aria-describedby={`${id}-discard-text`}
          onKeyDown={(event) => {
            if (event.key === "Escape") setConfirming(null);
          }}
        >
          <h2 id={`${id}-discard-title`}>Discard your changes?</h2>
          <p id={`${id}-discard-text`}>Your unsaved changes will be lost.</p>
          <div className="application-action-buttons">
            <button
              type="button"
              className="application-danger"
              onClick={onCancel}
              disabled={saving}
            >
              Discard changes
            </button>
            <button type="button" ref={keepButton} onClick={() => setConfirming(null)}>
              Keep editing
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

type OutdatedProps = {
  draft: OutdatedDraft;
  currentVersion: number;
  onDiscard: () => void;
};

// An unsaved draft that can no longer be saved. Shown, clearly labelled,
// until the candidate discards it, so they can copy their text and start
// a fresh edit from the current version.
export function OutdatedDraftNotice({ draft, currentVersion, onDiscard }: OutdatedProps) {
  const id = useId();
  const textArea = useRef<HTMLTextAreaElement | null>(null);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [copyStatus, setCopyStatus] = useState<string | null>(null);
  const kept = new Set(keptInOrder(draft));

  async function copy() {
    try {
      await navigator.clipboard.writeText(draft.coverLetter);
      setCopyStatus("Cover letter copied.");
    } catch {
      // No clipboard access: select the text so it can be copied by hand.
      textArea.current?.focus();
      textArea.current?.select();
      setCopyStatus("The text is selected. Press Ctrl+C (or Cmd+C) to copy it.");
    }
  }

  return (
    <section
      className="application-outdated-draft"
      aria-labelledby={`${id}-title`}
    >
      <h2 id={`${id}-title`}>Unsaved draft (outdated)</h2>
      <p>
        This draft was <strong>not saved</strong>. It was based on version{" "}
        {draft.baseVersion}, and the application is now at version{" "}
        {currentVersion}
        {draft.baseVersion === currentVersion
          ? ", but the server refused the save"
          : ""}
        . It will not be merged into the current version. Review the current
        version below, then choose Edit to start a fresh edit; you can copy
        your text from here.
      </p>

      <label className="application-editor-label" htmlFor={`${id}-letter`}>
        Your unsaved cover letter
      </label>
      <textarea
        id={`${id}-letter`}
        ref={textArea}
        className="application-editor-letter"
        value={draft.coverLetter}
        readOnly
        rows={8}
      />

      <p className="application-editor-label">Fit points you had chosen to keep</p>
      {draft.baseContent.fit_points.length === 0 ? (
        <p className="application-muted">There were no fit points.</p>
      ) : (
        <ul className="application-outdated-points">
          {draft.baseContent.fit_points.map((point) => (
            <li key={point.id}>
              {kept.has(point.id) ? "Kept: " : "Removed: "}
              {point.text}
            </li>
          ))}
        </ul>
      )}

      <div aria-live="polite">
        {copyStatus && <p className="application-hint">{copyStatus}</p>}
      </div>

      {confirmDiscard ? (
        <div className="application-action-buttons">
          <button type="button" className="application-danger" onClick={onDiscard}>
            Discard this draft permanently
          </button>
          <button type="button" onClick={() => setConfirmDiscard(false)}>
            Keep it
          </button>
        </div>
      ) : (
        <div className="application-action-buttons">
          <button type="button" onClick={() => void copy()}>
            Copy cover letter
          </button>
          <button type="button" onClick={() => setConfirmDiscard(true)}>
            Discard draft
          </button>
        </div>
      )}
    </section>
  );
}
