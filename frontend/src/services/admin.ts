/** Administrator configuration API calls (Step 7). Admin role only. */

import type { AuditLogEntry, Department } from "../types/admin";
import type { User, UserRole } from "../types/auth";
import type { Category, Paginated } from "../types/complaints";
import api from "./api";

// --- Users ------------------------------------------------------------------

export interface ListUsersParams {
  page?: number;
  page_size?: number;
  role?: UserRole;
  department_id?: number;
  is_active?: boolean;
  search?: string;
}

export async function listAdminUsers(
  params: ListUsersParams = {},
): Promise<Paginated<User>> {
  const response = await api.get<Paginated<User>>("/admin/users", {
    params: { page: 1, page_size: 20, ...params },
  });
  return response.data;
}

export interface CreateUserPayload {
  name: string;
  email: string;
  password: string;
  phone?: string;
  role: UserRole;
  department_id?: number;
  is_active: boolean;
}

export async function createAdminUser(payload: CreateUserPayload): Promise<User> {
  const response = await api.post<User>("/admin/users", payload);
  return response.data;
}

export interface UpdateUserPayload {
  name?: string;
  phone?: string | null;
  role?: UserRole;
  department_id?: number | null;
  is_active?: boolean;
}

export async function updateAdminUser(
  userId: number,
  payload: UpdateUserPayload,
): Promise<User> {
  const response = await api.patch<User>(`/admin/users/${userId}`, payload);
  return response.data;
}

// --- Departments --------------------------------------------------------------

export async function listDepartments(
  params: { is_active?: boolean; search?: string } = {},
): Promise<Paginated<Department>> {
  const response = await api.get<Paginated<Department>>("/departments", {
    params: { page: 1, page_size: 100, ...params },
  });
  return response.data;
}

export interface DepartmentPayload {
  department_name: string;
  description?: string | null;
  is_active: boolean;
}

export async function createDepartment(
  payload: DepartmentPayload,
): Promise<Department> {
  const response = await api.post<Department>("/departments", payload);
  return response.data;
}

export async function updateDepartment(
  departmentId: number,
  payload: Partial<DepartmentPayload>,
): Promise<Department> {
  const response = await api.patch<Department>(
    `/departments/${departmentId}`,
    payload,
  );
  return response.data;
}

// --- Categories ---------------------------------------------------------------

/** Admin category list including inactive categories. */
export async function listAdminCategories(): Promise<Category[]> {
  const response = await api.get<Paginated<Category>>("/categories", {
    params: { page: 1, page_size: 100, include_inactive: true },
  });
  return response.data.items;
}

export interface CategoryPayload {
  category_name: string;
  department_id: number | null;
  sla_hours: number;
  is_active: boolean;
}

export async function createCategory(payload: CategoryPayload): Promise<Category> {
  const response = await api.post<Category>("/categories", payload);
  return response.data;
}

export async function updateCategory(
  categoryId: number,
  payload: Partial<CategoryPayload>,
): Promise<Category> {
  const response = await api.patch<Category>(`/categories/${categoryId}`, payload);
  return response.data;
}

// --- Audit log ----------------------------------------------------------------

export interface ListAuditLogParams {
  page?: number;
  page_size?: number;
  action?: string;
  entity_type?: string;
  actor_id?: number;
}

export async function listAuditLog(
  params: ListAuditLogParams = {},
): Promise<Paginated<AuditLogEntry>> {
  const response = await api.get<Paginated<AuditLogEntry>>("/admin/audit-log", {
    params: { page: 1, page_size: 20, ...params },
  });
  return response.data;
}
