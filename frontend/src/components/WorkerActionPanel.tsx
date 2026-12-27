import { useEffect, useRef, useState, type FormEvent } from "react";

import { useAuth } from "../context/auth-context";
import { getApiErrorMessage } from "../services/api";
import {
  addWorkNote,
  getComplaint,
  resolveComplaint,
  startComplaint,
} from "../services/complaints";
import type { ComplaintDetail } from "../types/complaints";

// Mirrors the report wizard's photo limits (and the backend's).
const MAX_PHOTOS = 5;
const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp"];

const NOTE_MIN = 3;
const NOTE_MAX = 1000;
const RESOLUTION_NOTES_MIN = 10;

interface Photo {
  file: File;
  previewUrl: string;
}

interface WorkerActionPanelProps {
  complaint: ComplaintDetail;
  onUpdated: (complaint: ComplaintDetail) => void;
}

const inputClass =
  "mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none disabled:opacity-50";
const labelClass = "block text-sm font-medium text-slate-700";
const primaryButtonClass =
  "rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50";

/**
 * Worker actions on the details page (Step 5): start work, add progress
 * notes, and submit a resolution with after-photo evidence. Rendered only
 * for workers; a worker who is no longer the current assignee (reassigned
 * away) gets a view-only explanation. The backend re-checks current
 * assignment and status transitions on every call.
 */
