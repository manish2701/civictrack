import { useEffect, useState } from "react";

import { getApiErrorMessage } from "../services/api";
import {
  assignComplaint,
  fetchMyWorkers,
  rejectComplaint,
} from "../services/complaints";
import type {
  ComplaintDetail,
  ComplaintStatus,
  DepartmentWorker,
} from "../types/complaints";

const ASSIGNABLE: ComplaintStatus[] = [
  "SUBMITTED",
  "REOPENED",
  "ASSIGNED",
  "IN_PROGRESS",
];
const REJECTABLE: ComplaintStatus[] = ["SUBMITTED", "ASSIGNED", "REOPENED"];
const OPEN_STATUSES: ComplaintStatus[] = [
  "SUBMITTED",
  "ASSIGNED",
  "IN_PROGRESS",
  "REOPENED",
];

interface OfficerActionPanelProps {
  complaint: ComplaintDetail;
  onUpdated: (complaint: ComplaintDetail) => void;
}

/**
 * Officer assign/reassign + reject actions on the details page (Step 4).
 * Rendered only for officers; the backend re-checks department scope,
 * worker eligibility, and status transitions on every call.
 */
export default function OfficerActionPanel({
  complaint,
  onUpdated,
}: OfficerActionPanelProps) {
  const [workers, setWorkers] = useState<DepartmentWorker[]>([]);
  const [workersError, setWorkersError] = useState<string | null>(null);
  const [workerChoice, setWorkerChoice] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"assign" | "reject" | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [reason, setReason] = useState("");

  const followingParent =
    complaint.linked_to !== null &&
    OPEN_STATUSES.includes(complaint.status) &&
    OPEN_STATUSES.includes(complaint.linked_to.status);
  const canAssign = ASSIGNABLE.includes(complaint.status) && !followingParent;
  const canReject = REJECTABLE.includes(complaint.status) && !followingParent;
  const isReassign = complaint.current_assignment !== null;

  useEffect(() => {
    if (!canAssign) return;
    let cancelled = false;
    fetchMyWorkers()
      .then((result) => {
        if (!cancelled) setWorkers(result);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setWorkersError(getApiErrorMessage(err, "Could not load workers."));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [canAssign]);

  if (!canAssign && !canReject) {
    if (followingParent) {
      return (
        <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-lg font-semibold text-slate-900">Officer actions</h2>
          <p className="mt-2 text-sm text-slate-600">
            This report is linked to {complaint.linked_to?.reference} and follows
            its progress, so it is not assigned or rejected separately while the
            parent complaint is open.
          </p>
        </section>
      );
    }
    return null;
  }

  const handleAssign = async () => {
    const workerId = Number(workerChoice);
    if (!workerId) {
      setError("Choose a field worker first.");
      return;
    }
    setBusy("assign");
    setError(null);
    setMessage(null);
    try {
      const updated = await assignComplaint(complaint.complaint_id, workerId, note);
      const workerName =
        updated.current_assignment?.worker_name ?? "the selected worker";
      setMessage(
        `${updated.reference} ${isReassign ? "reassigned" : "assigned"} to ${workerName}.`,
      );
      setWorkerChoice("");
      setNote("");
      onUpdated(updated);
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not assign this complaint."));
    } finally {
      setBusy(null);
    }
  };

  const handleReject = async () => {
    if (reason.trim().length < 10) {
      setError("Give a rejection reason of at least 10 characters.");
      return;
    }
    setBusy("reject");
    setError(null);
    setMessage(null);
    try {
      const updated = await rejectComplaint(complaint.complaint_id, reason);
      setMessage(`${updated.reference} rejected. The citizen has been notified.`);
      setRejectOpen(false);
      setReason("");
      onUpdated(updated);
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not reject this complaint."));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="text-lg font-semibold text-slate-900">Officer actions</h2>
      {complaint.current_assignment ? (
        <p className="mt-1 text-sm text-slate-600">
          Currently assigned to{" "}
          <span className="font-medium text-slate-900">
            {complaint.current_assignment.worker_name}
          </span>
          .
        </p>
      ) : (
        <p className="mt-1 text-sm text-slate-600">Not assigned yet.</p>
      )}

      {message && (
        <p
          className="mt-3 rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
          role="status"
        >
          {message}
        </p>
      )}
      {error && (
        <p className="mt-3 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
          {error}
        </p>
      )}

      {canAssign && (
        <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-end">
          <label className="flex-1">
            <span className="text-sm font-medium text-slate-700">
              {isReassign ? "Reassign to" : "Assign to"}
            </span>
            <select
              value={workerChoice}
              onChange={(event) => setWorkerChoice(event.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-slate-500 focus:outline-none"
            >
              <option value="">Select field worker…</option>
              {workers.map((worker) => (
                <option
                  key={worker.user_id}
                  value={worker.user_id}
                  disabled={
                    complaint.current_assignment?.worker_id === worker.user_id
                  }
                >
                  {worker.name}
                  {complaint.current_assignment?.worker_id === worker.user_id
                    ? " (current)"
                    : ""}
                </option>
              ))}
            </select>
          </label>
          <label className="flex-1">
            <span className="text-sm font-medium text-slate-700">
              Note (optional)
            </span>
            <input
              type="text"
              value={note}
              maxLength={500}
              onChange={(event) => setNote(event.target.value)}
              placeholder="Shown in the timeline"
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none"
            />
          </label>
          <button
            type="button"
            disabled={busy !== null || workers.length === 0}
            onClick={() => void handleAssign()}
            className="rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700 disabled:opacity-50"
          >
            {busy === "assign"
              ? "Assigning…"
              : isReassign
                ? "Reassign"
                : "Assign"}
          </button>
        </div>
      )}
      {canAssign && workersError && (
        <p className="mt-2 text-sm text-red-700" role="alert">
          {workersError}
        </p>
      )}
      {canAssign && !workersError && workers.length === 0 && (
        <p className="mt-2 text-sm text-slate-600">
          No active field workers in your department.
        </p>
      )}

      {canReject && (
        <div className="mt-4 border-t border-slate-100 pt-4">
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => setRejectOpen(true)}
            className="rounded-md border border-red-300 bg-white px-4 py-2 font-medium text-red-700 hover:bg-red-50 disabled:opacity-50"
          >
            Reject complaint…
          </button>
        </div>
      )}

      {rejectOpen && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/50 p-4 sm:items-center"
          role="dialog"
          aria-modal="true"
          aria-labelledby="reject-title"
        >
          <div className="w-full max-w-md rounded-lg bg-white p-5 shadow-xl">
            <h3 id="reject-title" className="text-lg font-semibold text-slate-900">
              Reject {complaint.reference}?
            </h3>
            <p className="mt-1 text-sm text-slate-600">
              The citizen will see this reason. Linked reports, if any, become
              independent complaints in the queue.
            </p>
            <label className="mt-3 block">
              <span className="text-sm font-medium text-slate-700">
                Reason (at least 10 characters)
              </span>
              <textarea
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                rows={4}
                maxLength={1000}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-slate-900 focus:border-slate-500 focus:outline-none"
                placeholder="Why is this complaint being rejected?"
              />
            </label>
            <div className="mt-4 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => setRejectOpen(false)}
                className="rounded-md border border-slate-300 bg-white px-4 py-2 font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={busy !== null || reason.trim().length < 10}
                onClick={() => void handleReject()}
                className="rounded-md bg-red-600 px-4 py-2 font-medium text-white hover:bg-red-700 disabled:opacity-50"
              >
                {busy === "reject" ? "Rejecting…" : "Reject complaint"}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
