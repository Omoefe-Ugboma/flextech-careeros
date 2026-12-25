import { Link } from "react-router-dom";

import Icon, { type IconName } from "../components/ui/Icon";
import { Alert, Badge, Button, Card, EmptyState, PageHeader, PageSkeleton } from "../components/ui/primitives";
import { useWorkspace } from "../context/workspace-context";
import { getNotifications, markNotificationsRead } from "../lib/careerApi";
import { formatDate, notificationWhen } from "../lib/format";
import { useAsync } from "../lib/useAsync";

const LEVEL_ICON: Record<string, { icon: IconName; color: string }> = {
  info: { icon: "info", color: "var(--blue-600)" },
  success: { icon: "checkCircle", color: "var(--green-600)" },
  warning: { icon: "calendar", color: "var(--amber-600)" },
  error: { icon: "alert", color: "var(--red-600)" },
};

export default function NotificationsPage() {
  const { refreshNotifications } = useWorkspace();
  const state = useAsync((signal) => getNotifications(signal), [], "Could not load notifications.");

  async function markAll() {
    try {
      await markNotificationsRead();
    } catch {
      return; // still unread
    }
    state.setData((d) => ({ unread_count: d.items.filter((i) => i.kind === "reminder").length, items: d.items.map((i) => ({ ...i, unread: i.kind === "reminder" ? i.unread : false })) }));
    refreshNotifications();
  }

  if (state.status === "loading") return <PageSkeleton />;

  return (
    <div>
      <PageHeader
        title="Notifications"
        description="Updates about your CVs and applications, and follow-up reminders you set. CareerOS shows notifications in the app only."
        actions={
          <>
            <Link to="/settings#notifications" className="btn btn-secondary"><Icon name="settings" size={16} /> Preferences</Link>
            <Button icon="check" disabled={!state.data?.unread_count} onClick={() => void markAll()}>Mark all as read</Button>
          </>
        }
      />
      {state.error && <Alert tone="error">{state.error}</Alert>}
      {state.data && (
        <Card bodyClassName="">
          {state.data.items.length === 0 ? (
            <EmptyState icon="bell" title="You're all caught up">Notifications appear when a CV finishes processing, an application changes or a follow-up is due.</EmptyState>
          ) : (
            <ul className="list">
              {state.data.items.map((item) => {
                const level = LEVEL_ICON[item.level] ?? LEVEL_ICON.info;
                const body = (
                  <>
                    <span style={{ color: level.color, marginTop: 2 }}><Icon name={level.icon} size={18} /></span>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div className="row" style={{ gap: 8 }}>
                        <span className={item.unread ? "text-strong" : ""}>{item.title}</span>
                        {item.unread && <Badge tone="blue">New</Badge>}
                      </div>
                      {item.detail && <div className="text-sm text-muted">{item.detail}</div>}
                    </div>
                    <span className="text-xs text-muted nowrap" title={formatDate(item.occurred_at)}>{notificationWhen(item.kind, item.occurred_at)}</span>
                  </>
                );
                return (
                  <li key={item.id}>
                    {item.href ? (
                      <Link to={item.href} className="list-item list-item-link" style={{ alignItems: "flex-start", color: "inherit", background: item.unread ? "var(--blue-50)" : undefined }}>{body}</Link>
                    ) : (
                      <div className="list-item" style={{ alignItems: "flex-start" }}>{body}</div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
      )}
    </div>
  );
}
