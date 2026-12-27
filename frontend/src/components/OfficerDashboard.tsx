import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { getApiErrorMessage } from "../services/api";
import { listComplaints } from "../services/complaints";
import type { ComplaintStatus } from "../types/complaints";

interface QueueCounts {
  incoming: number;
  active: number;
  reopened: number;
  overdue: number;
}

async function totalFor(params: {
  status?: ComplaintStatus[];
  is_overdue?: boolean;
}): Promise<number> {
  const result = await listComplaints({ ...params, page: 1, page_size: 1 });
  return result.total;
}

/** Officer dashboard queue counts (Step 4), from the scoped list API. */
export default function OfficerDashboard() {
  const [counts, setCounts] = useState<QueueCounts | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      totalFor({ status: ["SUBMITTED"] }),
      totalFor({ status: ["ASSIGNED", "IN_PROGRESS"] }),
      totalFor({ status: ["REOPENED"] }),
      totalFor({ is_overdue: true }),
    ])
      .then(([incoming, active, reopened, overdue]) => {
        if (!cancelled) setCounts({ incoming, active, reopened, overdue });
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(getApiErrorMessage(err, "Could not load queue counts."));
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const cards = [
    {
      label: "Incoming",
      hint: "Waiting for assignment",
      value: counts?.incoming,
      to: "/officer/complaints",
      alert: false,
    },
    {
      label: "Active",
      hint: "Assigned or in progress",
      value: counts?.active,
      to: "/officer/complaints?queue=active",
      alert: false,
    },
    {
      label: "Reopened",
      hint: "Citizen reopened after resolution",
      value: counts?.reopened,
      to: "/officer/complaints?queue=reopened",
      alert: false,
    },
    {
      label: "Overdue",
      hint: "Past the SLA deadline — view escalations",
      value: counts?.overdue,
      to: "/officer/escalations",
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
