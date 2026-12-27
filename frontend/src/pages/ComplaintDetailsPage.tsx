import axios from "axios";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import AuthImage from "../components/AuthImage";
import CitizenActionPanel from "../components/CitizenActionPanel";
import MapView from "../components/MapView";
import OfficerActionPanel from "../components/OfficerActionPanel";
import OverdueBadge from "../components/OverdueBadge";
import StarRating from "../components/StarRating";
import WorkerActionPanel from "../components/WorkerActionPanel";
import StatusBadge from "../components/StatusBadge";
import Timeline from "../components/Timeline";
import { useAuth } from "../context/auth-context";
import AppLayout from "../layouts/AppLayout";
import { getApiErrorMessage } from "../services/api";
import { getComplaint } from "../services/complaints";
import type { ComplaintDetail, ComplaintImage } from "../types/complaints";
import { formatCoordinates, formatDateTime, formatOverdueHours } from "../utils/format";
import { dashboardPathForRole } from "../utils/roles";

type LoadState =
  | { kind: "loading" }
  | { kind: "ready"; complaint: ComplaintDetail }
  | { kind: "not-found" }
  | { kind: "error"; message: string };

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-400">{label}</dt>
      <dd className="mt-0.5 text-slate-900">{children}</dd>
    </div>
  );
}

/** Photo gallery with the upload date under each image. */
function PhotoGallery({
  images,
  alt,
  gridClass = "grid-cols-2 sm:grid-cols-3",
}: {
  images: ComplaintImage[];
  alt: string;
  gridClass?: string;
}) {
  return (
    <ul className={`grid gap-3 ${gridClass}`}>
      {images.map((image) => (
        <li key={image.image_id} className="min-w-0">
          <AuthImage
            imageId={image.image_id}
            alt={alt}
            className="h-40 w-full rounded-lg object-cover"
          />
          <p className="mt-1 text-xs text-slate-500">{formatDateTime(image.uploaded_at)}</p>
        </li>
      ))}
    </ul>
  );
}

