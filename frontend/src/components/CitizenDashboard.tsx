import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { getApiErrorMessage } from "../services/api";
import { listComplaints } from "../services/complaints";
import {
  ALL_STATUSES,
  STATUS_LABELS,
  type Complaint,
  type ComplaintStatus,
} from "../types/complaints";
import { formatDate } from "../utils/format";
import OverdueBadge from "./OverdueBadge";
import StatusBadge from "./StatusBadge";

type LoadState =
  | { kind: "loading" }
  | {
      kind: "ready";
      counts: Record<ComplaintStatus, number>;
      overdueCount: number;
      latest: Complaint[];
    }
  | { kind: "error"; message: string };

/**
 * Citizen dashboard: accurate counts per status (one total-only query per
 * status, in parallel) plus the latest five complaints.
 */
export default function CitizenDashboard() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });
  const [refreshNonce, setRefreshNonce] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setState({ kind: "loading" });
    const countQueries = Promise.all(
      ALL_STATUSES.map((status) =>
        listComplaints({ page: 1, page_size: 1, status: [status] }).then(
          (result) => [status, result.total] as const,
        ),
      ),
    );
    Promise.all([
      countQueries,
      listComplaints({ page: 1, page_size: 5 }),
      // Overdue count from is_overdue complaints in the citizen's scope.
      listComplaints({ page: 1, page_size: 1, is_overdue: true }),
    ])
      .then(([countEntries, latest, overdue]) => {
        if (cancelled) return;
        const counts = Object.fromEntries(countEntries) as Record<ComplaintStatus, number>;
        setState({
          kind: "ready",
          counts,
          overdueCount: overdue.total,
          latest: latest.items,
        });
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setState({
            kind: "error",
            message: getApiErrorMessage(err, "Could not load your complaints."),
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [refreshNonce]);

  return (
    <div className="mt-6">
      <div className="flex flex-wrap gap-3">
        <Link
          to="/citizen/report"
          className="rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700"
        >
          Report a complaint
        </Link>
        <Link
          to="/citizen/complaints"
          className="rounded-md border border-slate-300 bg-white px-4 py-2 font-medium text-slate-700 hover:bg-slate-100"
        >
          My complaints
        </Link>
      </div>

      {state.kind === "loading" && <p className="mt-6 text-slate-600">Loading your complaints…</p>}

      {state.kind === "error" && (
        <div className="mt-6 rounded-lg border border-red-200 bg-red-50 p-5">
          <p className="text-red-700">{state.message}</p>
          <button
            type="button"
            onClick={() => setRefreshNonce((nonce) => nonce + 1)}
            className="mt-3 rounded-md border border-red-300 bg-white px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-100"
          >
            Try again
          </button>
        </div>
      )}

      {state.kind === "ready" && (
        <>
          {state.overdueCount > 0 && (
            <Link
              to="/citizen/complaints?overdue=true"
              className="mt-6 flex flex-wrap items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-900 hover:border-red-400"
            >
              <OverdueBadge />
              <span className="font-semibold">
                {state.overdueCount} {state.overdueCount === 1 ? "complaint is" : "complaints are"}{" "}
                past the SLA deadline.
              </span>
              <span>View overdue complaints.</span>
            </Link>
          )}

          {state.counts.RESOLVED > 0 && (
            <Link
              to="/citizen/complaints?status=RESOLVED"
              className="mt-6 block rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900 hover:border-emerald-400"
            >
              <span className="font-semibold">
                {state.counts.RESOLVED}{" "}
                {state.counts.RESOLVED === 1 ? "complaint is" : "complaints are"} resolved and
                awaiting your verification.
              </span>{" "}
              Open {state.counts.RESOLVED === 1 ? "it" : "one"} to verify the fix or reopen it.
            </Link>
          )}

          <section className="mt-6" aria-label="Complaint counts by status">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {ALL_STATUSES.map((status) => (
                <Link
                  key={status}
                  to={`/citizen/complaints?status=${status}`}
                  className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm hover:border-slate-400"
                >
                  <p className="text-2xl font-bold text-slate-900">{state.counts[status]}</p>
                  <p className="mt-1">
                    <StatusBadge status={status} />
                  </p>
                  <span className="sr-only">View {STATUS_LABELS[status]} complaints</span>
                </Link>
              ))}
            </div>
          </section>

          <section className="mt-8">
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-lg font-semibold text-slate-900">Latest complaints</h2>
              <Link
                to="/citizen/complaints"
                className="text-sm font-medium text-slate-600 hover:underline"
              >
                View all
              </Link>
            </div>
            {state.latest.length === 0 ? (
              <p className="mt-3 rounded-lg border border-dashed border-slate-300 bg-white p-5 text-slate-600">
                You have not reported any complaints yet. Use “Report a complaint” to get started.
              </p>
            ) : (
              <ul className="mt-3 divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white shadow-sm">
                {state.latest.map((complaint) => (
                  <li key={complaint.complaint_id}>
                    <Link
                      to={`/complaints/${complaint.complaint_id}`}
                      className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 hover:bg-slate-50"
                    >
                      <span className="min-w-0">
                        <span className="block truncate font-medium text-slate-900">
                          {complaint.title}
                        </span>
                        <span className="block text-xs uppercase tracking-wide text-slate-500">
                          {complaint.reference} · {complaint.category_name} ·{" "}
                          {formatDate(complaint.created_at)}
                          {complaint.status === "RESOLVED" ? " · awaiting your verification" : ""}
                        </span>
                      </span>
                      <span className="flex flex-wrap items-center gap-1.5">
                        {complaint.is_overdue && <OverdueBadge />}
                        {complaint.reopen_count > 0 && (
                          <span className="rounded-full bg-orange-100 px-2.5 py-0.5 text-xs font-semibold text-orange-800">
                            Reopened x{complaint.reopen_count}
                          </span>
                        )}
                        <StatusBadge status={complaint.status} />
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </div>
  );
}
