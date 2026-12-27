import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { useAuth } from "../context/auth-context";
import type { UserRole } from "../types/auth";
import { dashboardPathForRole } from "../utils/roles";

interface ProtectedRouteProps {
  /** Roles allowed here. Omit to allow any authenticated user. */
  roles?: UserRole[];
  children: ReactNode;
}

/**
 * Route guard: unauthenticated users go to /login; authenticated users
 * with the wrong role are sent to their own dashboard.
 */
export default function ProtectedRoute({ roles, children }: ProtectedRouteProps) {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <main className="flex min-h-screen items-center justify-center">
        <p className="text-slate-600">Checking your session…</p>
      </main>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  if (roles && !roles.includes(user.role)) {
    return <Navigate to={dashboardPathForRole(user.role)} replace />;
  }
  return <>{children}</>;
}
