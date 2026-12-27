import type {
  Category,
  Complaint,
  ComplaintDetail,
  ComplaintStatus,
  DepartmentWorker,
  DuplicateCandidate,
  HistoryItem,
  Paginated,
} from "../types/complaints";
import api from "./api";

export async function fetchCategories(): Promise<Category[]> {
  const response = await api.get<Paginated<Category>>("/categories", {
    params: { page: 1, page_size: 100 },
  });
  return response.data.items;
}

export async function checkDuplicates(params: {
  category_id: number;
  latitude: number;
  longitude: number;
}): Promise<DuplicateCandidate[]> {
  const response = await api.get<Paginated<DuplicateCandidate>>("/complaints/check-duplicates", {
    params: { ...params, page: 1, page_size: 50 },
  });
  return response.data.items;
}

export interface CreateComplaintPayload {
  title: string;
  description: string;
  category_id: number;
  latitude: number;
  longitude: number;
  address_landmark?: string;
  link_to_complaint_id?: number;
  images: File[];
}

export async function createComplaint(payload: CreateComplaintPayload): Promise<ComplaintDetail> {
  const form = new FormData();
  form.append("title", payload.title);
  form.append("description", payload.description);
  form.append("category_id", String(payload.category_id));
  form.append("latitude", String(payload.latitude));
  form.append("longitude", String(payload.longitude));
  if (payload.address_landmark) {
    form.append("address_landmark", payload.address_landmark);
  }
  if (payload.link_to_complaint_id !== undefined) {
    form.append("link_to_complaint_id", String(payload.link_to_complaint_id));
  }
  for (const image of payload.images) {
    form.append("images", image);
  }
  const response = await api.post<ComplaintDetail>("/complaints", form);
  return response.data;
}

export interface ListComplaintsParams {
  page?: number;
  page_size?: number;
  /** Repeatable status filter. */
  status?: ComplaintStatus[];
  category_id?: number;
  is_overdue?: boolean;
  search?: string;
  unrouted?: boolean;
  /** Worker only (Step 5): only complaints currently assigned to the caller. */
  current_only?: boolean;
}

export async function listComplaints(
  params: ListComplaintsParams = {},
): Promise<Paginated<Complaint>> {
  const query = new URLSearchParams();
  query.set("page", String(params.page ?? 1));
  query.set("page_size", String(params.page_size ?? 10));
  for (const status of params.status ?? []) {
    query.append("status", status);
  }
  if (params.category_id !== undefined) {
    query.set("category_id", String(params.category_id));
  }
  if (params.is_overdue !== undefined) {
    query.set("is_overdue", String(params.is_overdue));
  }
  if (params.search) {
    query.set("search", params.search);
  }
  if (params.unrouted) {
    query.set("unrouted", "true");
  }
  if (params.current_only) {
    query.set("current_only", "true");
  }
  const response = await api.get<Paginated<Complaint>>("/complaints", { params: query });
  return response.data;
}

export async function getComplaint(complaintId: number): Promise<ComplaintDetail> {
  const response = await api.get<ComplaintDetail>(`/complaints/${complaintId}`);
  return response.data;
}

export async function getComplaintHistory(complaintId: number): Promise<Paginated<HistoryItem>> {
  const response = await api.get<Paginated<HistoryItem>>(`/complaints/${complaintId}/history`, {
    params: { page: 1, page_size: 100 },
  });
  return response.data;
}

/** Admin routing fix: assign an unrouted complaint to a department. */
export async function routeDepartment(
  complaintId: number,
  departmentId: number,
): Promise<ComplaintDetail> {
  const response = await api.patch<ComplaintDetail>(`/complaints/${complaintId}/department`, {
    department_id: departmentId,
  });
  return response.data;
}

/** Images require the Bearer token, so they are fetched as blobs. */
export async function fetchImageBlob(imageId: number): Promise<Blob> {
  const response = await api.get<Blob>(`/images/${imageId}`, { responseType: "blob" });
  return response.data;
}

