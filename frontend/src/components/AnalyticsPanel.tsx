import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { MapContainer, Marker, Popup, TileLayer } from "react-leaflet";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { getApiErrorMessage } from "../services/api";
import {
  fetchAnalyticsSummary,
  fetchByCategory,
  fetchByDepartment,
  fetchMapPoints,
  fetchTrend,
  fetchWorkerPerformance,
} from "../services/analytics";
import type {
  AnalyticsSummary,
  CategoryCount,
  DepartmentCount,
  MapPoint,
  TrendDay,
  WorkerPerformance,
} from "../types/analytics";
import type { UserRole } from "../types/auth";
import { STATUS_LABELS } from "../types/complaints";
import { formatOverdueHours } from "../utils/format";
import { MAP_CENTER, MAP_ZOOM, OSM_ATTRIBUTION, OSM_TILE_URL, statusIcon } from "../utils/map";
import StatusBadge from "./StatusBadge";

const STATUS_COLOURS: Record<string, string> = {
  SUBMITTED: "#2563eb",
  ASSIGNED: "#4f46e5",
  IN_PROGRESS: "#d97706",
  RESOLVED: "#059669",
  VERIFIED: "#0d9488",
  CLOSED: "#64748b",
  REOPENED: "#ea580c",
  REJECTED: "#dc2626",
};

interface PanelData {
  summary: AnalyticsSummary;
  categories: CategoryCount[];
  trend: TrendDay[];
  departments: DepartmentCount[] | null;
  workers: WorkerPerformance[] | null;
  mapPoints: MapPoint[] | null;
}

type LoadState =
  | { kind: "loading" }
  | { kind: "ready"; data: PanelData }
  | { kind: "error"; message: string };

function StatCard({
  label,
  value,
  hint,
  alert = false,
}: {
  label: string;
  value: string;
  hint: string;
  alert?: boolean;
}) {
  return (
    <div
      className={`rounded-lg border p-4 shadow-sm ${
        alert ? "border-red-300 bg-red-50" : "border-slate-200 bg-white"
      }`}
    >
      <p className="text-sm font-medium text-slate-500">{label}</p>
      <p className={`mt-1 text-3xl font-bold ${alert ? "text-red-700" : "text-slate-900"}`}>
        {value}
      </p>
      <p className="mt-1 text-sm text-slate-600">{hint}</p>
    </div>
  );
}

function ChartCard({
  title,
  empty,
  children,
}: {
  title: string;
  empty: boolean;
  children: ReactNode;
}) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <h3 className="font-semibold text-slate-900">{title}</h3>
      {empty ? (
        <p className="mt-4 rounded-md border border-dashed border-slate-300 p-4 text-sm text-slate-600">
          No data yet for this chart.
        </p>
      ) : (
        <div className="mt-3 h-64 w-full">{children}</div>
      )}
    </section>
  );
}

function shortDate(isoDate: string): string {
  const date = new Date(`${isoDate}T00:00:00Z`);
  return Number.isNaN(date.getTime())
    ? isoDate
    : date.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
}

/**
 * Role-scoped analytics (Step 9): stat cards, status/category/department
 * charts, 30-day submitted-vs-resolved trend, and (officer/admin) worker
 * performance + complaint map. Scoping is enforced by the backend; this
 * panel only requests the officer/admin endpoints for those roles.
 */
