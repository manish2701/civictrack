import ComplaintList from "../components/ComplaintList";
import AppLayout from "../layouts/AppLayout";

/**
 * Worker tasks (Step 5): Assigned / In progress / Completed tabs over the
 * complaints currently assigned to the signed-in worker (current_only).
 * Open a task to start work, add progress notes, or submit a resolution.
 */
export default function WorkerTasksPage() {
  return (
    <AppLayout>
      <ComplaintList
        heading="My tasks"
        description="Complaints currently assigned to you. Open a task to start work, add progress notes, or submit a resolution with after photos."
        emptyMessage="No tasks are currently assigned to you."
        enableWorkerTasks
      />
    </AppLayout>
  );
}
