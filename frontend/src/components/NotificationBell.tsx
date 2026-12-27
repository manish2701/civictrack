import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { useAuth } from "../context/auth-context";
import { getApiErrorMessage } from "../services/api";
import {
  fetchUnreadCount,
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from "../services/notifications";
import type { AppNotification } from "../types/analytics";
import { formatDateTime } from "../utils/format";

const POLL_MS = 30_000;

/**
 * Notification bell (Step 9): unread badge polled every 30 seconds while
 * signed in, dropdown with the latest 10, click marks read and deep-links
 * to the complaint. Polling stops on unmount/logout (the layout only
 * renders for a signed-in user).
 */
export default function NotificationBell() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [unread, setUnread] = useState(0);
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<AppNotification[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const refreshCount = useCallback(() => {
    fetchUnreadCount()
      .then(setUnread)
      .catch(() => {
        // Keep the last known count; the next poll retries.
      });
  }, []);

  useEffect(() => {
    if (!user) return;
    refreshCount();
    const timer = window.setInterval(refreshCount, POLL_MS);
    return () => window.clearInterval(timer);
  }, [user, refreshCount]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (!user) return null;

  const toggle = () => {
    const next = !open;
    setOpen(next);
    if (next) {
      setError(null);
      listNotifications({ page: 1, page_size: 10 })
        .then((result) => setItems(result.items))
        .catch((err: unknown) =>
          setError(getApiErrorMessage(err, "Could not load notifications.")),
        );
      refreshCount();
    }
  };

  const openNotification = async (notification: AppNotification) => {
    setBusy(true);
    try {
      if (!notification.is_read) {
        await markNotificationRead(notification.id);
        setUnread((count) => Math.max(0, count - 1));
        setItems((current) =>
          current?.map((item) =>
            item.id === notification.id ? { ...item, is_read: true } : item,
          ) ?? current,
        );
      }
    } catch {
      // Still navigate; marking read can be retried from the page.
    } finally {
      setBusy(false);
      setOpen(false);
    }
    if (notification.complaint_id !== null) {
      navigate(`/complaints/${notification.complaint_id}`);
    } else {
      navigate("/notifications");
    }
  };

  const markAll = async () => {
    setBusy(true);
    try {
      await markAllNotificationsRead();
      setUnread(0);
      setItems((current) => current?.map((item) => ({ ...item, is_read: true })) ?? current);
    } catch (err: unknown) {
      setError(getApiErrorMessage(err, "Could not mark notifications read."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={toggle}
        aria-label={unread > 0 ? `Notifications, ${unread} unread` : "Notifications"}
        aria-expanded={open}
        className="relative rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100"
      >
        <span aria-hidden="true">🔔</span>
        <span className="ml-1.5 hidden sm:inline">Notifications</span>
        {unread > 0 && (
          <span className="absolute -right-1.5 -top-1.5 min-w-5 rounded-full bg-red-600 px-1 text-center text-xs font-bold text-white">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute left-0 z-40 mt-2 w-[min(22rem,calc(100vw-2.5rem))] rounded-lg border border-slate-200 bg-white shadow-lg md:left-auto md:right-0">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
            <p className="text-sm font-semibold text-slate-900">Notifications</p>
            <button
              type="button"
              onClick={markAll}
              disabled={busy || unread === 0}
              className="text-sm font-medium text-slate-600 hover:underline disabled:cursor-not-allowed disabled:text-slate-400"
            >
              Mark all read
            </button>
          </div>
          <div className="max-h-96 overflow-y-auto">
            {error && <p className="px-4 py-3 text-sm text-red-700">{error}</p>}
            {!error && items === null && (
              <p className="px-4 py-3 text-sm text-slate-600">Loading…</p>
            )}
            {!error && items !== null && items.length === 0 && (
              <p className="px-4 py-3 text-sm text-slate-600">
                No notifications yet. Updates about your complaints will appear here.
              </p>
            )}
            {!error &&
              items?.map((notification) => (
                <button
                  key={notification.id}
                  type="button"
                  disabled={busy}
                  onClick={() => void openNotification(notification)}
                  className={`block w-full border-b border-slate-50 px-4 py-3 text-left hover:bg-slate-50 ${
                    notification.is_read ? "" : "bg-blue-50/60"
                  }`}
                >
                  <span className="flex items-start gap-2">
                    {!notification.is_read && (
                      <span
                        aria-label="Unread"
                        className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-blue-600"
                      />
                    )}
                    <span className="min-w-0">
                      <span
                        className={`block text-sm ${
                          notification.is_read
                            ? "text-slate-700"
                            : "font-medium text-slate-900"
                        }`}
                      >
                        {notification.message}
                      </span>
                      <span className="mt-0.5 block text-xs text-slate-500">
                        {notification.complaint_reference
                          ? `${notification.complaint_reference} · `
                          : ""}
                        {formatDateTime(notification.created_at)}
                      </span>
                    </span>
                  </span>
                </button>
              ))}
          </div>
          <Link
            to="/notifications"
            onClick={() => setOpen(false)}
            className="block border-t border-slate-100 px-4 py-2.5 text-center text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            View all notifications
          </Link>
        </div>
      )}
    </div>
  );
}
