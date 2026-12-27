import { useEffect, useState } from "react";

import { fetchHealth, type HealthResponse } from "../services/api";

type HealthState =
  | { kind: "loading" }
  | { kind: "ok"; health: HealthResponse }
  | { kind: "error"; message: string };

export default function HomePage() {
  const [state, setState] = useState<HealthState>({ kind: "loading" });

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
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col items-start justify-center gap-6 px-6">
      <div>
        <h1 className="text-4xl font-bold text-slate-900">CivicTrack</h1>
        <p className="mt-2 text-slate-600">
          Smart public infrastructure complaint and resolution management.
        </p>
      </div>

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

      <p className="text-sm text-slate-500">
        Step 1 skeleton: authentication, complaint reporting, and dashboards arrive in later steps.
      </p>
    </main>
  );
}
