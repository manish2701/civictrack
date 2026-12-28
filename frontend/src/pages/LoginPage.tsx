import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { useAuth } from "../context/auth-context";
import { getApiErrorMessage } from "../services/api";
import { dashboardPathForRole } from "../utils/roles";

const GOOGLE_CLIENT_ID = (import.meta.env.VITE_GOOGLE_CLIENT_ID as string | undefined)?.trim();
const GIS_SCRIPT_SRC = "https://accounts.google.com/gsi/client";

let gisScriptPromise: Promise<void> | null = null;

function loadGoogleIdentityScript(): Promise<void> {
  if (window.google?.accounts.id) {
    return Promise.resolve();
  }
  if (!gisScriptPromise) {
    gisScriptPromise = new Promise<void>((resolve, reject) => {
      const script = document.createElement("script");
      script.src = GIS_SCRIPT_SRC;
      script.async = true;
      script.defer = true;
      script.onload = () => resolve();
      script.onerror = () => {
        gisScriptPromise = null;
        reject(new Error("Google sign-in script failed to load"));
      };
      document.head.appendChild(script);
    });
  }
  return gisScriptPromise;
}

/**
 * Google-only login. The Google button returns an ID token, which the
 * backend verifies before mapping the email to a role (configured
 * admin/officer/worker emails get those roles; everyone else becomes a
 * citizen automatically). There is no password login or registration.
 */
export default function LoginPage() {
  const { user, loading, loginWithGoogle } = useAuth();
  const navigate = useNavigate();
  const buttonRef = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [scriptReady, setScriptReady] = useState(false);

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID || user) {
      return;
    }
    let cancelled = false;
    loadGoogleIdentityScript()
      .then(() => {
        if (cancelled || !window.google || !buttonRef.current) {
          return;
        }
        window.google.accounts.id.initialize({
          client_id: GOOGLE_CLIENT_ID,
          auto_select: false,
          cancel_on_tap_outside: true,
          callback: (response) => {
            if (!response.credential) {
              setError("Google sign-in was cancelled. Please try again.");
              return;
            }
            setError(null);
            setSubmitting(true);
            loginWithGoogle(response.credential)
              .then((loggedInUser) => {
                navigate(dashboardPathForRole(loggedInUser.role), { replace: true });
              })
              .catch((err) => {
                setError(
                  getApiErrorMessage(
                    err,
                    "Google sign-in failed. Please try again.",
                  ),
                );
              })
              .finally(() => setSubmitting(false));
          },
        });
        buttonRef.current.replaceChildren();
        window.google.accounts.id.renderButton(buttonRef.current, {
          type: "standard",
          theme: "outline",
          size: "large",
          text: "continue_with",
          shape: "rectangular",
          width: 320,
        });
        setScriptReady(true);
      })
      .catch(() => {
        if (!cancelled) {
          setError(
            "Could not load Google sign-in. Check your internet connection " +
              "and reload the page.",
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [loginWithGoogle, navigate, user]);

  if (!loading && user) {
    return <Navigate to={dashboardPathForRole(user.role)} replace />;
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6 py-10">
      <Link to="/" className="text-3xl font-bold text-slate-900">
        CivicTrack
      </Link>
      <h1 className="mt-6 text-2xl font-semibold text-slate-900">Log in</h1>
      <p className="mt-1 text-sm text-slate-600">
        Citizens, administrators, officers, and field workers all log in
        with Google. New Google accounts become citizens automatically.
      </p>

      {error && (
        <p
          role="alert"
          className="mt-6 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
        >
          {error}
        </p>
      )}

      {GOOGLE_CLIENT_ID ? (
        <div className="mt-6">
          <div ref={buttonRef} aria-label="Continue with Google" />
          {!scriptReady && !error && (
            <p className="text-sm text-slate-600">Loading Google sign-in…</p>
          )}
          {submitting && (
            <p className="mt-3 text-sm text-slate-600">Signing you in…</p>
          )}
        </div>
      ) : (
        <div className="mt-6 rounded-md border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          <p className="font-medium">Google login is not configured yet.</p>
          <p className="mt-1">
            Create a Google OAuth Client ID and set{" "}
            <code>VITE_GOOGLE_CLIENT_ID</code> in <code>frontend/.env</code>{" "}
            and <code>GOOGLE_CLIENT_ID</code> plus the admin/officer/worker
            emails in <code>backend/.env</code>, then restart both servers.
            Step-by-step instructions are in <code>START_HERE.md</code>.
          </p>
        </div>
      )}

      <p className="mt-6 text-sm text-slate-600">
        Use the Google account assigned to your role. If you are a citizen,
        any Google account works — your CivicTrack account is created on
        first sign-in.
      </p>
    </main>
  );
}
