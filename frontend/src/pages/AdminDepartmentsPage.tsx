import { useEffect, useState } from "react";

import {
  ActiveBadge,
  Banner,
  Modal,
  TableCard,
  inputClass,
  labelClass,
  primaryButtonClass,
  secondaryButtonClass,
  tableClass,
  tdClass,
  thClass,
} from "../components/AdminUi";
import AppLayout from "../layouts/AppLayout";
import {
  createDepartment,
  listDepartments,
  updateDepartment,
} from "../services/admin";
import { getApiErrorMessage } from "../services/api";
import type { Department } from "../types/admin";

interface DepartmentForm {
  name: string;
  description: string;
  isActive: boolean;
}

const EMPTY_FORM: DepartmentForm = { name: "", description: "", isActive: true };

export default function AdminDepartmentsPage() {
  const [departments, setDepartments] = useState<Department[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [activeFilter, setActiveFilter] = useState("");
  const [modal, setModal] = useState<"create" | Department | null>(null);
  const [form, setForm] = useState<DepartmentForm>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    listDepartments({
      is_active: activeFilter ? activeFilter === "true" : undefined,
      search: search.trim() || undefined,
    })
      .then((result) => {
        if (!cancelled) {
          setDepartments(result.items);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(getApiErrorMessage(err, "Could not load departments."));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [search, activeFilter, refreshNonce]);

  const openCreate = () => {
    setForm(EMPTY_FORM);
    setFormError(null);
    setModal("create");
  };

  const openEdit = (department: Department) => {
    setForm({
      name: department.department_name,
      description: department.description ?? "",
      isActive: department.is_active,
    });
    setFormError(null);
    setModal(department);
  };

  const handleSave = async () => {
    if (form.name.trim().length < 2) {
      setFormError("Department name must be at least 2 characters.");
      return;
    }
    setSaving(true);
    setFormError(null);
    const payload = {
      department_name: form.name.trim(),
      description: form.description.trim() || null,
      is_active: form.isActive,
    };
    try {
      if (modal === "create") {
        const created = await createDepartment(payload);
        setMessage(`Created department ${created.department_name}.`);
      } else if (modal) {
        const updated = await updateDepartment(modal.department_id, payload);
        setMessage(`Updated department ${updated.department_name}.`);
      }
      setModal(null);
      setRefreshNonce((nonce) => nonce + 1);
    } catch (err) {
      setFormError(getApiErrorMessage(err, "Could not save this department."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <AppLayout>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Departments</h1>
          <p className="mt-1 text-sm text-slate-600">
            Municipal departments that own complaint categories. Deactivating
            a department keeps existing complaints and staff working, but
            nothing new can be routed or mapped into it.
          </p>
        </div>
        <button type="button" onClick={openCreate} className={primaryButtonClass}>
          Create department
        </button>
      </div>

      {message && <Banner kind="success">{message}</Banner>}
      {error && <Banner kind="error">{error}</Banner>}

      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <label className={labelClass}>
          Search
          <input
            className={inputClass}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="e.g. sanitation"
          />
        </label>
        <label className={labelClass}>
          Status
          <select
            className={inputClass}
            value={activeFilter}
            onChange={(event) => setActiveFilter(event.target.value)}
          >
            <option value="">Active and inactive</option>
            <option value="true">Active only</option>
            <option value="false">Inactive only</option>
          </select>
        </label>
      </div>

      <TableCard>
        <table className={tableClass}>
          <thead className="bg-slate-50">
            <tr>
              <th className={thClass}>Department</th>
              <th className={thClass}>Description</th>
              <th className={thClass}>Status</th>
              <th className={thClass}>
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {departments.map((department) => (
              <tr key={department.department_id}>
                <td className={`${tdClass} font-medium text-slate-900`}>
                  {department.department_name}
                </td>
                <td className={tdClass}>{department.description ?? "—"}</td>
                <td className={tdClass}>
                  <ActiveBadge isActive={department.is_active} />
                </td>
                <td className={`${tdClass} text-right`}>
                  <button
                    type="button"
                    onClick={() => openEdit(department)}
                    className="font-medium text-slate-900 underline"
                  >
                    Edit
                  </button>
                </td>
              </tr>
            ))}
            {!loading && departments.length === 0 && (
              <tr>
                <td className={tdClass} colSpan={4}>
                  No departments match these filters.
                </td>
              </tr>
            )}
            {loading && (
              <tr>
                <td className={tdClass} colSpan={4}>
                  Loading departments…
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </TableCard>

      {modal !== null && (
        <Modal
          title={
            modal === "create"
              ? "Create department"
              : `Edit ${modal.department_name}`
          }
          onClose={() => setModal(null)}
        >
          <div className="mt-4 space-y-4">
            <label className={labelClass}>
              Department name
              <input
                className={inputClass}
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
              />
            </label>
            <label className={labelClass}>
              Description (optional)
              <textarea
                className={inputClass}
                rows={3}
                value={form.description}
                onChange={(event) =>
                  setForm({ ...form, description: event.target.value })
                }
              />
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={form.isActive}
                onChange={(event) =>
                  setForm({ ...form, isActive: event.target.checked })
                }
              />
              Department active
            </label>
            {formError && <Banner kind="error">{formError}</Banner>}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setModal(null)}
                className={secondaryButtonClass}
                disabled={saving}
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSave}
                className={primaryButtonClass}
                disabled={saving}
              >
                {saving
                  ? "Saving…"
                  : modal === "create"
                    ? "Create department"
                    : "Save changes"}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </AppLayout>
  );
}
