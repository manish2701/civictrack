import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { getApiErrorMessage } from "../services/api";
import { listDepartments } from "../services/admin";
import { listComplaints, routeDepartment } from "../services/complaints";
import {
  ALL_STATUSES,
  STATUS_LABELS,
  type Complaint,
  type ComplaintStatus,
  type DepartmentOption,
} from "../types/complaints";
import { formatDate, formatDateTime } from "../utils/format";
import OverdueBadge from "./OverdueBadge";
import Pagination from "./Pagination";
import StatusBadge from "./StatusBadge";

const PAGE_SIZE = 10;

interface ComplaintListProps {
  heading: string;
  description?: string;
  emptyMessage: string;
  /** Admin only: show All / Review queue tabs and per-row routing controls. */
  enableReviewQueue?: boolean;
  /** Officer only: Incoming / Active / Reopened / All queue tabs (Step 4). */
  enableOfficerQueues?: boolean;
  /** Worker only: Assigned / In progress / Completed tabs, current_only (Step 5). */
  enableWorkerTasks?: boolean;
  /**
   * Show the latest reopen reason on reopened rows (Step 6). With officer
   * queues it appears in the Reopened queue only, to avoid cluttering the
   * other queues; the "Reopened xN" badge shows everywhere regardless.
   */
  showReopenReason?: boolean;
}

type OfficerQueue = "incoming" | "active" | "reopened" | "all";

const OFFICER_QUEUES: { key: OfficerQueue; label: string; statuses?: ComplaintStatus[] }[] = [
  { key: "incoming", label: "Incoming", statuses: ["SUBMITTED"] },
  { key: "active", label: "Active", statuses: ["ASSIGNED", "IN_PROGRESS"] },
  { key: "reopened", label: "Reopened", statuses: ["REOPENED"] },
  { key: "all", label: "All department" },
];

type WorkerTab = "assigned" | "in-progress" | "completed";

const WORKER_TABS: { key: WorkerTab; label: string; statuses: ComplaintStatus[] }[] = [
  { key: "assigned", label: "Assigned", statuses: ["ASSIGNED"] },
  { key: "in-progress", label: "In progress", statuses: ["IN_PROGRESS"] },
  { key: "completed", label: "Completed", statuses: ["RESOLVED", "VERIFIED", "CLOSED"] },
];

function isStatus(value: string | null): value is ComplaintStatus {
  return value !== null && (ALL_STATUSES as string[]).includes(value);
}

/**
 * Shared complaint list (citizen "My complaints", admin all/review queue,
 * officer department complaints, worker tasks). The backend scopes results
 * by role; worker tabs additionally pass current_only.
 */
