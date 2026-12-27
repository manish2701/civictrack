import L from "leaflet";
import markerIcon2x from "leaflet/dist/images/marker-icon-2x.png";
import markerIcon from "leaflet/dist/images/marker-icon.png";
import markerShadow from "leaflet/dist/images/marker-shadow.png";

/**
 * Single place for map configuration. The centre comes from
 * VITE_MAP_CENTER_LAT / VITE_MAP_CENTER_LNG / VITE_MAP_ZOOM (see .env);
 * the fallbacks are placeholders — set them to the demo city in .env.
 */
function envNumber(value: string | undefined, fallback: number): number {
  const parsed = Number(value);
  return value !== undefined && Number.isFinite(parsed) ? parsed : fallback;
}

export const MAP_CENTER: [number, number] = [
  envNumber(import.meta.env.VITE_MAP_CENTER_LAT, 23.0225),
  envNumber(import.meta.env.VITE_MAP_CENTER_LNG, 72.5714),
];

export const MAP_ZOOM = envNumber(import.meta.env.VITE_MAP_ZOOM, 13);

export const OSM_TILE_URL = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
export const OSM_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

// Leaflet's default marker images are resolved relative to its CSS, which
// breaks under Vite's bundling. Point the default icon at the bundled
// image assets instead. (Leaflet CSS itself is imported once in main.tsx.)
delete (L.Icon.Default.prototype as unknown as { _getIconUrl?: unknown })._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: markerIcon2x,
  iconUrl: markerIcon,
  shadowUrl: markerShadow,
});

/** Numbered pin used for possible-duplicate markers on the wizard map. */
export function numberedIcon(label: number): L.DivIcon {
  return L.divIcon({
    className: "",
    html:
      '<div style="display:flex;align-items:center;justify-content:center;' +
      "width:26px;height:26px;border-radius:9999px;background:#b45309;color:#fff;" +
      'font-size:13px;font-weight:700;border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.4)">' +
      `${label}</div>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
  });
}

const STATUS_PIN_COLOURS: Record<string, string> = {
  SUBMITTED: "#2563eb",
  ASSIGNED: "#4f46e5",
  IN_PROGRESS: "#d97706",
  RESOLVED: "#059669",
  VERIFIED: "#0d9488",
  CLOSED: "#64748b",
  REOPENED: "#ea580c",
  REJECTED: "#dc2626",
};

/** Status-coloured pin for the officer/admin complaint map (Step 9). */
export function statusIcon(status: string): L.DivIcon {
  const colour = STATUS_PIN_COLOURS[status] ?? "#334155";
  return L.divIcon({
    className: "",
    html:
      '<div style="width:16px;height:16px;border-radius:9999px;' +
      `background:${colour};border:2px solid #fff;` +
      'box-shadow:0 1px 4px rgba(0,0,0,.4)"></div>',
    iconSize: [16, 16],
    iconAnchor: [8, 8],
  });
}
