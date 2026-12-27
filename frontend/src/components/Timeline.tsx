import { STATUS_LABELS, type HistoryItem } from "../types/complaints";
import { formatDateTime } from "../utils/format";
import { ROLE_LABELS } from "../utils/roles";
import type { UserRole } from "../types/auth";

function actorLabel(item: HistoryItem): string {
  if (!item.actor_name) {
    return "System";
  }
  const role =
    item.actor_role && item.actor_role in ROLE_LABELS
      ? ROLE_LABELS[item.actor_role as UserRole]
      : item.actor_role;
  return role ? `${item.actor_name} (${role})` : item.actor_name;
}

function itemKey(item: HistoryItem, index: number): string {
  const id = item.item_type === "NOTE" ? item.note_id : item.history_id;
  return `${item.item_type}-${id ?? index}`;
}

function statusHeading(item: HistoryItem): string {
  if (!item.new_status) {
    return "Update";
  }
  return item.old_status
    ? `${STATUS_LABELS[item.old_status]} → ${STATUS_LABELS[item.new_status]}`
    : STATUS_LABELS[item.new_status];
}

/**
 * Complaint timeline, oldest first as returned by the API. STATUS items are
 * status changes; NOTE items are worker work notes (Step 5), shown with a
 * distinct dot and heading, with the note text in remarks.
 */
export default function Timeline({ items }: { items: HistoryItem[] }) {
  if (items.length === 0) {
    return <p className="text-sm text-slate-600">No history recorded yet.</p>;
  }
  return (
    <ol className="space-y-0">
      {items.map((item, index) => {
        const isNote = item.item_type === "NOTE";
        return (
          <li key={itemKey(item, index)} className="relative flex gap-3 pb-5 last:pb-0">
            {index < items.length - 1 && (
              <span
                aria-hidden="true"
                className="absolute left-[5px] top-3 h-full w-px bg-slate-200"
              />
            )}
            <span
              aria-hidden="true"
              className={`relative z-10 mt-1.5 h-[11px] w-[11px] shrink-0 rounded-full border-2 border-white shadow ${
                isNote ? "bg-sky-500" : "bg-slate-700"
              }`}
            />
            <div className="min-w-0">
              <p className="text-sm font-medium text-slate-900">
                {isNote ? "Work note" : statusHeading(item)}
              </p>
              <p className="text-xs text-slate-500">
                {formatDateTime(item.updated_at)} · {actorLabel(item)}
              </p>
              {item.remarks &&
                (isNote ? (
                  <p className="mt-1 whitespace-pre-wrap rounded-md bg-sky-50 px-3 py-2 text-sm text-slate-800">
                    {item.remarks}
                  </p>
                ) : (
                  <p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">
                    {item.remarks}
                  </p>
                ))}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
