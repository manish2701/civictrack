/** Notification + analytics types matching the Step 9 API contract. */

import type { ComplaintStatus } from "./complaints";

export interface AppNotification {
  id: number;
  message: string;
  complaint_id: number | null;
  complaint_reference: string | null;
  is_read: boolean;
  created_at: string;
}

export interface StatusCount {
  status: ComplaintStatus;
  count: number;
}

export interface AnalyticsSummary {
  total: number;
  open_count: number;
  resolved_count: number;
  closed_count: number;
  rejected_count: number;
  overdue_count: number;
  escalated_count: number;
  by_status: StatusCount[];
  period_days: number;
  resolved_in_period: number;
  average_resolution_hours: number | null;
  median_resolution_hours: number | null;
  feedback_count: number;
  average_rating: number | null;
}

export interface CategoryCount {
  category_id: number;
  category_name: string;
  count: number;
  overdue_count: number;
}

export interface DepartmentCount {
  department_id: number | null;
  department_name: string;
  count: number;
  open_count: number;
  overdue_count: number;
  escalated_count: number;
}

export interface TrendDay {
  date: string;
  submitted: number;
  resolved: number;
}

export interface WorkerPerformance {
  worker_id: number;
  worker_name: string;
  department_id: number | null;
  department_name: string | null;
  current_tasks: number;
  in_progress_tasks: number;
  overdue_tasks: number;
  completed_tasks: number;
}

export interface MapPoint {
  complaint_id: number;
  reference: string;
  title: string;
  status: ComplaintStatus;
  category_name: string;
  department_name: string | null;
  latitude: number;
  longitude: number;
  is_overdue: boolean;
}

export interface PublicStats {
  total_complaints: number;
  resolved_or_closed: number;
  open_complaints: number;
  by_category: { category_name: string; count: number }[];
  average_resolution_hours: number | null;
  feedback_count: number;
  average_rating: number | null;
}
