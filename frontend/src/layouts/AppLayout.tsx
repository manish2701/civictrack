import type { ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";

import NotificationBell from "../components/NotificationBell";
import { useAuth } from "../context/auth-context";
import { COMING_SOON_NAV, NAV_ITEMS, ROLE_LABELS, type NavItem } from "../utils/roles";

function navLinkClass(isActive: boolean): string {
  return [
    "block whitespace-nowrap rounded-md px-3 py-2 text-sm font-medium",
    isActive ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100",
  ].join(" ");
}

/**
 * Active check that also understands query-string links (the admin
 * "Review queue" link is /admin/complaints?tab=review, which NavLink
 * alone would light up together with plain "Complaints").
 */
function isNavItemActive(item: NavItem, pathname: string, search: string): boolean {
  const [path, query] = item.to.split("?");
  if (query) {
    return pathname === path && search.includes(query);
  }
  if (item.end) {
    // Exact path, and not the query variant of the same page.
    return pathname === path && !search.includes("tab=review");
  }
  return pathname === path || pathname.startsWith(`${path}/`);
}

/** Shared authenticated layout with a role-based sidebar. */
export default function AppLayout({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  if (!user) {
    return null;
  }

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="min-h-screen bg-slate-50 md:flex">
      <aside className="border-b border-slate-200 bg-white md:flex md:min-h-screen md:w-64 md:flex-col md:border-b-0 md:border-r">
        <div className="px-5 py-4">
          <Link to="/" className="text-xl font-bold text-slate-900">
            CivicTrack
          </Link>
          <p className="mt-1 text-sm text-slate-600">{user.name}</p>
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
            {ROLE_LABELS[user.role]}
            {user.department_name ? ` · ${user.department_name}` : ""}
          </p>
          <div className="mt-3">
            <NotificationBell />
          </div>
        </div>
        <nav aria-label="Primary" className="flex gap-1 overflow-x-auto px-3 pb-3 md:flex-col md:overflow-visible">
          {NAV_ITEMS[user.role].map((item) => (
            <NavLink
              key={item.label}
              to={item.to}
              end={item.end}
              className={() =>
                navLinkClass(isNavItemActive(item, location.pathname, location.search))
              }
            >
              {item.label}
            </NavLink>
          ))}
          {COMING_SOON_NAV[user.role].map((item) => (
            <span
              key={item.label}
              aria-disabled="true"
              title={`Coming in ${item.step}`}
              className="block cursor-not-allowed whitespace-nowrap rounded-md px-3 py-2 text-sm text-slate-400"
            >
              {item.label}
              <span className="ml-2 text-xs">({item.step})</span>
            </span>
          ))}
        </nav>
        <div className="px-5 pb-5 md:mt-auto">
          <button
            type="button"
            onClick={handleLogout}
            className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100"
          >
            Log out
          </button>
        </div>
      </aside>
      <main className="mx-auto w-full max-w-5xl flex-1 px-5 py-8">{children}</main>
    </div>
  );
}