/** Active workers in the signed-in officer's department (Step 4). */
export async function fetchMyWorkers(): Promise<DepartmentWorker[]> {
  const response = await api.get<Paginated<DepartmentWorker>>("/departments/me/workers");
  return response.data.items;
}

/** Officer assign/reassign (Step 4). Returns the updated detail. */
export async function assignComplaint(
  complaintId: number,
  workerId: number,
  note?: string,
): Promise<ComplaintDetail> {
  const response = await api.post<ComplaintDetail>(`/complaints/${complaintId}/assign`, {
    worker_id: workerId,
    ...(note?.trim() ? { note: note.trim() } : {}),
  });
  return response.data;
}

/** Worker starts work on an assigned complaint (Step 5). ASSIGNED -> IN_PROGRESS. */
export async function startComplaint(
  complaintId: number,
  note?: string,
): Promise<ComplaintDetail> {
  const response = await api.post<ComplaintDetail>(`/complaints/${complaintId}/start`, {
    ...(note?.trim() ? { note: note.trim() } : {}),
  });
  return response.data;
}

/** Worker adds a progress note (Step 5); returns the new timeline item. */
export async function addWorkNote(complaintId: number, note: string): Promise<HistoryItem> {
  const response = await api.post<HistoryItem>(`/complaints/${complaintId}/notes`, {
    note: note.trim(),
  });
  return response.data;
}

/**
 * Worker submits a resolution with after-photo evidence (Step 5).
 * IN_PROGRESS only; 1-5 images. Returns the updated detail.
 */
export async function resolveComplaint(
  complaintId: number,
  resolutionNotes: string,
  images: File[],
): Promise<ComplaintDetail> {
  const form = new FormData();
  form.append("resolution_notes", resolutionNotes.trim());
  for (const image of images) {
    form.append("images", image);
  }
  const response = await api.post<ComplaintDetail>(`/complaints/${complaintId}/resolve`, form);
  return response.data;
}

/**
 * Citizen verifies a resolution (Step 6). RESOLVED only; closes the
 * complaint. Rating/comments are optional, but comments require a rating
 * (the backend returns 422 otherwise). Returns the updated detail.
 */
export async function verifyComplaint(
  complaintId: number,
  payload: { rating?: number; comments?: string } = {},
): Promise<ComplaintDetail> {
  const body: { rating?: number; comments?: string } = {};
  if (payload.rating !== undefined) {
    body.rating = payload.rating;
  }
  if (payload.comments?.trim()) {
    body.comments = payload.comments.trim();
  }
  const response = await api.post<ComplaintDetail>(`/complaints/${complaintId}/verify`, body);
  return response.data;
}

/**
 * Citizen reopens a resolved complaint (Step 6) with a required reason
 * (>= 10 chars) and 0-5 optional evidence photos. Returns the updated detail.
 */
export async function reopenComplaint(
  complaintId: number,
  reason: string,
  images: File[] = [],
): Promise<ComplaintDetail> {
  const form = new FormData();
  form.append("reason", reason.trim());
  for (const image of images) {
    form.append("images", image);
  }
  const response = await api.post<ComplaintDetail>(`/complaints/${complaintId}/reopen`, form);
  return response.data;
}

/**
 * Citizen adds feedback to a CLOSED complaint that has none yet (Step 6).
 * Rating is required; comments are optional. Returns the updated detail.
 */
export async function addFeedback(
  complaintId: number,
  rating: number,
  comments?: string,
): Promise<ComplaintDetail> {
  const response = await api.post<ComplaintDetail>(`/complaints/${complaintId}/feedback`, {
    rating,
    ...(comments?.trim() ? { comments: comments.trim() } : {}),
  });
  return response.data;
}

/** Officer reject with a required reason (Step 4). */
export async function rejectComplaint(
  complaintId: number,
  reason: string,
): Promise<ComplaintDetail> {
  const response = await api.post<ComplaintDetail>(`/complaints/${complaintId}/reject`, {
    reason: reason.trim(),
  });
  return response.data;
}
