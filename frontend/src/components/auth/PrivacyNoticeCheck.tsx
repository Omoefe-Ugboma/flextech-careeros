/** The box a person ticks to accept the privacy notice now in force. */
export default function PrivacyNoticeCheck({
  notice,
  accepted,
  onChange,
}: {
  notice: { url: string; version: string } | null;
  accepted: boolean;
  onChange: (accepted: boolean) => void;
}) {
  if (!notice) return null;
  return (
    <label className="row text-sm" style={{ gap: 8, alignItems: "flex-start", margin: "4px 0 16px" }}>
      <input type="checkbox" checked={accepted} onChange={(event) => onChange(event.target.checked)} />
      <span>
        I have read and accept the{" "}
        <a href={notice.url} target="_blank" rel="noreferrer">privacy notice</a> (version {notice.version}).
      </span>
    </label>
  );
}
