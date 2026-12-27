/** Administrator configuration types (Step 7), matching the API contract. */

export interface Department {
  department_id: number;
  department_name: string;
  description: string | null;
  is_active: boolean;
}

export interface AuditLogEntry {
  log_id: number;
  user_id: number | null;
  actor_name: string | null;
  action: string;
  entity_type: string;
  entity_id: number | null;
  details: Record<string, unknown> | null;
  created_at: string;
}

export const AUDIT_ACTIONS = [
  "user.create",
  "user.update",
  "department.create",
  "department.update",
  "category.create",
  "category.update",
  "complaint.route_department",
] as const;

export const AUDIT_ENTITY_TYPES = [
  "user",
  "department",
  "category",
  "complaint",
] as const;
