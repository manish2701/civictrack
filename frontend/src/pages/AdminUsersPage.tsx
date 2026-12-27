import { useCallback, useEffect, useState } from "react";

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
import Pagination from "../components/Pagination";
import AppLayout from "../layouts/AppLayout";
import {
  createAdminUser,
  listAdminUsers,
  listDepartments,
  updateAdminUser,
} from "../services/admin";
import { getApiErrorMessage } from "../services/api";
import type { Department } from "../types/admin";
import type { User, UserRole } from "../types/auth";
import { ROLE_LABELS } from "../utils/roles";

const ROLES: UserRole[] = ["CITIZEN", "ADMIN", "OFFICER", "WORKER"];
const PAGE_SIZE = 20;

interface UserForm {
  name: string;
  email: string;
  password: string;
  phone: string;
  role: UserRole;
  departmentId: string;
  isActive: boolean;
}

const EMPTY_FORM: UserForm = {
  name: "",
  email: "",
  password: "",
  phone: "",
  role: "CITIZEN",
  departmentId: "",
  isActive: true,
};

function isStaff(role: UserRole): boolean {
  return role === "OFFICER" || role === "WORKER";
}

function validateForm(form: UserForm, editing: boolean): string | null {
  if (form.name.trim().length < 2) return "Name must be at least 2 characters.";
  if (!editing) {
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.email.trim())) {
      return "Enter a valid email address.";
    }
    if (
      form.password.length < 8 ||
      !/[A-Za-z]/.test(form.password) ||
      !/\d/.test(form.password) ||
      !/[^A-Za-z0-9]/.test(form.password)
    ) {
      return "Password must be at least 8 characters with a letter, a number, and a special character.";
    }
  }
  if (isStaff(form.role) && !form.departmentId) {
    return "Officers and workers must belong to a department.";
  }
  return null;
}

