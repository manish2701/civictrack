import { STATUS_LABELS, type ComplaintStatus } from "../types/complaints";

const STATUS_CLASSES: Record<ComplaintStatus, string> = {
  SUBMITTED: "bg-blue-100 text-blue-800",
  ASSIGNED: "bg-indigo-100 text-indigo-800",
  IN_PROGRESS: "bg-amber-100 text-amber-800",
  RESOLVED: "bg-emerald-100 text-emerald-800",
  VERIFIED: "bg-teal-100 text-teal-800",
  CLOSED: "bg-slate-200 text-slate-700",
  REOPENED: "bg-orange-100 text-orange-800",
  REJECTED: "bg-red-100 text-red-800",
};

export default function StatusBadge({ status }: { status: ComplaintStatus }) {
  return (
    <span
      className={`inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${STATUS_CLASSES[status]}`}
    >
      {STATUS_LABELS[status]}
    </span>
  );
}
