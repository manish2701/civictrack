import { Link } from "react-router-dom";

import { useAuth } from "../context/auth-context";
import { dashboardPathForRole } from "../utils/roles";

export default function ForbiddenPage() {
  const { user } = useAuth();
  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col items-start justify-center px-6">
      <h1 className="text-3xl font-bold text-slate-900">403 — Forbidden</h1>
      <p className="mt-2 text-slate-600">
        Your role does not have access to this page.
      </p>
      <Link
        to={user ? dashboardPathForRole(user.role) : "/login"}
        className="mt-6 rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700"
      >
        {user ? "Go to my dashboard" : "Log in"}
      </Link>
    </main>
  );
}
