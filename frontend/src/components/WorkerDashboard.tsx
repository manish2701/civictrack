import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { getApiErrorMessage } from "../services/api";
import { listComplaints } from "../services/complaints";
import type { ComplaintStatus } from "../types/complaints";

interface TaskCounts {
  assigned: number;
  inProgress: number;
  completed: number;
  overdue: number;
}

async function totalFor(params: {
  status?: ComplaintStatus[];
  is_overdue?: boolean;
}): Promise<number> {
  const result = await listComplaints({
    ...params,
    current_only: true,
    page: 1,
    page_size: 1,
  });
  return result.total;
}

/** Worker dashboard task counts (Step 5), current assignments only. */
export default function WorkerDashboard() {
  const [counts, setCounts] = useState<TaskCounts | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      totalFor({ status: ["ASSIGNED"] }),
      totalFor({ status: ["IN_PROGRESS"] }),
      totalFor({ status: ["RESOLVED", "VERIFIED", "CLOSED"] }),
      totalFor({ is_overdue: true }),
    ])
      .then(([assigned, inProgress, completed, overdue]) => {
        if (!cancelled) setCounts({ assigned, inProgress, completed, overdue });
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(getApiErrorMessage(err, "Could not load task counts."));
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const cards = [
    {
      label: "Assigned",
      hint: "Waiting for you to start",
      value: counts?.assigned,
      to: "/worker/complaints?tab=assigned",
      alert: false,
    },
    {
      label: "In progress",
      hint: "Work under way",
      value: counts?.inProgress,
      to: "/worker/complaints?tab=in-progress",
      alert: false,
    },
    {
      label: "Completed",
      hint: "Resolved, verified or closed",
      value: counts?.completed,
      to: "/worker/complaints?tab=completed",
      alert: false,
    },
    {
      label: "Overdue",
      hint: "Past the SLA deadline",
      value: counts?.overdue,
      // ?overdue=true lists every overdue current task, across tabs.
      to: "/worker/complaints?overdue=true",
      alert: (counts?.overdue ?? 0) > 0,
    },
  ];

  return (
    <section className="mt-6">
      {error && (
        <p className="rounded-md bg-red-50 px-4 py-3 text-red-700" role="alert">
          {error}
        </p>
      )}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {cards.map((card) => (
          <Link
            key={card.label}
            to={card.to}
            className={`rounded-lg border p-4 shadow-sm ${
              card.alert
                ? "border-red-300 bg-red-50 hover:border-red-400"
                : "border-slate-200 bg-white hover:border-slate-400"
            }`}
          >
            <p className="text-sm font-medium text-slate-500">{card.label}</p>
            <p
              className={`mt-1 text-3xl font-bold ${
                card.alert ? "text-red-700" : "text-slate-900"
              }`}
            >
              {card.value ?? "…"}
            </p>
            <p className="mt-1 text-sm text-slate-600">{card.hint}</p>
          </Link>
        ))}
      </div>
    </section>
  );
}