export default function ComplaintList({
  heading,
  description,
  emptyMessage,
  enableReviewQueue = false,
  enableOfficerQueues = false,
  enableWorkerTasks = false,
  showReopenReason = false,
}: ComplaintListProps) {
  const [searchParams, setSearchParams] = useSearchParams();
  const reviewQueue = enableReviewQueue && searchParams.get("tab") === "review";
  const queueParam = searchParams.get("queue");
  const officerQueue: OfficerQueue =
    enableOfficerQueues &&
    (queueParam === "active" || queueParam === "reopened" || queueParam === "all")
      ? queueParam
      : "incoming";
  const queueStatuses = OFFICER_QUEUES.find((q) => q.key === officerQueue)?.statuses;
  const tabParam = searchParams.get("tab");
  const workerTab: WorkerTab =
    enableWorkerTasks && (tabParam === "in-progress" || tabParam === "completed")
      ? tabParam
      : "assigned";
  const workerStatuses = WORKER_TABS.find((t) => t.key === workerTab)?.statuses;
  const tabStatuses = enableOfficerQueues ? queueStatuses : workerStatuses;
  // Dashboard overdue cards link here with ?overdue=true (Step 8); the
  // list then shows every overdue complaint in scope, across queue tabs.
  const overdueOnly = searchParams.get("overdue") === "true";

  const [items, setItems] = useState<Complaint[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<ComplaintStatus | "">(() => {
    const initial = searchParams.get("status");
    return isStatus(initial) ? initial : "";
  });
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");

  // Admin routing state.
  const [departments, setDepartments] = useState<DepartmentOption[]>([]);
  const [routeChoice, setRouteChoice] = useState<Record<number, string>>({});
  const [routingId, setRoutingId] = useState<number | null>(null);
  const [routeMessage, setRouteMessage] = useState<string | null>(null);
  const [routeError, setRouteError] = useState<string | null>(null);
  const [refreshNonce, setRefreshNonce] = useState(0);

  // Debounce the search box.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setSearch(searchInput.trim());
      setPage(1);
    }, 400);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    listComplaints({
      page,
      page_size: PAGE_SIZE,
      status:
        (enableOfficerQueues || enableWorkerTasks) && !overdueOnly
          ? tabStatuses
          : statusFilter
            ? [statusFilter]
            : undefined,
      is_overdue: overdueOnly || undefined,
      search: search || undefined,
      unrouted: reviewQueue || undefined,
      current_only: enableWorkerTasks || undefined,
    })
      .then((result) => {
        if (!cancelled) {
          setItems(result.items);
          setTotal(result.total);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(getApiErrorMessage(err, "Could not load complaints. Please try again."));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [
    page,
    statusFilter,
    search,
    reviewQueue,
    refreshNonce,
    enableOfficerQueues,
    enableWorkerTasks,
    tabStatuses,
    overdueOnly,
  ]);

  // Department options for routing come from the departments endpoint
  // (Step 7); only active departments can receive routed complaints.
  useEffect(() => {
    if (!enableReviewQueue) {
      return;
    }
    let cancelled = false;
    listDepartments({ is_active: true })
      .then((result) => {
        if (!cancelled) {
          setDepartments(result.items);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setRouteError("Could not load departments for routing.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [enableReviewQueue]);

  const switchTab = useCallback(
    (tab: "all" | "review") => {
      setPage(1);
      setRouteMessage(null);
      setRouteError(null);
      setSearchParams(tab === "review" ? { tab: "review" } : {}, { replace: true });
    },
    [setSearchParams],
  );

  const handleRoute = async (complaint: Complaint) => {
    const departmentId = Number(routeChoice[complaint.complaint_id]);
    if (!departmentId) {
      setRouteError(`Choose a department for ${complaint.reference} first.`);
      return;
    }
    setRoutingId(complaint.complaint_id);
    setRouteError(null);
    setRouteMessage(null);
    try {
      const updated = await routeDepartment(complaint.complaint_id, departmentId);
      setRouteMessage(
        `${updated.reference} routed to ${updated.department_name ?? "the selected department"}.`,
      );
      // If this was the last row on a later page, step back a page.
      if (items.length === 1 && page > 1) {
        setPage(page - 1);
      }
      setRefreshNonce((nonce) => nonce + 1);
    } catch (err) {
      setRouteError(getApiErrorMessage(err, "Could not route this complaint."));
    } finally {
      setRoutingId(null);
    }
  };

  const switchQueue = useCallback(
    (queue: OfficerQueue) => {
      setPage(1);
      setSearchParams(queue === "incoming" ? {} : { queue }, { replace: true });
    },
    [setSearchParams],
  );

  const switchWorkerTab = useCallback(
    (tab: WorkerTab) => {
      setPage(1);
      setSearchParams(tab === "assigned" ? {} : { tab }, { replace: true });
    },
    [setSearchParams],
  );

  const emptyText = overdueOnly
    ? "No overdue complaints. Nothing in scope is past its SLA deadline."
    : reviewQueue
      ? "No unrouted complaints. Every complaint has a department."
      : search || statusFilter
        ? "No complaints match your search or filter."
        : enableOfficerQueues
          ? officerQueue === "incoming"
            ? "No incoming complaints waiting for assignment."
            : officerQueue === "active"
              ? "No assigned or in-progress complaints."
              : officerQueue === "reopened"
                ? "No reopened complaints."
                : emptyMessage
          : enableWorkerTasks
            ? workerTab === "assigned"
              ? "No assigned tasks waiting for you to start."
              : workerTab === "in-progress"
                ? "No tasks in progress."
                : "No completed tasks yet."
            : emptyMessage;

  const tabClass = (active: boolean) =>
    `rounded-md px-3 py-1.5 text-sm font-medium ${
      active ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100"
    }`;

  return (
    <div>
      <h1 className="text-3xl font-bold text-slate-900">{heading}</h1>
      {description && <p className="mt-2 max-w-2xl text-slate-600">{description}</p>}

      {enableReviewQueue && (
        <div
          className="mt-5 flex w-fit max-w-full flex-wrap gap-1 rounded-lg border border-slate-200 bg-white p-1"
          role="tablist"
          aria-label="Complaint views"
        >
          <button
            type="button"
            role="tab"
            aria-selected={!reviewQueue}
            className={tabClass(!reviewQueue)}
            onClick={() => switchTab("all")}
          >
            All complaints
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={reviewQueue}
            className={tabClass(reviewQueue)}
            onClick={() => switchTab("review")}
          >
            Review queue (unrouted)
          </button>
        </div>
      )}

      {enableOfficerQueues && (
        <div
          className="mt-5 flex flex-wrap gap-1 rounded-lg border border-slate-200 bg-white p-1"
          role="tablist"
          aria-label="Officer queues"
        >
          {OFFICER_QUEUES.map((queue) => (
            <button
              key={queue.key}
              type="button"
              role="tab"
              aria-selected={officerQueue === queue.key}
              className={tabClass(officerQueue === queue.key)}
              onClick={() => switchQueue(queue.key)}
            >
              {queue.label}
            </button>
          ))}
        </div>
      )}

      {enableWorkerTasks && (
        <div
          className="mt-5 flex flex-wrap gap-1 rounded-lg border border-slate-200 bg-white p-1"
          role="tablist"
          aria-label="My tasks"
        >
          {WORKER_TABS.map((tab) => (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={workerTab === tab.key}
              className={tabClass(workerTab === tab.key)}
              onClick={() => switchWorkerTab(tab.key)}
            >
              {tab.label}
            </button>
          ))}
        </div>
      )}

      <div className="mt-5 flex flex-col gap-3 sm:flex-row">
        <label className="flex-1">
          <span className="sr-only">Search by title or reference</span>
          <input
            type="search"
            value={searchInput}
            onChange={(event) => setSearchInput(event.target.value)}
            placeholder="Search by title or reference…"
            className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none"
          />
        </label>
        {!enableOfficerQueues && !enableWorkerTasks && (
          <label>
            <span className="sr-only">Filter by status</span>
            <select
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value as ComplaintStatus | "");
                setPage(1);
              }}
              className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-slate-500 focus:outline-none sm:w-auto"
            >
              <option value="">All statuses</option>
              {ALL_STATUSES.map((status) => (
                <option key={status} value={status}>
                  {STATUS_LABELS[status]}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {overdueOnly && (
        <p
          className="mt-4 flex flex-wrap items-center gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
          role="status"
        >
          <OverdueBadge />
          <span className="font-medium">Showing overdue complaints only</span>
          <span>— past their SLA deadline.</span>
          <button
            type="button"
            onClick={() => {
              const next = new URLSearchParams(searchParams);
              next.delete("overdue");
              setPage(1);
              setSearchParams(next, { replace: true });
            }}
            className="ml-auto font-medium underline hover:text-red-950"
          >
            Clear filter
          </button>
        </p>
      )}

      {routeMessage && (
        <p
          className="mt-4 rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
          role="status"
        >
          {routeMessage}
        </p>
      )}
      {routeError && (
        <p className="mt-4 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
          {routeError}
        </p>
      )}

      <div className="mt-5" aria-live="polite">
        {loading ? (
          <p className="rounded-lg border border-slate-200 bg-white p-5 text-slate-600">
            Loading complaints…
          </p>
        ) : error ? (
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
        ) : items.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-300 bg-white p-5 text-slate-600">
            {emptyText}
          </p>
        ) : (
          <ul className="space-y-3">
            {items.map((complaint) => (
              <li
                key={complaint.complaint_id}
                className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <Link
                      to={`/complaints/${complaint.complaint_id}`}
                      className="font-semibold text-slate-900 hover:underline"
                    >
                      {complaint.title}
                    </Link>
                    <p className="mt-0.5 text-xs font-medium uppercase tracking-wide text-slate-500">
                      {complaint.reference} · {complaint.category_name}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {complaint.is_overdue && <OverdueBadge />}
                    {complaint.linked_to && (
                      <span className="rounded-full bg-purple-100 px-2.5 py-0.5 text-xs font-semibold text-purple-800">
                        Linked to {complaint.linked_to.reference}
                      </span>
                    )}
                    {complaint.linked_reports_count > 0 && (
                      <span className="rounded-full bg-purple-100 px-2.5 py-0.5 text-xs font-semibold text-purple-800">
                        {complaint.linked_reports_count} linked{" "}
                        {complaint.linked_reports_count === 1 ? "report" : "reports"}
                      </span>
                    )}
                    {complaint.reopen_count > 0 && (
                      <span className="rounded-full bg-orange-100 px-2.5 py-0.5 text-xs font-semibold text-orange-800">
                        Reopened x{complaint.reopen_count}
                      </span>
                    )}
                    <StatusBadge status={complaint.status} />
                  </div>
                </div>
                <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-sm text-slate-600 sm:grid-cols-4">
                  <div>
                    <dt className="text-xs uppercase tracking-wide text-slate-400">Department</dt>
                    <dd className="text-slate-800">
                      {complaint.department_name ?? "Awaiting routing"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs uppercase tracking-wide text-slate-400">Reported</dt>
                    <dd className="text-slate-800">{formatDate(complaint.created_at)}</dd>
                  </div>
                  <div>
                    <dt className="text-xs uppercase tracking-wide text-slate-400">SLA deadline</dt>
                    <dd
                      className={
                        complaint.is_overdue ? "font-medium text-red-700" : "text-slate-800"
                      }
                    >
                      {formatDateTime(complaint.sla_deadline)}
                    </dd>
                  </div>
                  {complaint.current_assignment && (
                    <div>
                      <dt className="text-xs uppercase tracking-wide text-slate-400">
                        Assigned to
                      </dt>
                      <dd className="text-slate-800">{complaint.current_assignment.worker_name}</dd>
                    </div>
                  )}
                  {complaint.address_landmark && (
                    <div>
                      <dt className="text-xs uppercase tracking-wide text-slate-400">Landmark</dt>
                      <dd className="truncate text-slate-800">{complaint.address_landmark}</dd>
                    </div>
                  )}
                </dl>

                {showReopenReason &&
                  (!enableOfficerQueues || officerQueue === "reopened") &&
                  complaint.status === "REOPENED" &&
                  complaint.latest_reopen_reason && (
                    <p
                      className="mt-3 truncate rounded-md bg-orange-50 px-3 py-2 text-sm text-orange-900"
                      title={complaint.latest_reopen_reason}
                    >
                      <span className="font-medium">Reopen reason:</span>{" "}
                      {complaint.latest_reopen_reason}
                    </p>
                  )}

                {reviewQueue && (
                  <div className="mt-3 flex flex-col gap-2 border-t border-slate-100 pt-3 sm:flex-row sm:items-center">
                    <label className="flex-1">
                      <span className="sr-only">Department for {complaint.reference}</span>
                      <select
                        value={routeChoice[complaint.complaint_id] ?? ""}
                        onChange={(event) =>
                          setRouteChoice((prev) => ({
                            ...prev,
                            [complaint.complaint_id]: event.target.value,
                          }))
                        }
                        className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-slate-500 focus:outline-none"
                      >
                        <option value="">Select department…</option>
                        {departments.map((department) => (
                          <option key={department.department_id} value={department.department_id}>
                            {department.department_name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <button
                      type="button"
                      disabled={routingId === complaint.complaint_id}
                      onClick={() => void handleRoute(complaint)}
                      className="rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700 disabled:opacity-50"
                    >
                      {routingId === complaint.complaint_id ? "Routing…" : "Route"}
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {!loading && !error && (
        <Pagination page={page} total={total} pageSize={PAGE_SIZE} onPageChange={setPage} />
      )}
    </div>
  );
}
