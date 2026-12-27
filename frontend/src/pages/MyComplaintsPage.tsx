import { Link } from "react-router-dom";

import ComplaintList from "../components/ComplaintList";
import AppLayout from "../layouts/AppLayout";

export default function MyComplaintsPage() {
  return (
    <AppLayout>
      <ComplaintList
        heading="My complaints"
        description="Complaints you have reported, newest first."
        emptyMessage="You have not reported any complaints yet."
      />
      <p className="mt-6">
        <Link
          to="/citizen/report"
          className="rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700"
        >
          Report a complaint
        </Link>
      </p>
    </AppLayout>
  );
}
