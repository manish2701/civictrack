/** Complaint domain types matching the API contract (see plan §5–6). */

export type ComplaintStatus =
  | "SUBMITTED"
  | "ASSIGNED"
  | "IN_PROGRESS"
  | "RESOLVED"
  | "VERIFIED"
  | "CLOSED"
  | "REOPENED"
  | "REJECTED";

export const ALL_STATUSES: ComplaintStatus[] = [
  "SUBMITTED",
  "ASSIGNED",
  "IN_PROGRESS",
  "RESOLVED",
  "VERIFIED",
  "CLOSED",
  "REOPENED",
  "REJECTED",
];

export const STATUS_LABELS: Record<ComplaintStatus, string> = {
  SUBMITTED: "Submitted",
  ASSIGNED: "Assigned",
  IN_PROGRESS: "In progress",
  RESOLVED: "Resolved",
  VERIFIED: "Verified",
  CLOSED: "Closed",
  REOPENED: "Reopened",
  REJECTED: "Rejected",
};

export interface Paginated<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface Category {
  category_id: number;
  category_name: string;
  department_id: number | null;
  department_name: string | null;
  sla_hours: number;
  is_active: boolean;
}

export interface DepartmentOption {
  department_id: number;
  department_name: string;
}

export interface DuplicateCandidate {
  complaint_id: number;
  reference: string;
  title: string;
  status: ComplaintStatus;
  category_id: number;
  category_name: string;
  distance_m: number;
  created_at: string;
  thumbnail_image_id: number | null;
  /**
   * Not in the Step 3 contract; typed as optional so the wizard can draw
   * numbered map markers if the backend ever includes coordinates.
   */
  latitude?: number;
  longitude?: number;
}

export interface ComplaintImage {
  image_id: number;
  image_type: string;
  uploaded_by: number;
  uploaded_at: string;
}

export interface LinkedTo {
  complaint_id: number;
  reference: string;
  status: ComplaintStatus;
}

export interface CurrentAssignment {
  assignment_id: number;
  officer_id: number;
  officer_name: string;
  worker_id: number;
  worker_name: string;
  assigned_at: string;
}

/** Timeline entry kind (Step 5): a status change or a worker work note. */
export type TimelineItemType = "STATUS" | "NOTE";

/**
 * One timeline entry. STATUS items carry history_id + new_status; NOTE
 * items (worker work notes, Step 5) carry note_id, a null new_status, and
 * the note text in remarks.
 */
export interface HistoryItem {
  item_type: TimelineItemType;
  history_id: number | null;
  note_id: number | null;
  old_status: ComplaintStatus | null;
  new_status: ComplaintStatus | null;
  remarks: string | null;
  updated_at: string;
  actor_id: number | null;
  actor_name: string | null;
  actor_role: string | null;
}

export interface Complaint {
  complaint_id: number;
  reference: string;
  title: string;
  description: string;
  address_landmark: string | null;
  latitude: number;
  longitude: number;
  status: ComplaintStatus;
  category_id: number;
  category_name: string;
  department_id: number | null;
  department_name: string | null;
  sla_deadline: string;
  is_overdue: boolean;
  reopen_count: number;
  /** Reason from the most recent reopen (Step 6); null if never reopened. */
  latest_reopen_reason: string | null;
  created_at: string;
  updated_at: string;
  linked_to: LinkedTo | null;
  linked_reports_count: number;
  images: ComplaintImage[];
  current_assignment: CurrentAssignment | null;
}

export interface AssignmentRecord {
  assignment_id: number;
  officer_id: number;
  officer_name: string;
  worker_id: number;
  worker_name: string;
  assigned_at: string;
  is_current: boolean;
}

export interface LinkedReport {
  complaint_id: number;
  reference: string;
  status: ComplaintStatus;
}

/**
 * SLA escalation (Step 8). An escalation is created when a complaint passes
 * its SLA deadline and resolved when it leaves the overdue state. The
 * detail fields below are populated only for officer/admin viewers;
 * citizen/worker viewers get null / [].
 */
export interface ActiveEscalation {
  id: number;
  escalated_at: string;
  sla_deadline: string;
  overdue_by_hours: number;
}

export interface EscalationHistoryItem {
  id: number;
  escalated_at: string;
  sla_deadline: string;
  overdue_by_hours: number;
  resolved_at: string | null;
  resolved_by_name: string | null;
  is_active: boolean;
}

/** One row of GET /escalations (officer: own department; admin: all). */
export interface Escalation {
  id: number;
  complaint_id: number;
  complaint_reference: string;
  complaint_title: string;
  complaint_status: ComplaintStatus;
  department_id: number;
  department_name: string;
  category_name: string;
  current_worker_name: string | null;
  escalated_at: string;
  sla_deadline: string;
  overdue_by_hours: number;
  resolved_at: string | null;
  resolved_by_name: string | null;
  is_active: boolean;
  reopen_count: number;
}

/** Citizen feedback on a closed complaint (Step 6). */
export interface ComplaintFeedback {
  feedback_id: number;
  rating: number;
  comments: string | null;
  created_at: string;
}

export interface ComplaintDetail extends Complaint {
  timeline: HistoryItem[];
  /**
   * Feedback left at verification or after closing (Step 6). Null when no
   * feedback exists yet — and always null for worker viewers.
   */
  feedback: ComplaintFeedback | null;
  /** Reporter name only (never email/phone); null for worker viewers. */
  reporter_name: string | null;
  assignments: AssignmentRecord[];
  linked_reports: LinkedReport[];
  /** Active SLA escalation (Step 8); officer/admin only, else null. */
  active_escalation: ActiveEscalation | null;
  /** Full escalation history (Step 8); officer/admin only, else []. */
  escalation_history: EscalationHistoryItem[];
}

export interface DepartmentWorker {
  user_id: number;
  name: string;
  department_id: number;
}
