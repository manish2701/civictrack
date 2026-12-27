import { useEffect, useState } from "react";

import {
  Banner,
  TableCard,
  inputClass,
  labelClass,
  tableClass,
  tdClass,
  thClass,
} from "../components/AdminUi";
import Pagination from "../components/Pagination";
import AppLayout from "../layouts/AppLayout";
import { listAuditLog } from "../services/admin";
import { getApiErrorMessage } from "../services/api";
import {
  AUDIT_ACTIONS,
  AUDIT_ENTITY_TYPES,
  type AuditLogEntry,
} from "../types/admin";
import { formatDateTime } from "../utils/format";

const PAGE_SIZE = 20;

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value);
}

/** Render audit details as "field: old → new" lines where possible. */
function AuditDetails({ entry }: { entry: AuditLogEntry }) {
  const details = entry.details;
  if (!details) return <span className="text-slate-500">—</span>;
  const oldValues = details.old as Record<string, unknown> | undefined;
  const newValues = details.new as Record<string, unknown> | undefined;
  if (newValues && typeof newValues === "object") {
    return (
      <ul className="space-y-0.5">
        {Object.entries(newValues).map(([field, value]) => (
          <li key={field} className="text-xs text-slate-700">
            <span className="font-medium">{field}:</span>{" "}
            {oldValues && field in oldValues
              ? `${formatValue(oldValues[field])} → ${formatValue(value)}`
              : formatValue(value)}
          </li>
        ))}
        {typeof details.reference === "string" && (
          <li className="text-xs text-slate-500">{details.reference}</li>
        )}
      </ul>
    );
  }
  return (
    <span className="break-all text-xs text-slate-700">
      {JSON.stringify(details)}
    </span>
  );
}

export default function AdminAuditLogPage() {
  const [entries, setEntries] = useState<AuditLogEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionFilter, setActionFilter] = useState("");
  const [entityFilter, setEntityFilter] = useState("");

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    listAuditLog({
      page,
      page_size: PAGE_SIZE,
      action: actionFilter || undefined,
      entity_type: entityFilter || undefined,
    })
      .then((result) => {
        if (!cancelled) {
          setEntries(result.items);
          setTotal(result.total);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(getApiErrorMessage(err, "Could not load the audit log."));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [page, actionFilter, entityFilter]);

  return (
    <AppLayout>
      <h1 className="text-2xl font-bold text-slate-900">Audit log</h1>
      <p className="mt-1 text-sm text-slate-600">
        Every administrator configuration change and complaint routing fix,
        newest first, with the values that changed.
      </p>

      {error && <Banner kind="error">{error}</Banner>}

      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <label className={labelClass}>
          Action
          <select
            className={inputClass}
            value={actionFilter}
            onChange={(event) => {
              setActionFilter(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All actions</option>
            {AUDIT_ACTIONS.map((action) => (
              <option key={action} value={action}>
                {action}
              </option>
            ))}
          </select>
        </label>
        <label className={labelClass}>
          Entity
          <select
            className={inputClass}
            value={entityFilter}
            onChange={(event) => {
              setEntityFilter(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All entities</option>
            {AUDIT_ENTITY_TYPES.map((entity) => (
              <option key={entity} value={entity}>
                {entity}
              </option>
            ))}
          </select>
        </label>
      </div>

      <TableCard>
        <table className={tableClass}>
          <thead className="bg-slate-50">
            <tr>
              <th className={thClass}>When</th>
              <th className={thClass}>Actor</th>
              <th className={thClass}>Action</th>
              <th className={thClass}>Entity</th>
              <th className={thClass}>Changes</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {entries.map((entry) => (
              <tr key={entry.log_id}>
                <td className={`${tdClass} whitespace-nowrap`}>
                  {formatDateTime(entry.created_at)}
                </td>
                <td className={tdClass}>{entry.actor_name ?? "—"}</td>
                <td className={`${tdClass} font-mono text-xs`}>{entry.action}</td>
                <td className={tdClass}>
                  {entry.entity_type}
                  {entry.entity_id !== null ? ` #${entry.entity_id}` : ""}
                </td>
                <td className={tdClass}>
                  <AuditDetails entry={entry} />
                </td>
              </tr>
            ))}
            {!loading && entries.length === 0 && (
              <tr>
                <td className={tdClass} colSpan={5}>
                  No audit entries match these filters yet. Configuration
                  changes you make will appear here.
                </td>
              </tr>
            )}
            {loading && (
              <tr>
                <td className={tdClass} colSpan={5}>
                  Loading audit log…
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </TableCard>
      <Pagination
        page={page}
        total={total}
        pageSize={PAGE_SIZE}
        onPageChange={setPage}
        itemLabel="entry"
      />
    </AppLayout>
  );
}
