import { useState, type FormEvent } from "react";

import { useAuth } from "../context/auth-context";
import AppLayout from "../layouts/AppLayout";
import { getApiErrorMessage, updateProfile } from "../services/api";
import { ROLE_LABELS } from "../utils/roles";

export default function ProfilePage() {
  const { user, setUser } = useAuth();
  const [name, setName] = useState(user?.name ?? "");
  const [phone, setPhone] = useState(user?.phone ?? "");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  if (!user) {
    return null;
  }

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setSaved(false);
    if (name.trim().length < 2) {
      setError("Enter your full name.");
      return;
    }
    setSubmitting(true);
    try {
      const updated = await updateProfile({
        name: name.trim(),
        phone: phone.trim() || null,
      });
      setUser(updated);
      setSaved(true);
    } catch (err) {
      setError(getApiErrorMessage(err, "Could not update your profile."));
    } finally {
      setSubmitting(false);
    }
  };

  const inputClass =
    "mt-1 w-full rounded-md border border-slate-300 px-3 py-2 focus:border-slate-900 focus:outline-none";
  const labelClass = "block text-sm font-medium text-slate-700";

  return (
    <AppLayout>
      <h1 className="text-3xl font-bold text-slate-900">My profile</h1>
      <p className="mt-2 text-slate-600">
        {ROLE_LABELS[user.role]} · {user.email}
        {user.department_name ? ` · ${user.department_name}` : ""}
      </p>
      <p className="mt-1 text-sm text-slate-500">
        Role, email, and department cannot be changed here.
      </p>

      <form onSubmit={handleSubmit} className="mt-6 max-w-md space-y-4" noValidate>
        {error && (
          <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
            {error}
          </p>
        )}
        {saved && (
          <p role="status" className="rounded-md border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-700">
            Profile saved.
          </p>
        )}
        <div>
          <label htmlFor="profile-name" className={labelClass}>
            Full name
          </label>
          <input
            id="profile-name"
            type="text"
            autoComplete="name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            className={inputClass}
          />
        </div>
        <div>
          <label htmlFor="profile-phone" className={labelClass}>
            Phone
          </label>
          <input
            id="profile-phone"
            type="tel"
            autoComplete="tel"
            value={phone}
            onChange={(event) => setPhone(event.target.value)}
            className={inputClass}
          />
        </div>
        <button
          type="submit"
          disabled={submitting}
          className="rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700 disabled:opacity-60"
        >
          {submitting ? "Saving…" : "Save profile"}
        </button>
      </form>
    </AppLayout>
  );
}
