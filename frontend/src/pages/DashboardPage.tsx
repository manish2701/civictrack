import AdminDashboard from "../components/AdminDashboard";
import AnalyticsPanel from "../components/AnalyticsPanel";
import CitizenDashboard from "../components/CitizenDashboard";
import OfficerDashboard from "../components/OfficerDashboard";
import WorkerDashboard from "../components/WorkerDashboard";
import { useAuth } from "../context/auth-context";
import AppLayout from "../layouts/AppLayout";
import { COMING_SOON_NAV, DASHBOARD_DESCRIPTIONS, ROLE_LABELS } from "../utils/roles";

/**
 * Dashboard for the signed-in user's role: role cards (Steps 3-8) plus
 * the role-scoped analytics panel with charts and map (Step 9).
 */
export default function DashboardPage() {
  const { user } = useAuth();
  if (!user) {
    return null;
  }

  return (
    <AppLayout>
      <h1 className="text-3xl font-bold text-slate-900">
        {ROLE_LABELS[user.role]} dashboard
      </h1>
      <p className="mt-2 max-w-2xl text-slate-600">{DASHBOARD_DESCRIPTIONS[user.role]}</p>

      {user.role === "CITIZEN" && <CitizenDashboard />}
      {user.role === "ADMIN" && <AdminDashboard />}
      {user.role === "OFFICER" && <OfficerDashboard />}
      {user.role === "WORKER" && <WorkerDashboard />}

      <AnalyticsPanel role={user.role} />

      <section className="mt-6 rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">
          Signed in as
        </h2>
        <dl className="mt-3 space-y-1 text-slate-800">
          <div className="flex gap-2">
            <dt className="font-medium">Name:</dt>
            <dd>{user.name}</dd>
          </div>
          <div className="flex gap-2">
            <dt className="font-medium">Email:</dt>
            <dd>{user.email}</dd>
          </div>
          <div className="flex gap-2">
            <dt className="font-medium">Role:</dt>
            <dd>{ROLE_LABELS[user.role]}</dd>
          </div>
          {user.department_name && (
            <div className="flex gap-2">
              <dt className="font-medium">Department:</dt>
              <dd>{user.department_name}</dd>
            </div>
          )}
        </dl>
      </section>

      {COMING_SOON_NAV[user.role].length > 0 && (
      <section className="mt-6">
        <h2 className="text-lg font-semibold text-slate-900">Coming in later steps</h2>
        <ul className="mt-3 grid gap-3 sm:grid-cols-2">
          {COMING_SOON_NAV[user.role].map((item) => (
            <li
              key={item.label}
              className="rounded-lg border border-dashed border-slate-300 bg-white p-4 text-slate-600"
            >
              <span className="font-medium text-slate-800">{item.label}</span>
              <span className="ml-2 text-xs uppercase tracking-wide text-slate-500">
                {item.step}
              </span>
            </li>
          ))}
        </ul>
      </section>
      )}
    </AppLayout>
  );
}
