import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { listDepartments } from "../services/admin";
import { getApiErrorMessage } from "../services/api";
import { listEscalations } from "../services/escalations";
import type { Department } from "../types/admin";
import type { Escalation } from "../types/complaints";
import { formatDateTime, formatOverdueHours } from "../utils/format";
import OverdueBadge from "./OverdueBadge";
import Pagination from "./Pagination";
import StatusBadge from "./StatusBadge";

const PAGE_SIZE = 10;

type EscalationFilter = "active" | "resolved" | "all";

interface EscalationListProps {
  heading: string;
  description: string;
  /** Admin only: department column + department filter. */
  showDepartment?: boolean;
  /** Admin only: offer a Resolved view between Active and All. */
  showResolvedFilter?: boolean;
}

const thClass = "px-4 py-3 text-left font-medium text-slate-600";
const tdClass = "px-4 py-3 align-top text-slate-800";

/**
 * SLA escalations (Step 8), shared by the officer page (own department,
 * Active/All) and the admin page (all departments, Active/Resolved/All,
 * department filter). The backend scopes results by role.
 */
export default function EscalationList({
  heading,
  description,
  showDepartment = false,
  showResolvedFilter = false,
}: EscalationListProps) {
  const [filter, setFilter] = useState<EscalationFilter>("active");
  const [departmentId, setDepartmentId] = useState("");
  const [departments, setDepartments] = useState<Department[]>([]);
  const [departmentError, setDepartmentError] = useState<string | null>(null);
  const [items, setItems] = useState<Escalation[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshNonce, setRefreshNonce] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    listEscalations({
      page,
      page_size: PAGE_SIZE,
      active: filter === "all" ? undefined : filter === "active",
      department_id: showDepartment && departmentId ? Number(departmentId) : undefined,
    })
      .then((result) => {
        if (!cancelled) {
          setItems(result.items);
          setTotal(result.total);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(getApiErrorMessage(err, "Could not load escalations. Please try again."));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [page, filter, departmentId, showDepartment, refreshNonce]);

  // Department options for the admin filter. All departments (not just
  // active ones): past escalations can belong to a since-deactivated one.
  useEffect(() => {
    if (!showDepartment) {
      return;
    }
    let cancelled = false;
    listDepartments()
      .then((result) => {
        if (!cancelled) setDepartments(result.items);
      })
      .catch(() => {
        if (!cancelled) {
          setDepartmentError("Could not load departments for the filter.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [showDepartment]);

  const filters: { key: EscalationFilter; label: string }[] = [
    { key: "active", label: "Active" },
    ...(showResolvedFilter ? [{ key: "resolved" as const, label: "Resolved" }] : []),
    { key: "all", label: "All" },
  ];

  const emptyText =
    filter === "active"
      ? showDepartment
        ? "No active escalations. No complaint is currently past its SLA deadline."
        : "No active escalations in your department. Nothing is currently past its SLA deadline."
      : filter === "resolved"
        ? "No resolved escalations match this filter yet."
        : "No escalations match this filter yet.";

  const tabClass = (active: boolean) =>
    `rounded-md px-3 py-1.5 text-sm font-medium ${
      active ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100"
    }`;

  // Complaint, status, [department], category, worker, escalated,
  // overdue by, state.
  const columnCount = showDepartment ? 8 : 7;

  return (
    <div>
      <h1 className="text-3xl font-bold text-slate-900">{heading}</h1>
      <p className="mt-2 max-w-2xl text-slate-600">{description}</p>

      <div className="mt-5 flex flex-col gap-3 sm:flex-row sm:items-center">
        <div
          className="inline-flex gap-1 self-start rounded-lg border border-slate-200 bg-white p-1"
          role="tablist"
          aria-label="Escalation views"
        >
          {filters.map((option) => (
            <button
              key={option.key}
              type="button"
              role="tab"
              aria-selected={filter === option.key}
              className={tabClass(filter === option.key)}
              onClick={() => {
                setFilter(option.key);
                setPage(1);
              }}
            >
              {option.label}
            </button>
          ))}
        </div>
        {showDepartment && (
          <label className="sm:ml-auto">
            <span className="sr-only">Filter by department</span>
            <select
              value={departmentId}
              onChange={(event) => {
                setDepartmentId(event.target.value);
                setPage(1);
              }}
              className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-slate-500 focus:outline-none sm:w-auto"
            >
              <option value="">All departments</option>
              {departments.map((department) => (
                <option key={department.department_id} value={department.department_id}>
                  {department.department_name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {departmentError && (
        <p className="mt-4 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
          {departmentError}
        </p>
      )}

      <div className="mt-5" aria-live="polite">
        {error ? (
          <div className="rounded-lg border border-red-200 bg-red-50 p-5">
            <p className="text-red-700">{error}</p>
            <button
              type="button"
              onClick={() => setRefreshNonce((nonce) => nonce + 1)}
              className="mt-3 rounded-md border border-red-300 bg-white px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-100"
            >
              Try again
            </button>
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
            <table className="min-w-[820px] divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className={thClass}>Complaint</th>
                  <th className={thClass}>Status</th>
                  {showDepartment && <th className={thClass}>Department</th>}
                  <th className={thClass}>Category</th>
                  <th className={thClass}>Worker</th>
                  <th className={thClass}>Escalated</th>
                  <th className={thClass}>Overdue by</th>
                  <th className={thClass}>Escalation</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {loading ? (
                  <tr>
                    <td className={tdClass} colSpan={columnCount}>
                      Loading escalations…
                    </td>
                  </tr>
                ) : items.length === 0 ? (
                  <tr>
                    <td className={`${tdClass} text-slate-600`} colSpan={columnCount}>
                      {emptyText}
                    </td>
                  </tr>
                ) : (
                  items.map((escalation) => (
                    <tr key={escalation.id} className="hover:bg-slate-50">
                      <td className={tdClass}>
                        <Link
                          to={`/complaints/${escalation.complaint_id}`}
                          className="font-semibold text-slate-900 hover:underline"
                        >
                          {escalation.complaint_title}
                        </Link>
                        <span className="mt-0.5 flex flex-wrap items-center gap-1.5">
                          <span className="text-xs font-medium uppercase tracking-wide text-slate-500">
                            {escalation.complaint_reference}
                          </span>
                          {escalation.reopen_count > 0 && (
                            <span className="rounded-full bg-orange-100 px-2 py-0.5 text-xs font-semibold text-orange-800">
                              Reopened x{escalation.reopen_count}
                            </span>
                          )}
                        </span>
                      </td>
                      <td className={tdClass}>
                        <span className="flex flex-wrap items-center gap-1.5">
                          <StatusBadge status={escalation.complaint_status} />
                          {escalation.is_active && <OverdueBadge />}
                        </span>
                      </td>
                      {showDepartment && <td className={tdClass}>{escalation.department_name}</td>}
                      <td className={tdClass}>{escalation.category_name}</td>
                      <td className={tdClass}>
                        {escalation.current_worker_name ?? (
                          <span className="text-slate-500">Unassigned</span>
                        )}
                      </td>
                      <td className={`${tdClass} whitespace-nowrap`}>
                        {formatDateTime(escalation.escalated_at)}
                        <span className="block text-xs text-slate-500">
                          SLA {formatDateTime(escalation.sla_deadline)}
                        </span>
                      </td>
                      <td
                        className={`${tdClass} whitespace-nowrap font-semibold ${
                          escalation.is_active ? "text-red-700" : "text-slate-600"
                        }`}
                      >
                        {formatOverdueHours(escalation.overdue_by_hours)}
                      </td>
                      <td className={tdClass}>
                        {escalation.is_active ? (
                          <span className="inline-block rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-semibold text-red-800">
                            Active
                          </span>
                        ) : (
                          <>
                            <span className="inline-block rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
                              Resolved
                            </span>
                            {escalation.resolved_at && (
                              <span className="mt-1 block whitespace-nowrap text-xs text-slate-500">
                                {formatDateTime(escalation.resolved_at)}
                                {escalation.resolved_by_name
                                  ? ` · ${escalation.resolved_by_name}`
                                  : ""}
                              </span>
                            )}
                          </>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {!loading && !error && (
        <Pagination
          page={page}
          total={total}
          pageSize={PAGE_SIZE}
          onPageChange={setPage}
          itemLabel="escalation"
        />
      )}
    </div>
  );
}
