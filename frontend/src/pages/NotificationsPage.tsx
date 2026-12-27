import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import Pagination from "../components/Pagination";
import { getApiErrorMessage } from "../services/api";
import {
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from "../services/notifications";
import type { AppNotification } from "../types/analytics";
import type { Paginated } from "../types/complaints";
import { formatDateTime } from "../utils/format";
import AppLayout from "../layouts/AppLayout";

type LoadState =
  | { kind: "loading" }
  | { kind: "ready"; data: Paginated<AppNotification> }
  | { kind: "error"; message: string };

/** Full notifications list (Step 9): paginated, unread filter, deep links. */
export default function NotificationsPage() {
  const navigate = useNavigate();
  const [state, setState] = useState<LoadState>({ kind: "loading" });
  const [page, setPage] = useState(1);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setState({ kind: "loading" });
    listNotifications({ page, page_size: 20, unread_only: unreadOnly })
      .then((data) => {
        if (!cancelled) setState({ kind: "ready", data });
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setState({
            kind: "error",
            message: getApiErrorMessage(err, "Could not load notifications."),
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [page, unreadOnly, refreshNonce]);

  const openNotification = async (notification: AppNotification) => {
    if (!notification.is_read) {
      try {
        await markNotificationRead(notification.id);
      } catch {
        // Navigate anyway; it can be marked read on a later visit.
      }
    }
    if (notification.complaint_id !== null) {
      navigate(`/complaints/${notification.complaint_id}`);
    } else {
      setRefreshNonce((nonce) => nonce + 1);
    }
  };

  const markAll = async () => {
    setBusy(true);
    try {
      await markAllNotificationsRead();
      setPage(1);
      setRefreshNonce((nonce) => nonce + 1);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AppLayout>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold text-slate-900">Notifications</h1>
          <p className="mt-1 text-slate-600">
            Updates about complaints you reported, own, or are assigned to.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void markAll()}
          disabled={busy}
          className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:text-slate-400"
        >
          Mark all read
        </button>
      </div>

      <div className="mt-5 flex gap-2" role="tablist" aria-label="Notification filter">
        {[
          { label: "All", value: false },
          { label: "Unread only", value: true },
        ].map((tab) => (
          <button
            key={tab.label}
            type="button"
            role="tab"
            aria-selected={unreadOnly === tab.value}
            onClick={() => {
              setUnreadOnly(tab.value);
              setPage(1);
            }}
            className={`rounded-md px-3 py-1.5 text-sm font-medium ${
              unreadOnly === tab.value
                ? "bg-slate-900 text-white"
                : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-100"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {state.kind === "loading" && <p className="mt-6 text-slate-600">Loading…</p>}
      {state.kind === "error" && (
        <div className="mt-6 rounded-lg border border-red-200 bg-red-50 p-5">
          <p className="text-red-700">{state.message}</p>
          <button
            type="button"
            onClick={() => setRefreshNonce((nonce) => nonce + 1)}
            className="mt-3 rounded-md border border-red-300 bg-white px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-100"
          >
            Try again
          </button>
        </div>
      )}
      {state.kind === "ready" &&
        (state.data.items.length === 0 ? (
          <p className="mt-6 rounded-lg border border-dashed border-slate-300 bg-white p-5 text-slate-600">
            {unreadOnly
              ? "No unread notifications. You are all caught up."
              : "No notifications yet. Updates about your complaints will appear here."}
          </p>
        ) : (
          <>
            <ul className="mt-6 divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white shadow-sm">
              {state.data.items.map((notification) => (
                <li key={notification.id}>
                  <button
                    type="button"
                    onClick={() => void openNotification(notification)}
                    className={`block w-full px-4 py-3 text-left hover:bg-slate-50 ${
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
                </li>
              ))}
            </ul>
            <Pagination
              page={state.data.page}
              pageSize={state.data.page_size}
              total={state.data.total}
              onPageChange={setPage}
            />
          </>
        ))}
    </AppLayout>
  );
}
