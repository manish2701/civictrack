/**
 * Shared red "Overdue" badge (Step 8), shown wherever a complaint's
 * is_overdue flag is set — lists and details, for every role. Render it
 * conditionally: {complaint.is_overdue && <OverdueBadge />}.
 */
export default function OverdueBadge() {
  return (
    <span className="inline-block whitespace-nowrap rounded-full bg-red-600 px-2.5 py-0.5 text-xs font-semibold text-white">
      Overdue
    </span>
  );
}
