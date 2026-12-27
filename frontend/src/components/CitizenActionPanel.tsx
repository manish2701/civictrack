import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";

import { getApiErrorMessage } from "../services/api";
import { addFeedback, reopenComplaint, verifyComplaint } from "../services/complaints";
import type { ComplaintDetail } from "../types/complaints";
import StarRating from "./StarRating";

// Mirrors the worker panel's photo limits (and the backend's).
const MAX_PHOTOS = 5;
const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp"];

const REASON_MIN = 10;
const TEXT_MAX = 1000;

interface Photo {
  file: File;
  previewUrl: string;
}

interface CitizenActionPanelProps {
  complaint: ComplaintDetail;
  onUpdated: (complaint: ComplaintDetail) => void;
}

type ModalKind = "verify" | "reopen" | "feedback";

const inputClass =
  "mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none disabled:opacity-50";
const labelClass = "block text-sm font-medium text-slate-700";
const primaryButtonClass =
  "rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50";
const secondaryButtonClass =
  "rounded-md border border-slate-300 bg-white px-4 py-2 font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50";

function Modal({
  titleId,
  title,
  busy,
  onClose,
  children,
}: {
  titleId: string;
  title: string;
  busy: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [busy, onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/50 p-4 sm:items-center"
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      onClick={(event) => {
        if (event.target === event.currentTarget && !busy) {
          onClose();
        }
      }}
    >
      <div className="max-h-[90vh] w-full max-w-md overflow-y-auto rounded-lg bg-white p-5 shadow-xl">
        <h3 id={titleId} className="text-lg font-semibold text-slate-900">
          {title}
        </h3>
        {children}
      </div>
    </div>
  );
}

/**
 * Citizen verification actions on the details page (Step 6): verify or
 * reopen a RESOLVED complaint, and add feedback to a CLOSED complaint that
 * has none. Rendered only for citizens — the backend scopes citizens to
 * their own complaints, so a citizen viewer is the owner — and it
 * re-checks ownership and status transitions on every call.
 */
export default function CitizenActionPanel({ complaint, onUpdated }: CitizenActionPanelProps) {
  const [modal, setModal] = useState<ModalKind | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [verifyRating, setVerifyRating] = useState<number | null>(null);
  const [verifyComments, setVerifyComments] = useState("");

  const [reopenReason, setReopenReason] = useState("");
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [photoError, setPhotoError] = useState<string | null>(null);

  const [feedbackRating, setFeedbackRating] = useState<number | null>(null);
  const [feedbackComments, setFeedbackComments] = useState("");

  // Revoke photo preview URLs when the panel unmounts.
  const photosRef = useRef<Photo[]>([]);
  photosRef.current = photos;
  useEffect(
    () => () => {
      for (const photo of photosRef.current) {
        URL.revokeObjectURL(photo.previewUrl);
      }
    },
    [],
  );

  const { status } = complaint;
  const canVerifyOrReopen = status === "RESOLVED";
  const canAddFeedback = status === "CLOSED" && complaint.feedback === null;

  const verifyCommentsNeedRating = verifyComments.trim().length > 0 && verifyRating === null;
  const reopenReasonLength = reopenReason.trim().length;
  const reopenValid = reopenReasonLength >= REASON_MIN;

  const openModal = (kind: ModalKind) => {
    setError(null);
    setModal(kind);
  };

  const closeModal = () => {
    setError(null);
    setModal(null);
  };

  const addPhotos = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const problems: string[] = [];
    const accepted: Photo[] = [];
    for (const file of Array.from(files)) {
      if (!ACCEPTED_TYPES.includes(file.type)) {
        problems.push(`"${file.name}" is not a JPEG, PNG or WebP image.`);
      } else if (file.size > MAX_PHOTO_BYTES) {
        problems.push(`"${file.name}" is larger than 5 MB.`);
      } else if (photos.length + accepted.length >= MAX_PHOTOS) {
        problems.push(`You can attach at most ${MAX_PHOTOS} photos.`);
        break;
      } else {
        accepted.push({ file, previewUrl: URL.createObjectURL(file) });
      }
    }
    if (accepted.length > 0) {
      setPhotos((prev) => [...prev, ...accepted]);
    }
    setPhotoError(problems.length > 0 ? problems.join(" ") : null);
  };

  const removePhoto = (index: number) => {
    setPhotos((prev) => {
      const removed = prev[index];
      if (removed) URL.revokeObjectURL(removed.previewUrl);
      return prev.filter((_, i) => i !== index);
    });
  };

  const handleVerify = async (event: FormEvent) => {
    event.preventDefault();
    if (verifyCommentsNeedRating) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await verifyComplaint(complaint.complaint_id, {
        ...(verifyRating !== null ? { rating: verifyRating } : {}),
        ...(verifyComments.trim() ? { comments: verifyComments } : {}),
      });
      setMessage(
        `Thank you — ${updated.reference} is verified and closed.` +
          (updated.feedback ? " Your feedback has been recorded." : ""),
      );
      setVerifyRating(null);
      setVerifyComments("");
      setModal(null);
      onUpdated(updated);
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not verify this resolution."));
    } finally {
      setBusy(false);
    }
  };

  const handleReopen = async (event: FormEvent) => {
    event.preventDefault();
    if (!reopenValid) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await reopenComplaint(
        complaint.complaint_id,
        reopenReason,
        photos.map((photo) => photo.file),
      );
      setMessage(
        `${updated.reference} has been reopened. The department officer will review it and reassign it.`,
      );
      setReopenReason("");
      for (const photo of photos) URL.revokeObjectURL(photo.previewUrl);
      setPhotos([]);
      setPhotoError(null);
      setModal(null);
      onUpdated(updated);
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not reopen this complaint."));
    } finally {
      setBusy(false);
    }
  };

  const handleFeedback = async (event: FormEvent) => {
    event.preventDefault();
    if (feedbackRating === null) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await addFeedback(
        complaint.complaint_id,
        feedbackRating,
        feedbackComments,
      );
      setMessage("Thank you — your feedback has been recorded.");
      setFeedbackRating(null);
      setFeedbackComments("");
      setModal(null);
      onUpdated(updated);
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not save your feedback."));
    } finally {
      setBusy(false);
    }
  };

  const modalError = error && (
    <p className="mt-3 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
      {error}
    </p>
  );

  const modalButtons = (submitLabel: string, busyLabel: string, submitDisabled: boolean) => (
    <div className="mt-4 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
      <button
        type="button"
        disabled={busy}
        onClick={closeModal}
        className={`${secondaryButtonClass} w-full sm:w-auto`}
      >
        Cancel
      </button>
      <button
        type="submit"
        disabled={busy || submitDisabled}
        className={`${primaryButtonClass} w-full sm:w-auto`}
      >
        {busy ? busyLabel : submitLabel}
      </button>
    </div>
  );

  if (!canVerifyOrReopen && !canAddFeedback && !message) {
    return null;
  }

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
      {message && (
        <p
          className="rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
          role="status"
        >
          {message}
        </p>
      )}
      {error && modal === null && (
        <p className="mt-3 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
          {error}
        </p>
      )}

      {canVerifyOrReopen && (
        <>
          <h2 className={`text-lg font-semibold text-slate-900 ${message ? "mt-4" : ""}`}>
            Verify the resolution
          </h2>
          <p className="mt-1 text-sm text-slate-600">
            The field worker has marked this complaint resolved. Compare the before and after
            photos above — verify it if the problem is fixed, or reopen it if it is not.
          </p>
          <div className="mt-4 flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              disabled={busy}
              onClick={() => openModal("verify")}
              className="w-full rounded-md bg-emerald-600 px-4 py-2 font-medium text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
            >
              Verify resolution
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => openModal("reopen")}
              className="w-full rounded-md border border-orange-300 bg-white px-4 py-2 font-medium text-orange-700 hover:bg-orange-50 disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
            >
              Reopen complaint
            </button>
          </div>
        </>
      )}

      {canAddFeedback && (
        <>
          <h2 className={`text-lg font-semibold text-slate-900 ${message ? "mt-4" : ""}`}>
            Share feedback
          </h2>
          <p className="mt-1 text-sm text-slate-600">
            This complaint is closed. How was the resolution handled?
          </p>
          <button
            type="button"
            disabled={busy}
            onClick={() => openModal("feedback")}
            className={`${primaryButtonClass} mt-4 w-full sm:w-auto`}
          >
            Add feedback
          </button>
        </>
      )}

      {modal === "verify" && (
        <Modal
          titleId="verify-title"
          title={`Verify ${complaint.reference}?`}
          busy={busy}
          onClose={closeModal}
        >
          <p className="mt-1 text-sm text-slate-600">
            Verifying confirms the problem is fixed and closes the complaint. You can optionally
            rate the resolution.
          </p>
          {modalError}
          <form onSubmit={(event) => void handleVerify(event)}>
            <div className="mt-4">
              <span className={labelClass}>Rating (optional)</span>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <StarRating
                  value={verifyRating}
                  onChange={setVerifyRating}
                  label="Rating for this resolution"
                />
                {verifyRating !== null && (
                  <>
                    <span className="text-sm text-slate-600">{verifyRating} / 5</span>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => setVerifyRating(null)}
                      className="text-sm font-medium text-slate-600 underline hover:text-slate-900 disabled:opacity-50"
                    >
                      Clear
                    </button>
                  </>
                )}
              </div>
            </div>
            <label className={`${labelClass} mt-4`}>
              Comments (optional)
              <textarea
                value={verifyComments}
                rows={3}
                maxLength={TEXT_MAX}
                disabled={busy}
                onChange={(event) => setVerifyComments(event.target.value)}
                placeholder="How was the resolution handled?"
                className={inputClass}
              />
            </label>
            {verifyCommentsNeedRating && (
              <p className="mt-1 text-sm text-red-700" role="alert">
                Please choose a star rating to add comments, or clear the comments.
              </p>
            )}
            {modalButtons("Verify and close", "Verifying…", verifyCommentsNeedRating)}
          </form>
        </Modal>
      )}

      {modal === "reopen" && (
        <Modal
          titleId="reopen-title"
          title={`Reopen ${complaint.reference}?`}
          busy={busy}
          onClose={closeModal}
        >
          <p className="mt-1 text-sm text-slate-600">
            Tell the department why the problem is not fixed. The complaint goes back to the
            officer for review and reassignment.
          </p>
          {modalError}
          <form onSubmit={(event) => void handleReopen(event)}>
            <label className={`${labelClass} mt-4`}>
              Reason (at least {REASON_MIN} characters)
              <textarea
                value={reopenReason}
                rows={4}
                maxLength={TEXT_MAX}
                disabled={busy}
                onChange={(event) => setReopenReason(event.target.value)}
                placeholder="What is still wrong?"
                className={inputClass}
              />
            </label>
            <div className="mt-1 flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs text-slate-500">
                {reopenReasonLength > 0 && reopenReasonLength < REASON_MIN
                  ? `At least ${REASON_MIN} characters (${REASON_MIN - reopenReasonLength} more).`
                  : "Shown to the officer reviewing the reopened complaint."}
              </p>
              <p className="text-xs text-slate-500">
                {reopenReason.length}/{TEXT_MAX}
              </p>
            </div>

            <div className="mt-4">
              <h4 className={labelClass}>
                Evidence photos{" "}
                <span className="font-normal text-slate-500">
                  (optional, up to {MAX_PHOTOS}, JPEG/PNG/WebP, max 5 MB each)
                </span>
              </h4>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                multiple
                aria-label="Add evidence photos"
                disabled={busy}
                onChange={(event) => {
                  addPhotos(event.target.files);
                  event.target.value = "";
                }}
                className="mt-2 block w-full text-sm text-slate-700 file:mr-3 file:rounded-md file:border file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:font-medium file:text-slate-700 hover:file:bg-slate-100 disabled:opacity-50"
              />
              {photoError && (
                <p className="mt-1 text-sm text-red-700" role="alert">
                  {photoError}
                </p>
              )}
              {photos.length > 0 && (
                <ul className="mt-3 grid grid-cols-3 gap-3">
                  {photos.map((photo, index) => (
                    <li key={photo.previewUrl} className="relative">
                      <img
                        src={photo.previewUrl}
                        alt={`Evidence photo ${index + 1}: ${photo.file.name}`}
                        className="h-24 w-full rounded-md object-cover"
                      />
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => removePhoto(index)}
                        aria-label={`Remove evidence photo ${index + 1}`}
                        className="absolute right-1 top-1 rounded-full bg-slate-900/80 px-2 py-0.5 text-xs font-medium text-white hover:bg-slate-900 disabled:opacity-50"
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {modalButtons("Reopen complaint", "Reopening…", !reopenValid)}
          </form>
        </Modal>
      )}

      {modal === "feedback" && (
        <Modal
          titleId="feedback-title"
          title={`Feedback for ${complaint.reference}`}
          busy={busy}
          onClose={closeModal}
        >
          <p className="mt-1 text-sm text-slate-600">
            Rate how this complaint was resolved. Feedback can be added once.
          </p>
          {modalError}
          <form onSubmit={(event) => void handleFeedback(event)}>
            <div className="mt-4">
              <span className={labelClass}>Rating (required)</span>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <StarRating
                  value={feedbackRating}
                  onChange={setFeedbackRating}
                  label="Rating for this resolution"
                />
                {feedbackRating !== null && (
                  <span className="text-sm text-slate-600">{feedbackRating} / 5</span>
                )}
              </div>
              {feedbackRating === null && (
                <p className="mt-1 text-xs text-slate-500">Choose 1–5 stars.</p>
              )}
            </div>
            <label className={`${labelClass} mt-4`}>
              Comments (optional)
              <textarea
                value={feedbackComments}
                rows={3}
                maxLength={TEXT_MAX}
                disabled={busy}
                onChange={(event) => setFeedbackComments(event.target.value)}
                placeholder="Anything else about the resolution?"
                className={inputClass}
              />
            </label>
            {modalButtons("Submit feedback", "Submitting…", feedbackRating === null)}
          </form>
        </Modal>
      )}
    </section>
  );
}
