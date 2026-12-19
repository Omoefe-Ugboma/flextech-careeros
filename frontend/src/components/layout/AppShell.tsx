import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../../context/useAuth";
import { WorkspaceContext } from "../../context/workspace-context";
import { getNotifications, markNotificationsRead } from "../../lib/careerApi";
import { getWorkspace, isEmployer, isJobSeeker, type Workspace } from "../../lib/employerJobs";
import { initials, notificationWhen } from "../../lib/format";
import type { NotificationList } from "../../types/career";
import Icon, { type IconName } from "../ui/Icon";

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  end?: boolean;
}

const SEEKER_NAV: { label: string; items: NavItem[] }[] = [
  {
    label: "Workspace",
    items: [
      { to: "/dashboard", label: "Dashboard", icon: "dashboard" },
      { to: "/profile", label: "Profile", icon: "user" },
      { to: "/cv", label: "CV documents", icon: "file" },
    ],
  },
  {
    label: "Opportunities",
    items: [
      { to: "/jobs", label: "Job discovery", icon: "briefcase" },
      { to: "/skills", label: "Skill gap", icon: "target" },
      { to: "/applications", label: "Applications", icon: "send" },
      { to: "/interviews", label: "Interview prep", icon: "chat" },
    ],
  },
  {
    label: "Insights",
    items: [{ to: "/analytics", label: "Analytics", icon: "chart" }],
  },
];

const EMPLOYER_NAV: NavItem[] = [{ to: "/employer/jobs", label: "Job postings", icon: "building" }];

const TITLES: [string, string][] = [
  ["/dashboard", "Dashboard"],
  ["/profile", "Profile"],
  ["/cv", "CV documents"],
  ["/jobs", "Job discovery"],
  ["/skills", "Skill gap analysis"],
  ["/applications", "Applications"],
  ["/interviews", "Interview preparation"],
  ["/analytics", "Analytics"],
  ["/notifications", "Notifications"],
  ["/settings", "Settings"],
  ["/employer", "Employer"],
];

const LEVEL_ICON: Record<string, IconName> = {
  success: "checkCircle",
  error: "error",
  warning: "alert",
  info: "info",
};