/** Shared complaint details for every role; the backend scopes access. */
export default function ComplaintDetailsPage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const [state, setState] = useState<LoadState>({ kind: "loading" });

  useEffect(() => {
    const complaintId = Number(id);
    if (!Number.isInteger(complaintId) || complaintId <= 0) {
      setState({ kind: "not-found" });
      return;
    }
    let cancelled = false;
    setState({ kind: "loading" });
    getComplaint(complaintId)
      .then((complaint) => {
        if (!cancelled) setState({ kind: "ready", complaint });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (axios.isAxiosError(err) && err.response?.status === 404) {
          setState({ kind: "not-found" });
        } else {
          setState({
            kind: "error",
            message: getApiErrorMessage(err, "Could not load this complaint."),
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  if (!user) {
    return null;
  }

  const backLink =
    user.role === "CITIZEN"
      ? { to: "/citizen/complaints", label: "← My complaints" }
      : user.role === "ADMIN"
        ? { to: "/admin/complaints", label: "← All complaints" }
        : user.role === "OFFICER"
          ? { to: "/officer/complaints", label: "← Department complaints" }
          : user.role === "WORKER"
            ? { to: "/worker/complaints", label: "← My tasks" }
            : { to: dashboardPathForRole(user.role), label: "← Dashboard" };

  return (
    <AppLayout>
      <Link to={backLink.to} className="text-sm font-medium text-slate-600 hover:underline">
        {backLink.label}
      </Link>

      {state.kind === "loading" && <p className="mt-6 text-slate-600">Loading complaint…</p>}

      {state.kind === "not-found" && (
        <div className="mt-6 rounded-lg border border-slate-200 bg-white p-6">
          <h1 className="text-2xl font-bold text-slate-900">Complaint not found</h1>
          <p className="mt-2 text-slate-600">
            This complaint does not exist, or you do not have access to it.
          </p>
        </div>
      )}

      {state.kind === "error" && (
        <p className="mt-6 rounded-md bg-red-50 px-4 py-3 text-red-700" role="alert">
          {state.message}
        </p>
      )}

      {state.kind === "ready" &&
        (() => {
          const complaint = state.complaint;
          const beforePhotos = complaint.images.filter(
            (image) => image.image_type.toUpperCase() === "BEFORE",
          );
          const afterPhotos = complaint.images.filter(
            (image) => image.image_type.toUpperCase() === "AFTER",
          );
          const otherPhotos = complaint.images.filter(
            (image) =>
              image.image_type.toUpperCase() !== "BEFORE" &&
              image.image_type.toUpperCase() !== "AFTER",
          );
          // Latest RESOLVED timeline entry carries the worker's resolution
          // notes (the timeline is oldest first).
          const latestResolution = [...complaint.timeline]
            .reverse()
            .find((item) => item.new_status === "RESOLVED");
          // Escalation data is officer/admin only (backend nulls it for
          // citizen/worker); guard by role as well. The ?? fallbacks keep
          // older detail responses without these fields from crashing.
          const canSeeEscalations = user.role === "OFFICER" || user.role === "ADMIN";
          const activeEscalation = canSeeEscalations ? (complaint.active_escalation ?? null) : null;
          const escalationHistory = canSeeEscalations ? (complaint.escalation_history ?? []) : [];
          const showReopenedBanner =
            complaint.status === "REOPENED" && (user.role === "CITIZEN" || user.role === "OFFICER");
          return (
            <div className="mt-4 space-y-6">
              <header>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <h1 className="min-w-0 text-3xl font-bold text-slate-900">{complaint.title}</h1>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {complaint.is_overdue && <OverdueBadge />}
                    {complaint.reopen_count > 0 && (
                      <span className="rounded-full bg-orange-100 px-2.5 py-0.5 text-xs font-semibold text-orange-800">
                        Reopened x{complaint.reopen_count}
                      </span>
                    )}
                    <StatusBadge status={complaint.status} />
                  </div>
                </div>
                <p className="mt-1 text-sm font-medium uppercase tracking-wide text-slate-500">
                  {complaint.reference} · {complaint.category_name}
                </p>
              </header>

              {activeEscalation && (
                <div
                  className="rounded-md border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-900"
                  role="alert"
                >
                  <p className="flex flex-wrap items-center gap-2 font-semibold">
                    <OverdueBadge />
                    Escalated — SLA deadline missed
                  </p>
                  <p className="mt-1">
                    Escalated since {formatDateTime(activeEscalation.escalated_at)} · overdue by{" "}
                    <span className="font-semibold">
                      {formatOverdueHours(activeEscalation.overdue_by_hours)}
                    </span>{" "}
                    · SLA deadline {formatDateTime(activeEscalation.sla_deadline)}.
                  </p>
                  <p className="mt-1 text-red-800">
                    {user.role === "OFFICER"
                      ? "Follow up with the assigned worker or reassign this complaint to bring it back within SLA."
                      : "This complaint is on the escalations dashboard until it is resolved."}
                  </p>
                </div>
              )}

              {showReopenedBanner && (
                <div
                  className="rounded-md border border-orange-200 bg-orange-50 px-4 py-3 text-sm text-orange-900"
                  role="status"
                >
                  <p className="font-semibold">
                    This complaint was reopened
                    {complaint.reopen_count > 0 && ` (reopened x${complaint.reopen_count})`}.
                  </p>
                  {complaint.latest_reopen_reason && (
                    <p className="mt-1 whitespace-pre-wrap">
                      <span className="font-medium">Reason:</span> {complaint.latest_reopen_reason}
                    </p>
                  )}
                  <p className="mt-1 text-orange-800">
                    {user.role === "CITIZEN"
                      ? "The department officer will review it and reassign it."
                      : "Review the reason and reassign it to a field worker."}
                  </p>
                </div>
              )}

              {(complaint.linked_to || complaint.linked_reports_count > 0) && (
                <div className="rounded-md bg-purple-50 px-4 py-3 text-sm text-purple-800">
                  {complaint.linked_to && (
                    <p>
                      This report is linked to{" "}
                      <Link
                        to={`/complaints/${complaint.linked_to.complaint_id}`}
                        className="font-medium underline"
                      >
                        {complaint.linked_to.reference}
                      </Link>{" "}
                      as the same issue and follows its progress.
                    </p>
                  )}
                  {complaint.linked_reports_count > 0 && (
                    <p>
                      {complaint.linked_reports_count}{" "}
                      {complaint.linked_reports_count === 1 ? "report is" : "reports are"} linked to
                      this complaint as the same issue
                      {complaint.linked_reports.length > 0 && (
                        <>
                          :{" "}
                          {complaint.linked_reports.map((linked, index) => (
                            <span key={linked.complaint_id}>
                              {index > 0 && ", "}
                              <Link
                                to={`/complaints/${linked.complaint_id}`}
                                className="font-medium underline"
                              >
                                {linked.reference}
                              </Link>
                            </span>
                          ))}
                        </>
                      )}
                      .
                    </p>
                  )}
                </div>
              )}

              <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
                <dl className="grid gap-x-6 gap-y-4 text-sm sm:grid-cols-2">
                  <Field label="Department">
                    {complaint.department_name ?? "Awaiting routing"}
                  </Field>
                  {complaint.reporter_name && (
                    <Field label="Reported by">{complaint.reporter_name}</Field>
                  )}
                  <Field label="Reported">{formatDateTime(complaint.created_at)}</Field>
                  <Field label="SLA deadline">
                    <span className={complaint.is_overdue ? "font-medium text-red-700" : ""}>
                      {formatDateTime(complaint.sla_deadline)}
                      {complaint.is_overdue ? " (overdue)" : ""}
                    </span>
                  </Field>
                  <Field label="Last updated">{formatDateTime(complaint.updated_at)}</Field>
                  {complaint.address_landmark && (
                    <Field label="Address / landmark">{complaint.address_landmark}</Field>
                  )}
                  <Field label="Coordinates">
                    {formatCoordinates(complaint.latitude, complaint.longitude)}
                  </Field>
                  {complaint.reopen_count > 0 && (
                    <Field label="Reopened">{complaint.reopen_count} time(s)</Field>
                  )}
                  {complaint.current_assignment && (
                    <Field label="Assigned to">
                      {complaint.current_assignment.worker_name} (by{" "}
                      {complaint.current_assignment.officer_name},{" "}
                      {formatDateTime(complaint.current_assignment.assigned_at)})
                    </Field>
                  )}
                </dl>
                <div className="mt-5">
                  <h2 className="text-sm font-medium text-slate-500">Description</h2>
                  <p className="mt-1 whitespace-pre-wrap text-slate-900">{complaint.description}</p>
                </div>
              </section>

              <section>
                <h2 className="mb-2 text-lg font-semibold text-slate-900">Location</h2>
                <MapView latitude={complaint.latitude} longitude={complaint.longitude} />
                <a
                  href={`https://www.openstreetmap.org/?mlat=${complaint.latitude}&mlon=${complaint.longitude}#map=16/${complaint.latitude}/${complaint.longitude}`}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-2 inline-block text-sm font-medium text-slate-600 hover:underline"
                >
                  Open in OpenStreetMap
                </a>
              </section>

              {afterPhotos.length > 0 ? (
                <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
                  <h2 className="text-lg font-semibold text-slate-900">Resolution comparison</h2>
                  <p className="mt-1 text-sm text-slate-600">
                    {complaint.status === "RESOLVED"
                      ? "Before and after photos from the resolution, awaiting citizen verification."
                      : "Before and after photos from the latest resolution."}
                  </p>
                  {latestResolution?.remarks && (
                    <div className="mt-4 rounded-md bg-emerald-50 px-4 py-3">
                      <h3 className="text-sm font-semibold text-emerald-900">
                        Worker resolution notes
                      </h3>
                      <p className="mt-1 whitespace-pre-wrap text-sm text-emerald-900">
                        {latestResolution.remarks}
                      </p>
                      <p className="mt-1 text-xs text-emerald-700">
                        {latestResolution.actor_name ? `${latestResolution.actor_name} · ` : ""}
                        {formatDateTime(latestResolution.updated_at)}
                      </p>
                    </div>
                  )}
                  <div className="mt-4 grid gap-5 md:grid-cols-2">
                    <div className="min-w-0">
                      <h3 className="mb-2 font-semibold text-slate-900">
                        Before{" "}
                        <span className="text-sm font-normal text-slate-500">
                          (from the report)
                        </span>
                      </h3>
                      {beforePhotos.length === 0 ? (
                        <p className="rounded-lg border border-dashed border-slate-300 p-4 text-sm text-slate-600">
                          No before photos attached.
                        </p>
                      ) : (
                        <PhotoGallery
                          images={beforePhotos}
                          alt={`Before photo for ${complaint.reference}`}
                          gridClass="grid-cols-2"
                        />
                      )}
                    </div>
                    <div className="min-w-0">
                      <h3 className="mb-2 font-semibold text-slate-900">
                        After{" "}
                        <span className="text-sm font-normal text-slate-500">
                          (resolution evidence)
                        </span>
                      </h3>
                      <PhotoGallery
                        images={afterPhotos}
                        alt={`After photo for ${complaint.reference}`}
                        gridClass="grid-cols-2"
                      />
                    </div>
                  </div>
                  {otherPhotos.length > 0 && (
                    <div className="mt-5 border-t border-slate-100 pt-4">
                      <h3 className="mb-2 font-semibold text-slate-900">Other evidence</h3>
                      <PhotoGallery
                        images={otherPhotos}
                        alt={`Evidence photo for ${complaint.reference}`}
                      />
                    </div>
                  )}
                </section>
              ) : (
                <section>
                  <h2 className="mb-2 text-lg font-semibold text-slate-900">
                    Photos from the report
                  </h2>
                  {beforePhotos.length === 0 ? (
                    <p className="text-sm text-slate-600">No before photos attached.</p>
                  ) : (
                    <PhotoGallery
                      images={beforePhotos}
                      alt={`Before photo for ${complaint.reference}`}
                    />
                  )}
                  {otherPhotos.length > 0 && (
                    <>
                      <h3 className="mb-2 mt-5 font-semibold text-slate-900">Other evidence</h3>
                      <PhotoGallery
                        images={otherPhotos}
                        alt={`Evidence photo for ${complaint.reference}`}
                      />
                    </>
                  )}
                </section>
              )}

              {user.role === "CITIZEN" && (
                <CitizenActionPanel
                  complaint={complaint}
                  onUpdated={(updated) => setState({ kind: "ready", complaint: updated })}
                />
              )}

              {complaint.feedback && (
                <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
                  <h2 className="text-lg font-semibold text-slate-900">Citizen feedback</h2>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <StarRating value={complaint.feedback.rating} label="Citizen rating" />
                    <span className="font-medium text-slate-900">
                      {complaint.feedback.rating} / 5
                    </span>
                    <span className="text-sm text-slate-500">
                      {formatDateTime(complaint.feedback.created_at)}
                    </span>
                  </div>
                  {complaint.feedback.comments && (
                    <p className="mt-2 whitespace-pre-wrap text-slate-900">
                      {complaint.feedback.comments}
                    </p>
                  )}
                </section>
              )}

              {user.role === "OFFICER" && (
                <OfficerActionPanel
                  complaint={complaint}
                  onUpdated={(updated) => setState({ kind: "ready", complaint: updated })}
                />
              )}

              {user.role === "WORKER" && (
                <WorkerActionPanel
                  complaint={complaint}
                  onUpdated={(updated) => setState({ kind: "ready", complaint: updated })}
                />
              )}

              {escalationHistory.length > 0 && (
                <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
                  <h2 className="mb-3 text-lg font-semibold text-slate-900">Escalation history</h2>
                  <ul className="space-y-3 text-sm">
                    {escalationHistory.map((escalation) => (
                      <li
                        key={escalation.id}
                        className="flex flex-wrap items-start justify-between gap-2"
                      >
                        <span className="min-w-0 text-slate-800">
                          Escalated {formatDateTime(escalation.escalated_at)}
                          <span className="block text-slate-500">
                            SLA deadline {formatDateTime(escalation.sla_deadline)} · overdue by{" "}
                            {formatOverdueHours(escalation.overdue_by_hours)}
                            {!escalation.is_active && escalation.resolved_at && (
                              <>
                                {" "}
                                · resolved {formatDateTime(escalation.resolved_at)}
                                {escalation.resolved_by_name
                                  ? ` by ${escalation.resolved_by_name}`
                                  : ""}
                              </>
                            )}
                          </span>
                        </span>
                        {escalation.is_active ? (
                          <span className="rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-semibold text-red-800">
                            Active
                          </span>
                        ) : (
                          <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
                            Resolved
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              {complaint.assignments.length > 0 && (
                <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
                  <h2 className="mb-3 text-lg font-semibold text-slate-900">Assignment history</h2>
                  <ul className="space-y-2 text-sm">
                    {complaint.assignments.map((assignment) => (
                      <li
                        key={assignment.assignment_id}
                        className="flex flex-wrap items-center justify-between gap-2"
                      >
                        <span className="text-slate-800">
                          {assignment.worker_name}
                          <span className="text-slate-500">
                            {" "}
                            · assigned by {assignment.officer_name} ·{" "}
                            {formatDateTime(assignment.assigned_at)}
                          </span>
                        </span>
                        {assignment.is_current && (
                          <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
                            Current
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
                <h2 className="mb-4 text-lg font-semibold text-slate-900">Timeline</h2>
                <Timeline items={complaint.timeline} />
              </section>
            </div>
          );
        })()}
    </AppLayout>
  );
}
