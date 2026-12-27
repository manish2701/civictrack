/** Small display formatters shared by complaint pages. */

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}

export function formatDate(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleDateString();
}

/**
 * Humanize an overdue duration in hours (Step 8): "45m", "5.5h", "2d 3h".
 * Sub-hour values round to minutes; day-scale values round to whole hours.
 */
export function formatOverdueHours(hours: number): string {
  if (!Number.isFinite(hours) || hours <= 0) {
    return "0h";
  }
  if (hours < 1) {
    return `${Math.max(1, Math.round(hours * 60))}m`;
  }
  if (hours < 24) {
    const rounded = Math.round(hours * 10) / 10;
    if (rounded < 24) {
      return `${Number.isInteger(rounded) ? rounded : rounded.toFixed(1)}h`;
    }
  }
  const totalHours = Math.round(hours);
  const days = Math.floor(totalHours / 24);
  const remainder = totalHours % 24;
  return remainder === 0 ? `${days}d` : `${days}d ${remainder}h`;
}

export function formatDistance(metres: number): string {
  if (metres < 1000) {
    return `${Math.round(metres)} m away`;
  }
  return `${(metres / 1000).toFixed(1)} km away`;
}

export function formatCoordinates(latitude: number, longitude: number): string {
  return `${latitude.toFixed(6)}, ${longitude.toFixed(6)}`;
}
