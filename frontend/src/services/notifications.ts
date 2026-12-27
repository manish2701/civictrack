import type { AppNotification } from "../types/analytics";
import type { Paginated } from "../types/complaints";
import api from "./api";

export async function listNotifications(params: {
  page?: number;
  page_size?: number;
  unread_only?: boolean;
} = {}): Promise<Paginated<AppNotification>> {
  const response = await api.get<Paginated<AppNotification>>("/notifications", {
    params: {
      page: params.page ?? 1,
      page_size: params.page_size ?? 20,
      ...(params.unread_only ? { unread_only: true } : {}),
    },
  });
  return response.data;
}

export async function fetchUnreadCount(): Promise<number> {
  const response = await api.get<{ unread_count: number }>("/notifications/unread-count");
  return response.data.unread_count;
}

export async function markNotificationRead(id: number): Promise<AppNotification> {
  const response = await api.post<AppNotification>(`/notifications/${id}/read`);
  return response.data;
}

export async function markAllNotificationsRead(): Promise<number> {
  const response = await api.post<{ marked_read: number; unread_count: number }>(
    "/notifications/read-all",
  );
  return response.data.marked_read;
}
