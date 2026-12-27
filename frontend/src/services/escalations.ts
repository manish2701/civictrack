/** SLA escalation API calls (Step 8). Officer and admin roles only. */

import type { Escalation, Paginated } from "../types/complaints";
import api from "./api";

export interface ListEscalationsParams {
  page?: number;
  page_size?: number;
  /** true = active only, false = resolved only, omitted = all. */
  active?: boolean;
  /** Admin only: restrict to one department. */
  department_id?: number;
}

/**
 * Escalations in scope: officers see their own department, admins see all
 * (optionally filtered by department).
 */
export async function listEscalations(
  params: ListEscalationsParams = {},
): Promise<Paginated<Escalation>> {
  const query: Record<string, string | number> = {
    page: params.page ?? 1,
    page_size: params.page_size ?? 10,
  };
  if (params.active !== undefined) {
    query.active = String(params.active);
  }
  if (params.department_id !== undefined) {
    query.department_id = params.department_id;
  }
  const response = await api.get<Paginated<Escalation>>("/escalations", {
    params: query,
  });
  return response.data;
}