export default function AdminUsersPage() {
  const [users, setUsers] = useState<User[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [activeFilter, setActiveFilter] = useState("");
  const [departments, setDepartments] = useState<Department[]>([]);
  const [modal, setModal] = useState<"create" | User | null>(null);
  const [form, setForm] = useState<UserForm>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);

  useEffect(() => {
    listDepartments()
      .then((result) => setDepartments(result.items))
      .catch(() => setDepartments([]));
  }, [refreshNonce]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    listAdminUsers({
      page,
      page_size: PAGE_SIZE,
      role: roleFilter ? (roleFilter as UserRole) : undefined,
      department_id: departmentFilter ? Number(departmentFilter) : undefined,
      is_active: activeFilter ? activeFilter === "true" : undefined,
      search: search.trim() || undefined,
    })
      .then((result) => {
        if (!cancelled) {
          setUsers(result.items);
          setTotal(result.total);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(getApiErrorMessage(err, "Could not load users."));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [page, roleFilter, departmentFilter, activeFilter, search, refreshNonce]);

  const resetPage = useCallback(() => setPage(1), []);

  const openCreate = () => {
    setForm(EMPTY_FORM);
    setFormError(null);
    setModal("create");
  };

  const openEdit = (user: User) => {
    setForm({
      name: user.name,
      email: user.email,
      password: "",
      phone: user.phone ?? "",
      role: user.role,
      departmentId: user.department_id ? String(user.department_id) : "",
      isActive: user.is_active,
    });
    setFormError(null);
    setModal(user);
  };

  const handleSave = async () => {
    const editing = modal !== "create" && modal !== null;
    const validation = validateForm(form, editing);
    if (validation) {
      setFormError(validation);
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      if (editing) {
        const updated = await updateAdminUser((modal as User).user_id, {
          name: form.name.trim(),
          phone: form.phone.trim() || null,
          role: form.role,
          department_id: isStaff(form.role) ? Number(form.departmentId) : null,
          is_active: form.isActive,
        });
        setMessage(`Updated ${updated.name} (${ROLE_LABELS[updated.role]}).`);
      } else {
        const created = await createAdminUser({
          name: form.name.trim(),
          email: form.email.trim(),
          password: form.password,
          phone: form.phone.trim() || undefined,
          role: form.role,
          department_id: isStaff(form.role)
            ? Number(form.departmentId)
            : undefined,
          is_active: form.isActive,
        });
        setMessage(`Created ${created.name} (${ROLE_LABELS[created.role]}).`);
      }
      setModal(null);
      setRefreshNonce((nonce) => nonce + 1);
    } catch (err) {
      // e.g. busy-worker 409, duplicate email 409 — shown in the modal.
      setFormError(getApiErrorMessage(err, "Could not save this user."));
    } finally {
      setSaving(false);
    }
  };

  const activeDepartments = departments.filter((d) => d.is_active);

  return (
    <AppLayout>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Users</h1>
          <p className="mt-1 text-sm text-slate-600">
            Create accounts for any role and manage role, department, and
            active status. Deactivating a worker with open assignments is
            blocked until the work is reassigned or completed.
          </p>
        </div>
        <button type="button" onClick={openCreate} className={primaryButtonClass}>
          Create user
        </button>
      </div>

      {message && <Banner kind="success">{message}</Banner>}
      {error && <Banner kind="error">{error}</Banner>}

      <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className={labelClass}>
          Search name or email
          <input
            className={inputClass}
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              resetPage();
            }}
            placeholder="e.g. officer.roads"
          />
        </label>
        <label className={labelClass}>
          Role
          <select
            className={inputClass}
            value={roleFilter}
            onChange={(event) => {
              setRoleFilter(event.target.value);
              resetPage();
            }}
          >
            <option value="">All roles</option>
            {ROLES.map((role) => (
              <option key={role} value={role}>
                {ROLE_LABELS[role]}
              </option>
            ))}
          </select>
        </label>
        <label className={labelClass}>
          Department
          <select
            className={inputClass}
            value={departmentFilter}
            onChange={(event) => {
              setDepartmentFilter(event.target.value);
              resetPage();
            }}
          >
            <option value="">All departments</option>
            {departments.map((department) => (
              <option key={department.department_id} value={department.department_id}>
                {department.department_name}
                {department.is_active ? "" : " (inactive)"}
              </option>
            ))}
          </select>
        </label>
        <label className={labelClass}>
          Status
          <select
            className={inputClass}
            value={activeFilter}
            onChange={(event) => {
              setActiveFilter(event.target.value);
              resetPage();
            }}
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
              <th className={thClass}>Name</th>
              <th className={thClass}>Role</th>
              <th className={thClass}>Department</th>
              <th className={thClass}>Phone</th>
              <th className={thClass}>Status</th>
              <th className={thClass}>
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {users.map((user) => (
              <tr key={user.user_id}>
                <td className={tdClass}>
                  <span className="font-medium text-slate-900">{user.name}</span>
                  <span className="block text-xs text-slate-500">{user.email}</span>
                </td>
                <td className={tdClass}>{ROLE_LABELS[user.role]}</td>
                <td className={tdClass}>{user.department_name ?? "—"}</td>
                <td className={tdClass}>{user.phone ?? "—"}</td>
                <td className={tdClass}>
                  <ActiveBadge isActive={user.is_active} />
                </td>
                <td className={`${tdClass} text-right`}>
                  <button
                    type="button"
                    onClick={() => openEdit(user)}
                    className="font-medium text-slate-900 underline"
                  >
                    Edit
                  </button>
                </td>
              </tr>
            ))}
            {!loading && users.length === 0 && (
              <tr>
                <td className={tdClass} colSpan={6}>
                  No users match these filters.
                </td>
              </tr>
            )}
            {loading && (
              <tr>
                <td className={tdClass} colSpan={6}>
                  Loading users…
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </TableCard>
      <Pagination
        page={page}
        total={total}
        pageSize={PAGE_SIZE}
        onPageChange={setPage}
        itemLabel="user"
      />

      {modal !== null && (
        <Modal
          title={modal === "create" ? "Create user" : `Edit ${modal.name}`}
          onClose={() => setModal(null)}
        >
          <div className="mt-4 space-y-4">
            <label className={labelClass}>
              Name
              <input
                className={inputClass}
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
              />
            </label>
            <label className={labelClass}>
              Email
              <input
                className={inputClass}
                type="email"
                value={form.email}
                disabled={modal !== "create"}
                onChange={(event) => setForm({ ...form, email: event.target.value })}
              />
              {modal !== "create" && (
                <span className="mt-1 block text-xs text-slate-500">
                  Email is the login identity and cannot be changed here.
                </span>
              )}
            </label>
            {modal === "create" && (
              <label className={labelClass}>
                Password
                <input
                  className={inputClass}
                  type="password"
                  value={form.password}
                  onChange={(event) =>
                    setForm({ ...form, password: event.target.value })
                  }
                />
                <span className="mt-1 block text-xs text-slate-500">
                  At least 8 characters with a letter, a number, and a special
                  character.
                </span>
              </label>
            )}
            <label className={labelClass}>
              Phone (optional)
              <input
                className={inputClass}
                value={form.phone}
                onChange={(event) => setForm({ ...form, phone: event.target.value })}
              />
            </label>
            <label className={labelClass}>
              Role
              <select
                className={inputClass}
                value={form.role}
                onChange={(event) =>
                  setForm({ ...form, role: event.target.value as UserRole })
                }
              >
                {ROLES.map((role) => (
                  <option key={role} value={role}>
                    {ROLE_LABELS[role]}
                  </option>
                ))}
              </select>
            </label>
            {isStaff(form.role) && (
              <label className={labelClass}>
                Department
                <select
                  className={inputClass}
                  value={form.departmentId}
                  onChange={(event) =>
                    setForm({ ...form, departmentId: event.target.value })
                  }
                >
                  <option value="">Select a department</option>
                  {activeDepartments.map((department) => (
                    <option
                      key={department.department_id}
                      value={department.department_id}
                    >
                      {department.department_name}
                    </option>
                  ))}
                  {/* Keep an existing (now inactive) department selectable
                      when editing a user who already belongs to it. */}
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
            )}
            <label className="flex items-center gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={form.isActive}
                onChange={(event) =>
                  setForm({ ...form, isActive: event.target.checked })
                }
              />
              Account active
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
                {saving ? "Saving…" : modal === "create" ? "Create user" : "Save changes"}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </AppLayout>
  );
}
