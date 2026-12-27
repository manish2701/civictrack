import ComplaintList from "../components/ComplaintList";
import AppLayout from "../layouts/AppLayout";

/**
 * Officer queues (Step 4): Incoming / Active / Reopened / All department.
 * The backend scopes this list to the officer's department and excludes
 * linked reports following an open parent (shown as a count instead).
 * The Reopened queue shows each complaint's latest reopen reason (Step 6).
 */
export default function OfficerComplaintsPage() {
  return (
    <AppLayout>
      <ComplaintList
        heading="Officer queues"
        description="Complaints routed to your department. Open a complaint to assign a field worker or reject it with a reason."
        emptyMessage="No complaints have been routed to your department yet."
        enableOfficerQueues
        showReopenReason
      />
    </AppLayout>
  );
}
