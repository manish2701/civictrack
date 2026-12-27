import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import AuthImage from "../components/AuthImage";
import MapPicker, { type LatLng } from "../components/MapPicker";
import MapView from "../components/MapView";
import StatusBadge from "../components/StatusBadge";
import AppLayout from "../layouts/AppLayout";
import { getApiErrorMessage } from "../services/api";
import { checkDuplicates, createComplaint, fetchCategories } from "../services/complaints";
import type { Category, ComplaintDetail, DuplicateCandidate } from "../types/complaints";
import { formatCoordinates, formatDate, formatDistance } from "../utils/format";

const MAX_PHOTOS = 5;
const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp"];
const STEP_LABELS = ["Details", "Location & photos", "Possible duplicates", "Review"];

interface Photo {
  file: File;
  previewUrl: string;
}

type DuplicateState =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "done"; items: DuplicateCandidate[] }
  | { kind: "error" };

type LinkChoice =
  | { kind: "separate" }
  | { kind: "link"; complaintId: number; reference: string }
  | null;

const inputClass =
  "w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:outline-none";
const labelClass = "block text-sm font-medium text-slate-800";
const errorClass = "mt-1 text-sm text-red-700";
const primaryButtonClass =
  "rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50";
const secondaryButtonClass =
  "rounded-md border border-slate-300 bg-white px-4 py-2 font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50";

