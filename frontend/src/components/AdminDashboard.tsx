import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { listAdminCategories, listAdminUsers, listDepartments } from "../services/admin";
import { listComplaints } from "../services/complaints";

interface Card {
  to: string;
  count: number | null;
  title: string;
  description: string;
  /** Red accent when the count needs attention (overdue escalations). */
  alert?: boolean;
}

/** Admin dashboard cards: complaints, review queue, escalations (Step 8), and Step 7 configuration. */
export default function AdminDashboard() {
  const [unroutedCount, setUnroutedCount] = useState<number | null>(null);
  const [totalCount, setTotalCount] = useState<number | null>(null);
  const [userCount, setUserCount] = useState<number | null>(null);
  const [departmentCount, setDepartmentCount] = useState<number | null>(null);
  const [categoryCount, setCategoryCount] = useState<number | null>(null);
  const [overdueCount, setOverdueCount] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = (promise: Promise<number>, setter: (value: number | null) => void) => {
      promise
        .then((value) => {
          if (!cancelled) setter(value);
        })
        .catch(() => {
          if (!cancelled) setter(null);
        });
    };
    load(
      listComplaints({ page: 1, page_size: 1, unrouted: true }).then((r) => r.total),
      setUnroutedCount,
    );
    load(
      listComplaints({ page: 1, page_size: 1 }).then((r) => r.total),
      setTotalCount,
    );
    load(
      listAdminUsers({ page: 1, page_size: 1 }).then((r) => r.total),
      setUserCount,
    );
    load(
      listDepartments().then((r) => r.total),
      setDepartmentCount,
    );
    load(
      listAdminCategories().then((items) => items.length),
      setCategoryCount,
    );
    // Overdue = is_overdue complaints across all departments (Step 8);
    // these are the complaints behind the active escalations.
    load(
      listComplaints({ page: 1, page_size: 1, is_overdue: true }).then((r) => r.total),
      setOverdueCount,
    );
    return () => {
      cancelled = true;
    };
  }, []);

  const cards: Card[] = [
    {
      to: "/admin/complaints",
      count: totalCount,
      title: "All complaints",
      description: "Search and filter every complaint.",
    },
    {
      to: "/admin/complaints?tab=review",
      count: unroutedCount,
      title: "Review queue",
      description: "Unrouted complaints waiting for a department.",
    },
    {
      to: "/admin/escalations",
      count: overdueCount,
      title: "Escalations",
      description: "Overdue complaints past their SLA deadline, by department.",
      alert: (overdueCount ?? 0) > 0,
    },
    {
      to: "/admin/users",
      count: userCount,
      title: "Users",
      description: "Accounts, roles, departments, and active status.",
    },
    {
      to: "/admin/departments",
      count: departmentCount,
      title: "Departments",
      description: "Municipal departments that own categories.",
    },
    {
      to: "/admin/categories",
      count: categoryCount,
      title: "Categories & SLA",
      description: "Category routing and resolution deadlines.",
    },
    {
      to: "/admin/audit-log",
      count: null,
      title: "Audit log",
      description: "Every configuration change and routing fix.",
    },
  ];

  return (
    <div className="mt-6 grid gap-3 sm:grid-cols-2">
      {cards.map((card) => (
        <Link
          key={card.to}
          to={card.to}
          className={`rounded-lg border p-5 shadow-sm ${
            card.alert
              ? "border-red-300 bg-red-50 hover:border-red-400"
              : "border-slate-200 bg-white hover:border-slate-400"
          }`}
        >
          <p className={`text-2xl font-bold ${card.alert ? "text-red-700" : "text-slate-900"}`}>
            {card.count ?? "–"}
          </p>
          <p className="mt-1 font-medium text-slate-800">{card.title}</p>
          <p className="text-sm text-slate-600">{card.description}</p>
        </Link>
      ))}
    </div>
  );
}
