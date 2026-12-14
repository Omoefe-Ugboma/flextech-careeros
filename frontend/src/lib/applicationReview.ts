// Rules shared by the application review components and the detail
// page: the editing draft, and what an approval must match. Pure
// functions; nothing here is stored in the browser.

import { parseContent } from "./applicationsApi";
import type { ApplicationContent, ApplicationRead } from "../types/application";

// An edit in progress, in memory only (never browser storage).
// baseVersion is the content_version the edit started from: a save
// sends it, so an edit of an older version is refused by the server.
// baseContent is that version's content, kept so the editor still shows
// what the edit started from if newer data arrives.
export type Draft = {
  baseVersion: number;
  baseContent: ApplicationContent;
  coverLetter: string;
  keptIds: string[];
};

// A draft that was not saved and can no longer be (the application
// changed, or the save was refused). Kept until the candidate discards
// it; never merged into newer content.
export type OutdatedDraft = Draft & { key: number };

export function startDraft(baseVersion: number, content: ApplicationContent): Draft {
  return {
    baseVersion,
    baseContent: content,
    coverLetter: content.cover_letter,
    keptIds: content.fit_points.map((point) => point.id),
  };
}

// The IDs to keep, in the stored order (the server keeps that order).
export function keptInOrder(draft: Draft): string[] {
  return draft.baseContent.fit_points
    .filter((point) => draft.keptIds.includes(point.id))
    .map((point) => point.id);
}

export function draftIsDirty(draft: Draft): boolean {
  // The server trims the cover letter before comparing it with the
  // stored one.
  return (
    draft.coverLetter.trim() !== draft.baseContent.cover_letter ||
    keptInOrder(draft).length !== draft.baseContent.fit_points.length
  );
}

// True when the application's current content is exactly what saving
// this draft produces (the cover letter trimmed, the kept fit points in
// their stored order). Used after a save whose response was lost: a
// newer version that matches shows the save went through.
export function draftMatchesContent(draft: Draft, application: ApplicationRead): boolean {
  const content = parseContent(application.content);
  if (!content) {
    return false;
  }
  const kept = keptInOrder(draft);
  return (
    content.cover_letter === draft.coverLetter.trim() &&
    content.fit_points.length === kept.length &&
    content.fit_points.every((point, index) => point.id === kept[index])
  );
}

// What the candidate reviewed when they opened the approval
// confirmation. The approval request sends exactly these values.
export type ApprovalSnapshot = {
  contentVersion: number;
  contentHash: string;
  liveJobHash: string | null;
};

export function snapshotOf(application: ApplicationRead): ApprovalSnapshot | null {
  if (application.content_hash === null) {
    return null;
  }
  return {
    contentVersion: application.content_version,
    contentHash: application.content_hash,
    liveJobHash: application.live_job_hash,
  };
}

// True only if the application still shows exactly what was reviewed.
export function snapshotMatches(
  snapshot: ApprovalSnapshot,
  application: ApplicationRead,
): boolean {
  return (
    snapshot.contentVersion === application.content_version &&
    snapshot.contentHash === application.content_hash &&
    snapshot.liveJobHash === application.live_job_hash
  );
}

// The current version is approved.
export function isApprovedVersion(application: ApplicationRead): boolean {
  return (
    application.status === "approved" &&
    application.current_approval !== null &&
    application.current_approval.content_version === application.content_version
  );
}

// The job changed since preparation, so approving needs the change
// confirmed against this exact live_job_hash.
export function needsJobAcknowledgement(application: ApplicationRead): boolean {
  return application.job_changes.length > 0 && application.live_job_hash !== null;
}