export default function WorkerActionPanel({ complaint, onUpdated }: WorkerActionPanelProps) {
  const { user } = useAuth();
  const [busy, setBusy] = useState<"start" | "note" | "resolve" | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [startNote, setStartNote] = useState("");
  const [workNote, setWorkNote] = useState("");
  const [resolutionNotes, setResolutionNotes] = useState("");
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [photoError, setPhotoError] = useState<string | null>(null);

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

  const isCurrentAssignee =
    user !== null && complaint.current_assignment?.worker_id === user.user_id;
  const { status } = complaint;
  const canStart = isCurrentAssignee && status === "ASSIGNED";
  const canAddNote = isCurrentAssignee && (status === "ASSIGNED" || status === "IN_PROGRESS");
  const canResolve = isCurrentAssignee && status === "IN_PROGRESS";

  const workNoteLength = workNote.trim().length;
  const workNoteValid = workNoteLength >= NOTE_MIN && workNoteLength <= NOTE_MAX;
  const resolutionValid =
    resolutionNotes.trim().length >= RESOLUTION_NOTES_MIN && photos.length >= 1;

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

  const handleStart = async (event: FormEvent) => {
    event.preventDefault();
    setBusy("start");
    setError(null);
    setMessage(null);
    try {
      const updated = await startComplaint(complaint.complaint_id, startNote);
      setMessage(`Work started on ${updated.reference}. It is now in progress.`);
      setStartNote("");
      onUpdated(updated);
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not start work on this complaint."));
    } finally {
      setBusy(null);
    }
  };

  const handleAddNote = async (event: FormEvent) => {
    event.preventDefault();
    if (!workNoteValid) return;
    setBusy("note");
    setError(null);
    setMessage(null);
    try {
      await addWorkNote(complaint.complaint_id, workNote);
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not add this work note."));
      setBusy(null);
      return;
    }
    setWorkNote("");
    try {
      // Refetch so the timeline shows the note in server order.
      onUpdated(await getComplaint(complaint.complaint_id));
      setMessage("Work note added to the timeline.");
    } catch {
      setMessage("Work note added. Reload the page to see it in the timeline.");
    } finally {
      setBusy(null);
    }
  };

  const handleResolve = async (event: FormEvent) => {
    event.preventDefault();
    if (!resolutionValid) return;
    setBusy("resolve");
    setError(null);
    setMessage(null);
    try {
      const updated = await resolveComplaint(
        complaint.complaint_id,
        resolutionNotes,
        photos.map((photo) => photo.file),
      );
      setMessage(
        `${updated.reference} marked resolved. The citizen will verify the resolution.`,
      );
      setResolutionNotes("");
      for (const photo of photos) URL.revokeObjectURL(photo.previewUrl);
      setPhotos([]);
      setPhotoError(null);
      onUpdated(updated);
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not submit this resolution."));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="text-lg font-semibold text-slate-900">Worker actions</h2>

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

      {!isCurrentAssignee && (
        <p className="mt-2 text-sm text-slate-600">
          {complaint.current_assignment
            ? `This complaint is currently assigned to ${complaint.current_assignment.worker_name}. You previously worked on it, so you can view it but cannot make changes.`
            : "You are not currently assigned to this complaint, so you can view it but cannot make changes."}
          {status === "RESOLVED" &&
            " It has been marked resolved and is awaiting citizen verification."}
        </p>
      )}

      {isCurrentAssignee && status === "RESOLVED" && (
        <p className="mt-2 text-sm text-slate-600">
          You marked this complaint resolved. It is now awaiting citizen verification — no
          further action is needed unless the citizen reopens it.
        </p>
      )}
      {isCurrentAssignee && status === "VERIFIED" && (
        <p className="mt-2 text-sm text-slate-600">
          The citizen has verified this resolution. This task is complete.
        </p>
      )}
      {isCurrentAssignee && status === "CLOSED" && (
        <p className="mt-2 text-sm text-slate-600">This complaint is closed.</p>
      )}
      {isCurrentAssignee && status === "REOPENED" && (
        <p className="mt-2 text-sm text-slate-600">
          The citizen reopened this complaint. The department officer will review it and
          reassign it before work can continue.
        </p>
      )}
      {isCurrentAssignee &&
        status !== "ASSIGNED" &&
        status !== "IN_PROGRESS" &&
        status !== "RESOLVED" &&
        status !== "VERIFIED" &&
        status !== "CLOSED" &&
        status !== "REOPENED" && (
          <p className="mt-2 text-sm text-slate-600">
            No worker actions are available for this complaint right now.
          </p>
        )}

      {canStart && (
        <form onSubmit={(event) => void handleStart(event)} className="mt-4">
          <p className="text-sm text-slate-600">
            This task is assigned to you. Start work when you reach the site.
          </p>
          <label className={`${labelClass} mt-3`}>
            Note (optional)
            <input
              type="text"
              value={startNote}
              maxLength={500}
              disabled={busy !== null}
              onChange={(event) => setStartNote(event.target.value)}
              placeholder="Shown in the timeline"
              className={inputClass}
            />
          </label>
          <button
            type="submit"
            disabled={busy !== null}
            className={`${primaryButtonClass} mt-3 w-full sm:w-auto`}
          >
            {busy === "start" ? "Starting…" : "Start work"}
          </button>
        </form>
      )}

      {canAddNote && (
        <form
          onSubmit={(event) => void handleAddNote(event)}
          className="mt-4 border-t border-slate-100 pt-4"
        >
          <label className={labelClass}>
            Add a work note
            <textarea
              value={workNote}
              rows={3}
              maxLength={NOTE_MAX}
              disabled={busy !== null}
              onChange={(event) => setWorkNote(event.target.value)}
              placeholder="Progress update, materials used, blockers…"
              className={inputClass}
            />
          </label>
          <div className="mt-1 flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-slate-500">
              {workNoteLength > 0 && workNoteLength < NOTE_MIN
                ? `At least ${NOTE_MIN} characters.`
                : "Shown in the timeline for the citizen and officer."}
            </p>
            <p className="text-xs text-slate-500">
              {workNote.length}/{NOTE_MAX}
            </p>
          </div>
          <button
            type="submit"
            disabled={busy !== null || !workNoteValid}
            className={`${primaryButtonClass} mt-2 w-full sm:w-auto`}
          >
            {busy === "note" ? "Adding note…" : "Add note"}
          </button>
        </form>
      )}

      {canResolve && (
        <form
          onSubmit={(event) => void handleResolve(event)}
          className="mt-4 border-t border-slate-100 pt-4"
        >
          <h3 className="font-semibold text-slate-900">Submit resolution</h3>
          <label className={`${labelClass} mt-3`}>
            Resolution notes (at least {RESOLUTION_NOTES_MIN} characters)
            <textarea
              value={resolutionNotes}
              rows={4}
              disabled={busy !== null}
              onChange={(event) => setResolutionNotes(event.target.value)}
              placeholder="What was done to fix the problem?"
              className={inputClass}
            />
          </label>
          {resolutionNotes.trim().length > 0 &&
            resolutionNotes.trim().length < RESOLUTION_NOTES_MIN && (
              <p className="mt-1 text-xs text-slate-500">
                At least {RESOLUTION_NOTES_MIN} characters.
              </p>
            )}

          <div className="mt-4">
            <h4 className={labelClass}>
              After photos{" "}
              <span className="font-normal text-slate-500">
                (1–{MAX_PHOTOS}, JPEG/PNG/WebP, max 5 MB each)
              </span>
            </h4>
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              multiple
              aria-label="Add after photos"
              disabled={busy !== null}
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
            {photos.length === 0 ? (
              <p className="mt-1 text-xs text-slate-500">
                Add at least one after photo as resolution evidence.
              </p>
            ) : (
              <ul className="mt-3 grid grid-cols-3 gap-3 sm:grid-cols-5">
                {photos.map((photo, index) => (
                  <li key={photo.previewUrl} className="relative">
                    <img
                      src={photo.previewUrl}
                      alt={`After photo ${index + 1}: ${photo.file.name}`}
                      className="h-24 w-full rounded-md object-cover"
                    />
                    <button
                      type="button"
                      disabled={busy !== null}
                      onClick={() => removePhoto(index)}
                      aria-label={`Remove after photo ${index + 1}`}
                      className="absolute right-1 top-1 rounded-full bg-slate-900/80 px-2 py-0.5 text-xs font-medium text-white hover:bg-slate-900 disabled:opacity-50"
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <button
            type="submit"
            disabled={busy !== null || !resolutionValid}
            className={`${primaryButtonClass} mt-4 w-full sm:w-auto`}
          >
            {busy === "resolve" ? "Submitting resolution…" : "Submit resolution"}
          </button>
        </form>
      )}
    </section>
  );
}
