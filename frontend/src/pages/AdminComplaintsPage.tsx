import ComplaintList from "../components/ComplaintList";
import AppLayout from "../layouts/AppLayout";

export default function AdminComplaintsPage() {
  return (
    <AppLayout>
      <ComplaintList
        heading="Complaints"
        description="All complaints across departments. The review queue lists complaints whose category has no department yet — route them from there."
        emptyMessage="No complaints have been reported yet."
        enableReviewQueue
      />
    </AppLayout>
  );
}
