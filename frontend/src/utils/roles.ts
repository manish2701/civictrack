import type { UserRole } from "../types/auth";

export const ROLE_LABELS: Record<UserRole, string> = {
  CITIZEN: "Citizen",
  ADMIN: "Administrator",
  OFFICER: "Department Officer",
  WORKER: "Field Worker",
};

export const DASHBOARD_PATHS: Record<UserRole, string> = {
  CITIZEN: "/citizen",
  ADMIN: "/admin",
  OFFICER: "/officer",
  WORKER: "/worker",
};

export function dashboardPathForRole(role: UserRole): string {
  return DASHBOARD_PATHS[role];
}

export interface NavItem {
  label: string;
  to: string;
  /** Match the path exactly (dashboard links, so sub-pages don't light them up). */
  end?: boolean;
}

/** Real sidebar links per role (complete as of Step 9). */
export const NAV_ITEMS: Record<UserRole, NavItem[]> = {
  CITIZEN: [
    { label: "Dashboard", to: "/citizen", end: true },
    { label: "Report a complaint", to: "/citizen/report" },
    { label: "My complaints", to: "/citizen/complaints" },
    { label: "Notifications", to: "/notifications" },
    { label: "My profile", to: "/profile" },
  ],
  ADMIN: [
    { label: "Dashboard", to: "/admin", end: true },
    { label: "Complaints", to: "/admin/complaints", end: true },
    { label: "Review queue", to: "/admin/complaints?tab=review" },
    { label: "Escalations", to: "/admin/escalations" },
    { label: "Users", to: "/admin/users" },
    { label: "Departments", to: "/admin/departments" },
    { label: "Categories & SLA", to: "/admin/categories" },
    { label: "Audit log", to: "/admin/audit-log" },
    { label: "Notifications", to: "/notifications" },
    { label: "My profile", to: "/profile" },
  ],
  OFFICER: [
    { label: "Dashboard", to: "/officer", end: true },
    { label: "Queues", to: "/officer/complaints" },
    { label: "Escalations", to: "/officer/escalations" },
    { label: "Notifications", to: "/notifications" },
    { label: "My profile", to: "/profile" },
  ],
  WORKER: [
    { label: "Dashboard", to: "/worker", end: true },
    { label: "My tasks", to: "/worker/complaints" },
    { label: "Notifications", to: "/notifications" },
    { label: "My profile", to: "/profile" },
  ],
};

export interface ComingSoonItem {
  label: string;
  step: string;
}

/** Sidebar entries that arrive in later build steps (shown disabled). */
/** All planned pages exist as of Step 9; nothing is coming soon. */
export const COMING_SOON_NAV: Record<UserRole, ComingSoonItem[]> = {
  CITIZEN: [],
  ADMIN: [],
  OFFICER: [],
  WORKER: [],
};

export const DASHBOARD_DESCRIPTIONS: Record<UserRole, string> = {
  CITIZEN: "Report infrastructure problems, track their progress, and verify resolutions.",
  ADMIN:
    "Review and route complaints, monitor SLA escalations, manage users, departments, categories and SLA, and inspect the audit log.",
  OFFICER:
    "Review incoming complaints for your department, assign field workers, reject with a reason, and follow up escalated overdue complaints.",
  WORKER:
    "See your assigned tasks, start work, add progress notes, and submit resolution evidence with after photos.",
};
