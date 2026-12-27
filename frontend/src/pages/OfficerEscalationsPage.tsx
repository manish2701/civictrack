import EscalationList from "../components/EscalationList";
import AppLayout from "../layouts/AppLayout";

/**
 * Officer escalations (Step 8): complaints in the officer's department
 * that passed their SLA deadline. Active by default; All includes
 * resolved escalations.
 */
export default function OfficerEscalationsPage() {
  return (
    <AppLayout>
      <EscalationList
        heading="Escalated complaints"
        description="Complaints in your department that missed their SLA deadline. Open one to reassign it or follow up with the assigned worker."
      />
    </AppLayout>
  );
}
