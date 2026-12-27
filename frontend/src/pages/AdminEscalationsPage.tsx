import EscalationList from "../components/EscalationList";
import AppLayout from "../layouts/AppLayout";

/**
 * Admin escalation dashboard (Step 8): SLA escalations across all
 * departments, filterable by department and active/resolved state.
 */
export default function AdminEscalationsPage() {
  return (
    <AppLayout>
      <EscalationList
        heading="Escalations"
        description="Complaints that missed their SLA deadline, across every department. Filter by department or switch between active and resolved escalations."
        showDepartment
        showResolvedFilter
      />
    </AppLayout>
  );
}
