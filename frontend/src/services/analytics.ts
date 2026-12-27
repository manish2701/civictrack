import type {
  AnalyticsSummary,
  CategoryCount,
  DepartmentCount,
  MapPoint,
  PublicStats,
  TrendDay,
  WorkerPerformance,
} from "../types/analytics";
import api from "./api";

export async function fetchAnalyticsSummary(days = 30): Promise<AnalyticsSummary> {
  const response = await api.get<AnalyticsSummary>("/analytics/summary", {
    params: { days },
  });
  return response.data;
}

export async function fetchByCategory(): Promise<CategoryCount[]> {
  const response = await api.get<CategoryCount[]>("/analytics/by-category");
  return response.data;
}

/** Officer (own department) and admin (all) only; others get 403. */
export async function fetchByDepartment(): Promise<DepartmentCount[]> {
  const response = await api.get<DepartmentCount[]>("/analytics/by-department");
  return response.data;
}

export async function fetchTrend(days = 30): Promise<TrendDay[]> {
  const response = await api.get<TrendDay[]>("/analytics/trend", { params: { days } });
  return response.data;
}

/** Officer (own department) and admin (all) only; others get 403. */
export async function fetchWorkerPerformance(): Promise<WorkerPerformance[]> {
  const response = await api.get<WorkerPerformance[]>("/analytics/workers");
  return response.data;
}

/** Officer/admin complaint map points (scoped, capped server-side). */
export async function fetchMapPoints(limit = 500): Promise<MapPoint[]> {
  const response = await api.get<MapPoint[]>("/analytics/map", { params: { limit } });
  return response.data;
}

/** Public aggregates for the landing page; no auth required. */
export async function fetchPublicStats(): Promise<PublicStats> {
  const response = await api.get<PublicStats>("/public/stats");
  return response.data;
}
