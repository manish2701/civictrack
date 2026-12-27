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
  createCategory,
  listAdminCategories,
  listDepartments,
  updateCategory,
} from "../services/admin";
import { getApiErrorMessage } from "../services/api";
import type { Department } from "../types/admin";
import type { Category } from "../types/complaints";

interface CategoryForm {
  name: string;
  departmentId: string; // "" = no department (admin review queue)
  slaHours: string;
  isActive: boolean;
}

const EMPTY_FORM: CategoryForm = {
  name: "",
  departmentId: "",
  slaHours: "72",
  isActive: true,
};

export default function AdminCategoriesPage() {
  const [categories, setCategories] = useState<Category[]>([]);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [modal, setModal] = useState<"create" | Category | null>(null);
  const [form, setForm] = useState<CategoryForm>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    Promise.all([listAdminCategories(), listDepartments()])
      .then(([categoryItems, departmentResult]) => {
        if (!cancelled) {
          setCategories(categoryItems);
          setDepartments(departmentResult.items);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(getApiErrorMessage(err, "Could not load categories."));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [refreshNonce]);

  const openCreate = () => {
    setForm(EMPTY_FORM);
    setFormError(null);
    setModal("create");
  };

  const openEdit = (category: Category) => {
    setForm({
      name: category.category_name,
      departmentId: category.department_id
        ? String(category.department_id)
        : "",
      slaHours: String(category.sla_hours),
      isActive: category.is_active,
    });
    setFormError(null);
    setModal(category);
  };

  const handleSave = async () => {
    if (form.name.trim().length < 2) {
      setFormError("Category name must be at least 2 characters.");
      return;
    }
    const slaHours = Number(form.slaHours);
    if (!Number.isInteger(slaHours) || slaHours <= 0) {
      setFormError("SLA hours must be a positive whole number.");
      return;
    }
    setSaving(true);
    setFormError(null);
    const payload = {
      category_name: form.name.trim(),
      department_id: form.departmentId ? Number(form.departmentId) : null,
      sla_hours: slaHours,
      is_active: form.isActive,
    };
    try {
      if (modal === "create") {
        const created = await createCategory(payload);
        setMessage(`Created category ${created.category_name}.`);
      } else if (modal) {
        const updated = await updateCategory(modal.category_id, payload);
        setMessage(
          `Updated category ${updated.category_name}. Existing complaints keep their department and deadline.`,
        );
      }
      setModal(null);
      setRefreshNonce((nonce) => nonce + 1);
    } catch (err) {
      setFormError(getApiErrorMessage(err, "Could not save this category."));
    } finally {
      setSaving(false);
    }
  };

  const activeDepartments = departments.filter((d) => d.is_active);

  return (
    <AppLayout>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Categories &amp; SLA</h1>
          <p className="mt-1 text-sm text-slate-600">
            Complaint categories, their responsible department, and SLA hours.
            Changes affect future complaints only — existing complaints keep
            the department and deadline they were submitted with. A category
            with no department sends complaints to the review queue.
          </p>
        </div>
        <button type="button" onClick={openCreate} className={primaryButtonClass}>
          Create category
        </button>
      </div>

      {message && <Banner kind="success">{message}</Banner>}
      {error && <Banner kind="error">{error}</Banner>}

      <TableCard>
        <table className={tableClass}>
          <thead className="bg-slate-50">
            <tr>
              <th className={thClass}>Category</th>
              <th className={thClass}>Department</th>
              <th className={thClass}>SLA</th>
              <th className={thClass}>Status</th>
              <th className={thClass}>
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {categories.map((category) => (
              <tr key={category.category_id}>
                <td className={`${tdClass} font-medium text-slate-900`}>
                  {category.category_name}
                </td>
                <td className={tdClass}>
                  {category.department_name ?? (
                    <span className="text-amber-700">Review queue</span>
                  )}
                </td>
                <td className={tdClass}>{category.sla_hours} h</td>
                <td className={tdClass}>
                  <ActiveBadge isActive={category.is_active} />
                </td>
                <td className={`${tdClass} text-right`}>
                  <button
                    type="button"
                    onClick={() => openEdit(category)}
                    className="font-medium text-slate-900 underline"
                  >
                    Edit
                  </button>
                </td>
              </tr>
            ))}
            {!loading && categories.length === 0 && (
              <tr>
                <td className={tdClass} colSpan={5}>
                  No categories yet.
                </td>
              </tr>
            )}
            {loading && (
              <tr>
                <td className={tdClass} colSpan={5}>
                  Loading categories…
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </TableCard>

      {modal !== null && (
        <Modal
          title={
            modal === "create" ? "Create category" : `Edit ${modal.category_name}`
          }
          onClose={() => setModal(null)}
        >
          <div className="mt-4 space-y-4">
            <label className={labelClass}>
              Category name
              <input
                className={inputClass}
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
              />
            </label>
            <label className={labelClass}>
              Responsible department
              <select
                className={inputClass}
                value={form.departmentId}
                onChange={(event) =>
                  setForm({ ...form, departmentId: event.target.value })
                }
              >
                <option value="">No department (admin review queue)</option>
                {activeDepartments.map((department) => (
                  <option
                    key={department.department_id}
                    value={department.department_id}
                  >
                    {department.department_name}
                  </option>
                ))}
                {form.departmentId &&
                  !activeDepartments.some(
                    (d) => String(d.department_id) === form.departmentId,
                  ) && (
                    <option value={form.departmentId}>
                      {departments.find(
                        (d) => String(d.department_id) === form.departmentId,
                      )?.department_name ?? "Current department"}{" "}
                      (inactive)
                    </option>
                  )}
              </select>
            </label>
            <label className={labelClass}>
              SLA hours
              <input
                className={inputClass}
                type="number"
                min={1}
                step={1}
                value={form.slaHours}
                onChange={(event) =>
                  setForm({ ...form, slaHours: event.target.value })
                }
              />
              <span className="mt-1 block text-xs text-slate-500">
                Resolution deadline for new complaints in this category.
              </span>
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={form.isActive}
                onChange={(event) =>
                  setForm({ ...form, isActive: event.target.checked })
                }
              />
              Category active (citizens can report it)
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
                    ? "Create category"
                    : "Save changes"}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </AppLayout>
  );
}
