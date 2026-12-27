import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../context/auth-context";
import { fetchPublicStats } from "../services/analytics";
import { fetchHealth, type HealthResponse } from "../services/api";
import type { PublicStats } from "../types/analytics";
import { formatOverdueHours } from "../utils/format";
import { dashboardPathForRole } from "../utils/roles";

type HealthState =
  | { kind: "loading" }
  | { kind: "ok"; health: HealthResponse }
  | { kind: "error"; message: string };

export default function HomePage() {
  const { user, loading } = useAuth();
  const [state, setState] = useState<HealthState>({ kind: "loading" });
  const [stats, setStats] = useState<PublicStats | null>(null);
  const [statsError, setStatsError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetchHealth()
      .then((health) => {
        if (!cancelled) {
          setState({ kind: "ok", health });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setState({
            kind: "error",
            message:
              "Could not reach the backend. Is it running on the configured VITE_API_URL, " +
              "and is the database up (docker compose up -d)?",
          });
        }
      });
    fetchPublicStats()
      .then((result) => {
        if (!cancelled) setStats(result);
      })
      .catch(() => {
        if (!cancelled) setStatsError(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col items-start justify-center gap-6 px-6 py-10">
      <div>
        <h1 className="text-4xl font-bold text-slate-900">CivicTrack</h1>
        <p className="mt-2 text-slate-600">
          Smart public infrastructure complaint and resolution management.
          Citizens report problems with a map location and photographs;
          departments route, assign, resolve, and verify them.
        </p>
      </div>

      {!loading && (
        <div className="flex flex-wrap gap-3">
          {user ? (
            <>
              {user.role === "CITIZEN" && (
                <Link
                  to="/citizen/report"
                  className="rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700"
                >
                  Report a complaint
                </Link>
              )}
              <Link
                to={dashboardPathForRole(user.role)}
                className={
                  user.role === "CITIZEN"
                    ? "rounded-md border border-slate-300 px-4 py-2 font-medium text-slate-800 hover:bg-slate-100"
                    : "rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700"
                }
              >
                Go to my dashboard
              </Link>
            </>
          ) : (
            <>
              <Link
                to="/login"
                className="rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700"
              >
                Log in
              </Link>
              <Link
                to="/register"
                className="rounded-md border border-slate-300 px-4 py-2 font-medium text-slate-800 hover:bg-slate-100"
              >
                Create a citizen account
              </Link>
            </>
          )}
        </div>
      )}

      <section
        aria-live="polite"
        className="w-full rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
      >
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">
          Backend status
        </h2>
        {state.kind === "loading" && <p className="mt-3 text-slate-700">Checking…</p>}
        {state.kind === "ok" && (
          <dl className="mt-3 space-y-1 text-slate-800">
            <div className="flex gap-2">
              <dt className="font-medium">API:</dt>
              <dd>{state.health.status}</dd>
            </div>
            <div className="flex gap-2">
              <dt className="font-medium">Database:</dt>
              <dd>{state.health.database}</dd>
            </div>
          </dl>
        )}
        {state.kind === "error" && <p className="mt-3 text-red-700">{state.message}</p>}
      </section>

      <section
        aria-label="Public statistics"
        className="w-full rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
      >
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">
          CivicTrack in numbers
        </h2>
        {stats === null && !statsError && (
          <p className="mt-3 text-slate-700">Loading statistics…</p>
        )}
        {statsError && (
          <p className="mt-3 text-slate-600">
            Statistics are unavailable right now. Log in to see your dashboard.
          </p>
        )}
        {stats !== null && (
          <>
            <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div>
                <dt className="text-sm text-slate-500">Complaints reported</dt>
                <dd className="text-2xl font-bold text-slate-900">{stats.total_complaints}</dd>
              </div>
              <div>
                <dt className="text-sm text-slate-500">Resolved or closed</dt>
                <dd className="text-2xl font-bold text-slate-900">{stats.resolved_or_closed}</dd>
              </div>
              <div>
                <dt className="text-sm text-slate-500">Currently open</dt>
                <dd className="text-2xl font-bold text-slate-900">{stats.open_complaints}</dd>
              </div>
              <div>
                <dt className="text-sm text-slate-500">Avg. resolution</dt>
                <dd className="text-2xl font-bold text-slate-900">
                  {stats.average_resolution_hours === null
                    ? "–"
                    : formatOverdueHours(stats.average_resolution_hours)}
                </dd>
              </div>
            </dl>
            {stats.average_rating !== null && (
              <p className="mt-3 text-sm text-slate-600">
                Citizens rate resolutions {stats.average_rating} / 5 on average (
                {stats.feedback_count} {stats.feedback_count === 1 ? "rating" : "ratings"}).
              </p>
            )}
            {stats.by_category.some((row) => row.count > 0) && (
              <ul className="mt-3 space-y-1 text-sm text-slate-700">
                {stats.by_category
                  .filter((row) => row.count > 0)
                  .map((row) => (
                    <li key={row.category_name} className="flex justify-between gap-3">
                      <span>{row.category_name}</span>
                      <span className="font-medium">{row.count}</span>
                    </li>
                  ))}
              </ul>
            )}
            <p className="mt-3 text-xs text-slate-500">
              Aggregate numbers only — no personal data is shown publicly.
            </p>
          </>
        )}
      </section>
    </main>
  );
}