function NotificationMenu({
  data,
  onOpen,
  onClose,
  open,
}: {
  data: NotificationList | null;
  onOpen: () => void;
  onClose: () => void;
  open: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function onClick(event: MouseEvent) {
      if (!ref.current?.contains(event.target as Node)) onClose();
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  const unread = data?.unread_count ?? 0;

  return (
    <div className="dropdown" ref={ref}>
      <button
        type="button"
        className="btn btn-ghost btn-icon"
        aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
        aria-expanded={open}
        onClick={() => (open ? onClose() : onOpen())}
        style={{ position: "relative" }}
      >
        <Icon name="bell" size={18} />
        {unread > 0 && (
          <span
            aria-hidden="true"
            style={{
              position: "absolute",
              top: 5,
              right: 5,
              minWidth: 16,
              height: 16,
              padding: "0 4px",
              borderRadius: 999,
              background: "var(--red-600)",
              color: "#fff",
              fontSize: 10,
              fontWeight: 700,
              lineHeight: "16px",
            }}
          >
            {unread > 9 ? "9+" : unread}
          </span>
        )}
      </button>
      {open && (
        <div className="dropdown-panel" role="dialog" aria-label="Notifications">
          <div className="row-between" style={{ padding: "12px 14px", borderBottom: "1px solid var(--border)" }}>
            <h3>Notifications</h3>
            <Link to="/notifications" className="text-sm" onClick={onClose}>
              View all
            </Link>
          </div>
          {!data ? (
            <p className="text-muted text-sm" style={{ padding: 16 }}>
              Loading…
            </p>
          ) : data.items.length === 0 ? (
            <p className="text-muted text-sm" style={{ padding: 16 }}>
              You're all caught up. Processing results, application updates and follow-up reminders will appear here.
            </p>
          ) : (
            <ul className="list" style={{ maxHeight: 360, overflowY: "auto" }}>
              {data.items.slice(0, 8).map((item) => (
                <li key={item.id}>
                  <Link
                    to={item.href ?? "/notifications"}
                    className="list-item list-item-link"
                    style={{ padding: "10px 14px", alignItems: "flex-start" }}
                    onClick={onClose}
                  >
                    <span style={{ color: `var(--${item.level === "error" ? "red" : item.level === "warning" ? "amber" : item.level === "success" ? "green" : "blue"}-600)`, marginTop: 2 }}>
                      <Icon name={LEVEL_ICON[item.level] ?? "info"} size={16} />
                    </span>
                    <span style={{ flex: 1, minWidth: 0 }}>
                      <span className="text-strong" style={{ display: "block", fontSize: "var(--text-sm)" }}>
                        {item.title}
                      </span>
                      {item.detail && <span className="text-xs text-muted truncate" style={{ display: "block" }}>{item.detail}</span>}
                      <span className="text-xs text-muted">{notificationWhen(item.kind, item.occurred_at)}</span>
                    </span>
                    {item.unread && <span aria-label="Unread" style={{ width: 8, height: 8, borderRadius: 4, background: "var(--blue-500)", marginTop: 6 }} />}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

export default function AppShell({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  // The mobile navigation is open for the page it was opened on only, so
  // navigating closes it.
  const [navOpenOn, setNavOpenOn] = useState<string | null>(null);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [workspaceFailed, setWorkspaceFailed] = useState(false);
  const [notifications, setNotifications] = useState<NotificationList | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    getWorkspace(controller.signal)
      .then(setWorkspace)
      .catch(() => {
        if (!controller.signal.aborted) setWorkspaceFailed(true);
      });
    return () => controller.abort();
  }, []);

  const loadNotifications = useCallback(async (): Promise<NotificationList | null> => {
    try {
      const list = await getNotifications();
      setNotifications(list);
      return list;
    } catch {
      return null;
    }
  }, []);

  useEffect(() => {
    // Polled like an external subscription: once straight away, then every minute.
    const first = window.setTimeout(() => void loadNotifications(), 0);
    const timer = window.setInterval(() => void loadNotifications(), 60_000);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
  }, [loadNotifications]);

  const navOpen = navOpenOn === location.pathname;

  const showSeeker = workspaceFailed || (workspace !== null && isJobSeeker(workspace));
  const showEmployer = workspaceFailed || (workspace !== null && isEmployer(workspace));

  const title = TITLES.find(([prefix]) => location.pathname.startsWith(prefix))?.[1] ?? "CareerOS";
  const role = workspace?.roles.includes("platform_admin")
    ? "Platform admin"
    : showEmployer && !showSeeker
      ? "Employer"
      : "Candidate";

  // Opening the menu shows the latest list, then marks it read (the
  // items stay highlighted as new until the menu is next opened).
  async function openNotifications() {
    setMenuOpen(true);
    const latest = await loadNotifications();
    if (latest && latest.unread_count > 0) {
      try {
        await markNotificationsRead();
      } catch {
        // Still unread; tried again next time.
      }
    }
  }

  const contextValue = useMemo(
    () => ({
      workspace,
      showSeeker,
      showEmployer,
      unreadCount: notifications?.unread_count ?? 0,
      refreshNotifications: () => void loadNotifications(),
    }),
    [workspace, showSeeker, showEmployer, notifications, loadNotifications],
  );

  async function signOut() {
    await logout();
    navigate("/login", { replace: true });
  }

  return (
    <WorkspaceContext.Provider value={contextValue}>
      <div className={`shell ${navOpen ? "nav-open" : ""}`}>
        <aside className="sidebar" aria-label="Main navigation">
          <Link to="/dashboard" className="sidebar-brand">
            <span className="brand-mark">F</span>
            <span className="brand-name">
              CareerOS
              <small>by FlexTech</small>
            </span>
          </Link>

          <nav>
            {showSeeker &&
              SEEKER_NAV.map((group) => (
                <div className="sidebar-section" key={group.label}>
                  <div className="sidebar-label">{group.label}</div>
                  {group.items.map((item) => (
                    <NavLink key={item.to} to={item.to} end={item.end} className="nav-link">
                      <Icon name={item.icon} size={18} />
                      {item.label}
                    </NavLink>
                  ))}
                </div>
              ))}
            {!showSeeker && (
              <div className="sidebar-section">
                <div className="sidebar-label">Workspace</div>
                <NavLink to="/dashboard" className="nav-link">
                  <Icon name="dashboard" size={18} />
                  Dashboard
                </NavLink>
              </div>
            )}
            {showEmployer && (
              <div className="sidebar-section">
                <div className="sidebar-label">Employer</div>
                {EMPLOYER_NAV.map((item) => (
                  <NavLink key={item.to} to={item.to} className="nav-link">
                    <Icon name={item.icon} size={18} />
                    {item.label}
                  </NavLink>
                ))}
              </div>
            )}
            <div className="sidebar-section">
              <div className="sidebar-label">Account</div>
              <NavLink to="/notifications" className="nav-link">
                <Icon name="bell" size={18} />
                Notifications
                {(notifications?.unread_count ?? 0) > 0 && <span className="nav-count">{notifications?.unread_count}</span>}
              </NavLink>
              <NavLink to="/settings" className="nav-link">
                <Icon name="settings" size={18} />
                Settings
              </NavLink>
            </div>
          </nav>

          <div className="sidebar-footer">
            <div className="sidebar-user">
              <span className="avatar">{initials(user?.email)}</span>
              <div style={{ minWidth: 0, flex: 1 }}>
                <div className="sidebar-user-email truncate">{user?.email}</div>
                <div className="sidebar-user-role">{role}</div>
              </div>
              <button type="button" className="btn btn-ghost btn-icon btn-sm" onClick={() => void signOut()} aria-label="Sign out" title="Sign out" style={{ color: "var(--navy-300)" }}>
                <Icon name="logout" size={16} />
              </button>
            </div>
          </div>
        </aside>
        <div className="scrim" onClick={() => setNavOpenOn(null)} aria-hidden="true" />

        <div className="main">
          <header className="topbar">
            <button type="button" className="btn btn-ghost btn-icon menu-button" onClick={() => setNavOpenOn(location.pathname)} aria-label="Open navigation">
              <Icon name="menu" size={18} />
            </button>
            <div className="topbar-title">
              CareerOS / <strong>{title}</strong>
            </div>
            <div className="spacer" />
            <NotificationMenu
              data={notifications}
              open={menuOpen}
              onOpen={() => void openNotifications()}
              onClose={() => setMenuOpen(false)}
            />
            <Link to="/settings" className="btn btn-ghost btn-icon" aria-label="Settings">
              <Icon name="settings" size={18} />
            </Link>
          </header>
          <main className="content" id="main-content">
            {children}
          </main>
        </div>
      </div>
    </WorkspaceContext.Provider>
  );
}