export default function AnalyticsPanel({ role }: { role: UserRole }) {
  const [state, setState] = useState<LoadState>({ kind: "loading" });
  const [refreshNonce, setRefreshNonce] = useState(0);
  const staff = role === "OFFICER" || role === "ADMIN";

  useEffect(() => {
    let cancelled = false;
    setState({ kind: "loading" });
    Promise.all([
      fetchAnalyticsSummary(30),
      fetchByCategory(),
      fetchTrend(30),
      staff ? fetchByDepartment() : Promise.resolve(null),
      staff ? fetchWorkerPerformance() : Promise.resolve(null),
      staff ? fetchMapPoints(500) : Promise.resolve(null),
    ])
      .then(([summary, categories, trend, departments, workers, mapPoints]) => {
        if (!cancelled) {
          setState({
            kind: "ready",
            data: { summary, categories, trend, departments, workers, mapPoints },
          });
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setState({
            kind: "error",
            message: getApiErrorMessage(err, "Could not load analytics."),
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [staff, refreshNonce]);

  if (state.kind === "loading") {
    return (
      <section className="mt-8" aria-label="Analytics">
        <h2 className="text-lg font-semibold text-slate-900">Analytics</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4" aria-hidden="true">
          {[0, 1, 2, 3].map((index) => (
            <div key={index} className="h-28 animate-pulse rounded-lg bg-slate-200/70" />
          ))}
        </div>
        <p className="mt-3 text-sm text-slate-600">Loading analytics…</p>
      </section>
    );
  }

  if (state.kind === "error") {
    return (
      <section className="mt-8" aria-label="Analytics">
        <h2 className="text-lg font-semibold text-slate-900">Analytics</h2>
        <div className="mt-3 rounded-lg border border-red-200 bg-red-50 p-5">
          <p className="text-red-700">{state.message}</p>
          <button
            type="button"
            onClick={() => setRefreshNonce((nonce) => nonce + 1)}
            className="mt-3 rounded-md border border-red-300 bg-white px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-100"
          >
            Try again
          </button>
        </div>
      </section>
    );
  }

  const { summary, categories, trend, departments, workers, mapPoints } = state.data;
  const statusData = summary.by_status.map((row) => ({
    status: row.status,
    label: STATUS_LABELS[row.status],
    count: row.count,
  }));
  const categoryData = categories.map((row) => ({
    label: row.category_name,
    count: row.count,
    overdue: row.overdue_count,
  }));
  const departmentData = (departments ?? []).map((row) => ({
    label: row.department_name,
    count: row.count,
    overdue: row.overdue_count,
  }));
  const trendData = trend.map((row) => ({
    label: shortDate(row.date),
    submitted: row.submitted,
    resolved: row.resolved,
  }));
  const mapCenter: [number, number] =
    mapPoints && mapPoints.length > 0
      ? [mapPoints[0].latitude, mapPoints[0].longitude]
      : MAP_CENTER;

  return (
    <section className="mt-8" aria-label="Analytics">
      <h2 className="text-lg font-semibold text-slate-900">Analytics</h2>
      <p className="mt-1 text-sm text-slate-600">
        {role === "ADMIN" && "System-wide numbers across all departments."}
        {role === "OFFICER" && "Numbers for your department only."}
        {role === "CITIZEN" && "Numbers for your own complaints only."}
        {role === "WORKER" && "Numbers for tasks currently assigned to you."}{" "}
        Resolution time covers complaints first resolved in the last {summary.period_days} days.
      </p>

      <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Total complaints" value={String(summary.total)} hint="In your scope" />
        <StatCard label="Open" value={String(summary.open_count)} hint="Submitted to reopened" />
        <StatCard
          label="Overdue"
          value={String(summary.overdue_count)}
          hint={`${summary.escalated_count} actively escalated`}
          alert={summary.overdue_count > 0}
        />
        <StatCard
          label="Avg. resolution"
          value={
            summary.average_resolution_hours === null
              ? "–"
              : formatOverdueHours(summary.average_resolution_hours)
          }
          hint={
            summary.median_resolution_hours === null
              ? "Nothing resolved in the period"
              : `Median ${formatOverdueHours(summary.median_resolution_hours)} · ${summary.resolved_in_period} resolved`
          }
        />
        <StatCard
          label="Citizen rating"
          value={summary.average_rating === null ? "–" : `${summary.average_rating} / 5`}
          hint={
            summary.feedback_count === 0
              ? "No feedback yet"
              : `From ${summary.feedback_count} feedback ${summary.feedback_count === 1 ? "rating" : "ratings"}`
          }
        />
        <StatCard label="Resolved" value={String(summary.resolved_count)} hint="Awaiting verification or verified" />
        <StatCard label="Closed" value={String(summary.closed_count)} hint="Verified and closed" />
        <StatCard label="Rejected" value={String(summary.rejected_count)} hint="Rejected with a reason" />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <ChartCard title="Complaints by status" empty={summary.total === 0}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={statusData} margin={{ top: 4, right: 8, bottom: 24, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="label" angle={-25} textAnchor="end" interval={0} fontSize={11} />
              <YAxis allowDecimals={false} fontSize={12} />
              <Tooltip />
              <Bar dataKey="count" name="Complaints">
                {statusData.map((row) => (
                  <Cell key={row.status} fill={STATUS_COLOURS[row.status]} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard
          title="Complaints by category"
          empty={categoryData.every((row) => row.count === 0)}
        >
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={categoryData} margin={{ top: 4, right: 8, bottom: 24, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="label" angle={-25} textAnchor="end" interval={0} fontSize={11} />
              <YAxis allowDecimals={false} fontSize={12} />
              <Tooltip />
              <Legend />
              <Bar dataKey="count" name="Complaints" fill="#334155" />
              <Bar dataKey="overdue" name="Overdue" fill="#dc2626" />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard
          title="Last 30 days: submitted vs resolved"
          empty={trendData.every((row) => row.submitted === 0 && row.resolved === 0)}
        >
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={trendData} margin={{ top: 4, right: 8, bottom: 4, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="label" fontSize={11} minTickGap={24} />
              <YAxis allowDecimals={false} fontSize={12} />
              <Tooltip />
              <Legend />
              <Line type="monotone" dataKey="submitted" name="Submitted" stroke="#2563eb" dot={false} />
              <Line type="monotone" dataKey="resolved" name="Resolved" stroke="#059669" dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </ChartCard>

        {departments !== null && (
          <ChartCard
            title={role === "ADMIN" ? "Complaints by department" : "Your department"}
            empty={departmentData.every((row) => row.count === 0)}
          >
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={departmentData} margin={{ top: 4, right: 8, bottom: 24, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="label" angle={-25} textAnchor="end" interval={0} fontSize={11} />
                <YAxis allowDecimals={false} fontSize={12} />
                <Tooltip />
                <Legend />
                <Bar dataKey="count" name="Complaints" fill="#4f46e5" />
                <Bar dataKey="overdue" name="Overdue" fill="#dc2626" />
              </BarChart>
            </ResponsiveContainer>
          </ChartCard>
        )}
      </div>

      {workers !== null && (
        <section className="mt-4 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="font-semibold text-slate-900">Worker performance</h3>
          {workers.length === 0 ? (
            <p className="mt-3 rounded-md border border-dashed border-slate-300 p-4 text-sm text-slate-600">
              No field workers in scope yet.
            </p>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="min-w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-3 font-medium">Worker</th>
                    {role === "ADMIN" && <th className="py-2 pr-3 font-medium">Department</th>}
                    <th className="py-2 pr-3 font-medium">Current</th>
                    <th className="py-2 pr-3 font-medium">In progress</th>
                    <th className="py-2 pr-3 font-medium">Overdue</th>
                    <th className="py-2 font-medium">Completed</th>
                  </tr>
                </thead>
                <tbody>
                  {workers.map((worker) => (
                    <tr key={worker.worker_id} className="border-b border-slate-100">
                      <td className="py-2 pr-3 font-medium text-slate-900">{worker.worker_name}</td>
                      {role === "ADMIN" && (
                        <td className="py-2 pr-3 text-slate-700">{worker.department_name ?? "–"}</td>
                      )}
                      <td className="py-2 pr-3">{worker.current_tasks}</td>
                      <td className="py-2 pr-3">{worker.in_progress_tasks}</td>
                      <td className={`py-2 pr-3 ${worker.overdue_tasks > 0 ? "font-semibold text-red-700" : ""}`}>
                        {worker.overdue_tasks}
                      </td>
                      <td className="py-2">{worker.completed_tasks}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {mapPoints !== null && (
        <section className="mt-4 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="font-semibold text-slate-900">Complaint map</h3>
          <p className="mt-1 text-sm text-slate-600">
            Latest {mapPoints.length} complaints in your scope, coloured by status.
          </p>
          {mapPoints.length === 0 ? (
            <p className="mt-3 rounded-md border border-dashed border-slate-300 p-4 text-sm text-slate-600">
              No complaints to show on the map yet.
            </p>
          ) : (
            <div className="mt-3 overflow-hidden rounded-lg border border-slate-300">
              <MapContainer
                center={mapCenter}
                zoom={MAP_ZOOM}
                style={{ height: "360px", width: "100%" }}
                scrollWheelZoom={false}
              >
                <TileLayer url={OSM_TILE_URL} attribution={OSM_ATTRIBUTION} />
                {mapPoints.map((point) => (
                  <Marker
                    key={point.complaint_id}
                    position={[point.latitude, point.longitude]}
                    icon={statusIcon(point.status)}
                  >
                    <Popup>
                      <div className="space-y-1">
                        <p className="font-semibold">{point.title}</p>
                        <p>
                          {point.reference} · {point.category_name}
                          {point.department_name ? ` · ${point.department_name}` : ""}
                        </p>
                        <StatusBadge status={point.status} />
                        {point.is_overdue && <p className="font-medium text-red-700">Overdue</p>}
                        <p>
                          <Link
                            to={`/complaints/${point.complaint_id}`}
                            className="font-medium text-blue-700 underline"
                          >
                            Open complaint
                          </Link>
                        </p>
                      </div>
                    </Popup>
                  </Marker>
                ))}
              </MapContainer>
            </div>
          )}
        </section>
      )}
    </section>
  );
}