export default function ReportComplaintPage() {
  const [step, setStep] = useState(1);

  // Step 1: details
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [categories, setCategories] = useState<Category[]>([]);
  const [categoriesState, setCategoriesState] = useState<"loading" | "ready" | "error">("loading");
  const [categoryId, setCategoryId] = useState<number | null>(null);

  // Step 2: location & photos
  const [location, setLocation] = useState<LatLng | null>(null);
  const [landmark, setLandmark] = useState("");
  const [photos, setPhotos] = useState<Photo[]>([]);

  // Step 3: duplicates
  const [duplicates, setDuplicates] = useState<DuplicateState>({ kind: "idle" });
  const [selectedDuplicateId, setSelectedDuplicateId] = useState<number | null>(null);
  const [linkChoice, setLinkChoice] = useState<LinkChoice>(null);
  const checkedKeyRef = useRef<string | null>(null);

  // Step 4: submit
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState<ComplaintDetail | null>(null);

  const [errors, setErrors] = useState<Record<string, string>>({});

  const selectedCategory = categories.find((c) => c.category_id === categoryId) ?? null;

  const loadCategories = () => {
    setCategoriesState("loading");
    fetchCategories()
      .then((items) => {
        setCategories(items.filter((category) => category.is_active));
        setCategoriesState("ready");
      })
      .catch(() => setCategoriesState("error"));
  };

  useEffect(loadCategories, []);

  // Revoke photo preview URLs when the page unmounts.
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

  const clearError = (field: string) =>
    setErrors((prev) => {
      if (!(field in prev)) return prev;
      const next = { ...prev };
      delete next[field];
      return next;
    });

  const validateStep1 = (): boolean => {
    const next: Record<string, string> = {};
    if (title.trim().length < 3 || title.trim().length > 120) {
      next.title = "Title must be between 3 and 120 characters.";
    }
    if (description.trim().length < 10 || description.trim().length > 2000) {
      next.description = "Description must be between 10 and 2000 characters.";
    }
    if (categoryId === null) {
      next.category = "Choose a category.";
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const validateStep2 = (): boolean => {
    const next: Record<string, string> = {};
    if (!location) {
      next.location = "Place the pin at the problem location.";
    }
    if (landmark.trim().length > 255) {
      next.landmark = "Landmark must be at most 255 characters.";
    }
    if (photos.length < 1) {
      next.photos = "Add at least one photo of the problem.";
    } else if (photos.length > MAX_PHOTOS) {
      next.photos = `Add at most ${MAX_PHOTOS} photos.`;
    }
    setErrors(next);
    return Object.keys(next).length === 0;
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
      clearError("photos");
    }
    if (problems.length > 0) {
      setErrors((prev) => ({ ...prev, photos: problems.join(" ") }));
    }
  };

  const removePhoto = (index: number) => {
    setPhotos((prev) => {
      const removed = prev[index];
      if (removed) URL.revokeObjectURL(removed.previewUrl);
      return prev.filter((_, i) => i !== index);
    });
  };

  /**
   * Enter step 3 and run the duplicate check (skipped if the same
   * category + location was already checked). No matches — or a check
   * that already resolved empty — auto-skips straight to review.
   */
  const goToDuplicates = () => {
    if (categoryId === null || !location) return;
    const key = `${categoryId}:${location.latitude.toFixed(6)}:${location.longitude.toFixed(6)}`;
    if (checkedKeyRef.current === key) {
      if (duplicates.kind === "done" && duplicates.items.length === 0) {
        setStep(4);
      } else {
        setStep(3);
      }
      return;
    }
    checkedKeyRef.current = key;
    setSelectedDuplicateId(null);
    setLinkChoice(null);
    setDuplicates({ kind: "loading" });
    setStep(3);
    checkDuplicates({
      category_id: categoryId,
      latitude: location.latitude,
      longitude: location.longitude,
    })
      .then((items) => {
        setDuplicates({ kind: "done", items });
        if (items.length === 0) {
          setLinkChoice({ kind: "separate" });
          setStep(4);
        }
      })
      .catch(() => setDuplicates({ kind: "error" }));
  };

  const handleNext = () => {
    if (step === 1 && validateStep1()) {
      setStep(2);
    } else if (step === 2 && validateStep2()) {
      goToDuplicates();
    }
  };

  const handleBack = () => {
    if (step === 4) {
      // Step 3 is auto-skipped when there are no duplicates to review.
      const hasDuplicates = duplicates.kind === "done" && duplicates.items.length > 0;
      setStep(hasDuplicates || duplicates.kind === "error" ? 3 : 2);
    } else if (step > 1) {
      setStep(step - 1);
    }
  };

  const chooseLink = () => {
    if (duplicates.kind !== "done" || selectedDuplicateId === null) return;
    const match = duplicates.items.find((item) => item.complaint_id === selectedDuplicateId);
    if (!match) return;
    setLinkChoice({ kind: "link", complaintId: match.complaint_id, reference: match.reference });
    setStep(4);
  };

  const chooseSeparate = () => {
    setLinkChoice({ kind: "separate" });
    setStep(4);
  };

  const handleSubmit = async () => {
    if (categoryId === null || !location || submitting) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const created = await createComplaint({
        title: title.trim(),
        description: description.trim(),
        category_id: categoryId,
        latitude: location.latitude,
        longitude: location.longitude,
        address_landmark: landmark.trim() || undefined,
        link_to_complaint_id: linkChoice?.kind === "link" ? linkChoice.complaintId : undefined,
        images: photos.map((photo) => photo.file),
      });
      setSubmitted(created);
    } catch (err) {
      setSubmitError(getApiErrorMessage(err, "Could not submit your complaint. Please try again."));
    } finally {
      setSubmitting(false);
    }
  };

  const resetWizard = () => {
    for (const photo of photos) URL.revokeObjectURL(photo.previewUrl);
    setStep(1);
    setTitle("");
    setDescription("");
    setCategoryId(null);
    setLocation(null);
    setLandmark("");
    setPhotos([]);
    setDuplicates({ kind: "idle" });
    setSelectedDuplicateId(null);
    setLinkChoice(null);
    checkedKeyRef.current = null;
    setSubmitError(null);
    setSubmitted(null);
    setErrors({});
  };

  if (submitted) {
    return (
      <AppLayout>
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-6">
          <h1 className="text-2xl font-bold text-emerald-900">Complaint submitted</h1>
          <p className="mt-2 text-emerald-800">
            Your reference is <span className="font-mono font-bold">{submitted.reference}</span>.
            Keep it to track progress.
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-2 text-sm text-emerald-800">
            <StatusBadge status={submitted.status} />
            <span>
              {submitted.department_name
                ? `Routed to ${submitted.department_name}.`
                : "Awaiting routing to a department."}
            </span>
            {submitted.linked_to && (
              <span>Linked to {submitted.linked_to.reference} as the same issue.</span>
            )}
          </div>
          <div className="mt-5 flex flex-wrap gap-3">
            <Link to={`/complaints/${submitted.complaint_id}`} className={primaryButtonClass}>
              View complaint details
            </Link>
            <Link to="/citizen/complaints" className={secondaryButtonClass}>
              My complaints
            </Link>
            <button type="button" onClick={resetWizard} className={secondaryButtonClass}>
              Report another
            </button>
          </div>
        </div>
      </AppLayout>
    );
  }

  const duplicateMarkers =
    duplicates.kind === "done" && location
      ? duplicates.items.flatMap((item, index) =>
          item.latitude !== undefined && item.longitude !== undefined
            ? [
                {
                  latitude: item.latitude,
                  longitude: item.longitude,
                  label: index + 1,
                  popup: `${item.reference} — ${item.title}`,
                },
              ]
            : [],
        )
      : [];

  return (
    <AppLayout>
      <h1 className="text-3xl font-bold text-slate-900">Report a complaint</h1>

      <ol className="mt-5 flex flex-wrap gap-2" aria-label="Progress">
        {STEP_LABELS.map((label, index) => {
          const stepNumber = index + 1;
          const state = stepNumber === step ? "current" : stepNumber < step ? "done" : "todo";
          return (
            <li
              key={label}
              aria-current={state === "current" ? "step" : undefined}
              className={`rounded-full px-3 py-1 text-xs font-semibold sm:text-sm ${
                state === "current"
                  ? "bg-slate-900 text-white"
                  : state === "done"
                    ? "bg-emerald-100 text-emerald-800"
                    : "bg-slate-100 text-slate-500"
              }`}
            >
              {stepNumber}. {label}
            </li>
          );
        })}
      </ol>

      <section className="mt-5 rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
        {step === 1 && (
          <div className="space-y-4">
            <div>
              <label htmlFor="title" className={labelClass}>
                Title
              </label>
              <input
                id="title"
                value={title}
                maxLength={120}
                onChange={(event) => {
                  setTitle(event.target.value);
                  clearError("title");
                }}
                placeholder="e.g. Large pothole near the bus stop"
                className={`${inputClass} mt-1`}
              />
              <p className="mt-1 text-xs text-slate-500">{title.trim().length}/120 characters</p>
              {errors.title && <p className={errorClass}>{errors.title}</p>}
            </div>
            <div>
              <label htmlFor="description" className={labelClass}>
                Description
              </label>
              <textarea
                id="description"
                value={description}
                rows={5}
                maxLength={2000}
                onChange={(event) => {
                  setDescription(event.target.value);
                  clearError("description");
                }}
                placeholder="Describe the problem, how long it has been there, and any risk it causes."
                className={`${inputClass} mt-1`}
              />
              <p className="mt-1 text-xs text-slate-500">
                {description.trim().length}/2000 characters (minimum 10)
              </p>
              {errors.description && <p className={errorClass}>{errors.description}</p>}
            </div>
            <div>
              <label htmlFor="category" className={labelClass}>
                Category
              </label>
              {categoriesState === "loading" && (
                <p className="mt-1 text-sm text-slate-600">Loading categories…</p>
              )}
              {categoriesState === "error" && (
                <div
                  className="mt-1 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700"
                  role="alert"
                >
                  Could not load categories.{" "}
                  <button type="button" onClick={loadCategories} className="font-medium underline">
                    Try again
                  </button>
                </div>
              )}
              {categoriesState === "ready" && (
                <select
                  id="category"
                  value={categoryId ?? ""}
                  onChange={(event) => {
                    setCategoryId(event.target.value ? Number(event.target.value) : null);
                    clearError("category");
                  }}
                  className={`${inputClass} mt-1`}
                >
                  <option value="">Select a category…</option>
                  {categories.map((category) => (
                    <option key={category.category_id} value={category.category_id}>
                      {category.category_name}
                      {category.department_name ? ` — ${category.department_name}` : ""}
                      {` (SLA ${category.sla_hours}h)`}
                    </option>
                  ))}
                </select>
              )}
              {selectedCategory && (
                <p className="mt-1 text-sm text-slate-600">
                  {selectedCategory.department_name
                    ? `Handled by ${selectedCategory.department_name}. `
                    : "Department will be assigned by an administrator. "}
                  Target resolution within {selectedCategory.sla_hours} hours.
                </p>
              )}
              {errors.category && <p className={errorClass}>{errors.category}</p>}
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="space-y-5">
            <div>
              <h2 className={labelClass}>Location</h2>
              <div className="mt-2">
                <MapPicker
                  value={location}
                  onChange={(point) => {
                    setLocation(point);
                    clearError("location");
                  }}
                />
              </div>
              {errors.location && <p className={errorClass}>{errors.location}</p>}
            </div>
            <div>
              <label htmlFor="landmark" className={labelClass}>
                Address / landmark <span className="font-normal text-slate-500">(optional)</span>
              </label>
              <input
                id="landmark"
                value={landmark}
                maxLength={255}
                onChange={(event) => {
                  setLandmark(event.target.value);
                  clearError("landmark");
                }}
                placeholder="e.g. Opposite the community hall, MG Road"
                className={`${inputClass} mt-1`}
              />
              {errors.landmark && <p className={errorClass}>{errors.landmark}</p>}
            </div>
            <div>
              <h2 className={labelClass}>
                Photos{" "}
                <span className="font-normal text-slate-500">
                  (1–{MAX_PHOTOS}, JPEG/PNG/WebP, max 5 MB each)
                </span>
              </h2>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                multiple
                aria-label="Add photos"
                onChange={(event) => {
                  addPhotos(event.target.files);
                  event.target.value = "";
                }}
                className="mt-2 block w-full text-sm text-slate-700 file:mr-3 file:rounded-md file:border file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:font-medium file:text-slate-700 hover:file:bg-slate-100"
              />
              {errors.photos && <p className={errorClass}>{errors.photos}</p>}
              {photos.length > 0 && (
                <ul className="mt-3 grid grid-cols-3 gap-3 sm:grid-cols-5">
                  {photos.map((photo, index) => (
                    <li key={photo.previewUrl} className="relative">
                      <img
                        src={photo.previewUrl}
                        alt={`Photo ${index + 1}: ${photo.file.name}`}
                        className="h-24 w-full rounded-md object-cover"
                      />
                      <button
                        type="button"
                        onClick={() => removePhoto(index)}
                        aria-label={`Remove photo ${index + 1}`}
                        className="absolute right-1 top-1 rounded-full bg-slate-900/80 px-2 py-0.5 text-xs font-medium text-white hover:bg-slate-900"
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}

        {step === 3 && (
          <div>
            <h2 className="text-lg font-semibold text-slate-900">Possible duplicates</h2>
            {duplicates.kind === "loading" && (
              <p className="mt-3 text-slate-600" aria-live="polite">
                Checking for similar open complaints near your pin…
              </p>
            )}
            {duplicates.kind === "error" && (
              <div className="mt-3 rounded-md bg-amber-50 px-4 py-3 text-amber-800" role="alert">
                <p>
                  We could not check for duplicates right now. You can still submit your report
                  separately.
                </p>
                <button
                  type="button"
                  onClick={chooseSeparate}
                  className={`${primaryButtonClass} mt-3`}
                >
                  Continue and submit separately
                </button>
              </div>
            )}
            {duplicates.kind === "done" && duplicates.items.length > 0 && location && (
              <>
                <p className="mt-2 text-sm text-slate-600">
                  These open {selectedCategory?.category_name ?? ""} complaints are already reported
                  near your pin. If yours is the same issue, link it so the department handles one
                  case; otherwise submit separately.
                </p>
                <div className="mt-4">
                  <MapView
                    latitude={location.latitude}
                    longitude={location.longitude}
                    numberedMarkers={duplicateMarkers}
                  />
                  {duplicateMarkers.length === 0 && (
                    <p className="mt-1 text-xs text-slate-500">
                      Your pin is shown; matching reports are listed below with their distance.
                    </p>
                  )}
                </div>
                <ul className="mt-4 space-y-3">
                  {duplicates.items.map((item, index) => (
                    <li
                      key={item.complaint_id}
                      className={`rounded-lg border p-3 ${
                        selectedDuplicateId === item.complaint_id
                          ? "border-slate-900 bg-slate-50"
                          : "border-slate-200"
                      }`}
                    >
                      <label className="flex cursor-pointer items-start gap-3">
                        <input
                          type="radio"
                          name="duplicate"
                          checked={selectedDuplicateId === item.complaint_id}
                          onChange={() => setSelectedDuplicateId(item.complaint_id)}
                          className="mt-1"
                        />
                        {item.thumbnail_image_id !== null && (
                          <AuthImage
                            imageId={item.thumbnail_image_id}
                            alt={`Photo for ${item.reference}`}
                            className="h-16 w-16 shrink-0 rounded-md object-cover"
                          />
                        )}
                        <span className="min-w-0 flex-1">
                          <span className="flex flex-wrap items-center gap-2">
                            <span className="flex h-6 w-6 items-center justify-center rounded-full bg-amber-700 text-xs font-bold text-white">
                              {index + 1}
                            </span>
                            <span className="font-semibold text-slate-900">{item.title}</span>
                            <StatusBadge status={item.status} />
                          </span>
                          <span className="mt-1 block text-sm text-slate-600">
                            {item.reference} · {item.category_name} ·{" "}
                            {formatDistance(item.distance_m)} · reported{" "}
                            {formatDate(item.created_at)}
                          </span>
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
                <div className="mt-5 flex flex-col gap-3 sm:flex-row">
                  <button
                    type="button"
                    onClick={chooseLink}
                    disabled={selectedDuplicateId === null}
                    className={primaryButtonClass}
                  >
                    Same issue, link my report
                  </button>
                  <button type="button" onClick={chooseSeparate} className={secondaryButtonClass}>
                    Different issue, submit separately
                  </button>
                </div>
                {selectedDuplicateId === null && (
                  <p className="mt-2 text-xs text-slate-500">
                    Select a matching report above to link yours to it.
                  </p>
                )}
              </>
            )}
          </div>
        )}

        {step === 4 && location && (
          <div className="space-y-5">
            <h2 className="text-lg font-semibold text-slate-900">Review and submit</h2>
            {duplicates.kind === "done" && duplicates.items.length === 0 && (
              <p className="rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
                No similar open complaints were found near your pin.
              </p>
            )}
            {linkChoice?.kind === "link" && (
              <p className="rounded-md bg-purple-50 px-3 py-2 text-sm text-purple-800">
                Your report will be linked to {linkChoice.reference} as the same issue.
              </p>
            )}
            <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              <div>
                <dt className="font-medium text-slate-500">Title</dt>
                <dd className="text-slate-900">{title.trim()}</dd>
              </div>
              <div>
                <dt className="font-medium text-slate-500">Category</dt>
                <dd className="text-slate-900">
                  {selectedCategory?.category_name}
                  {selectedCategory?.department_name
                    ? ` · ${selectedCategory.department_name}`
                    : " · department to be assigned"}
                  {selectedCategory ? ` · SLA ${selectedCategory.sla_hours}h` : ""}
                </dd>
              </div>
              <div className="sm:col-span-2">
                <dt className="font-medium text-slate-500">Description</dt>
                <dd className="whitespace-pre-wrap text-slate-900">{description.trim()}</dd>
              </div>
              <div>
                <dt className="font-medium text-slate-500">Location</dt>
                <dd className="text-slate-900">
                  {formatCoordinates(location.latitude, location.longitude)}
                  {landmark.trim() ? ` · ${landmark.trim()}` : ""}
                </dd>
              </div>
              <div>
                <dt className="font-medium text-slate-500">Photos</dt>
                <dd className="text-slate-900">{photos.length} attached</dd>
              </div>
            </dl>
            <MapView latitude={location.latitude} longitude={location.longitude} height="240px" />
            {photos.length > 0 && (
              <ul className="grid grid-cols-3 gap-3 sm:grid-cols-5">
                {photos.map((photo, index) => (
                  <li key={photo.previewUrl}>
                    <img
                      src={photo.previewUrl}
                      alt={`Photo ${index + 1}: ${photo.file.name}`}
                      className="h-24 w-full rounded-md object-cover"
                    />
                  </li>
                ))}
              </ul>
            )}
            {submitError && (
              <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
                {submitError}
              </p>
            )}
          </div>
        )}

        <div className="mt-6 flex flex-wrap justify-between gap-3 border-t border-slate-100 pt-4">
          <button
            type="button"
            onClick={handleBack}
            disabled={step === 1 || submitting}
            className={secondaryButtonClass}
          >
            Back
          </button>
          {step < 3 && (
            <button type="button" onClick={handleNext} className={primaryButtonClass}>
              Next
            </button>
          )}
          {step === 4 && (
            <button
              type="button"
              onClick={() => void handleSubmit()}
              disabled={submitting}
              className={primaryButtonClass}
            >
              {submitting ? "Submitting…" : "Submit complaint"}
            </button>
          )}
        </div>
      </section>
    </AppLayout>
  );
}
