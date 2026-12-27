import { MapContainer, Marker, Popup, TileLayer } from "react-leaflet";

import { MAP_ZOOM, OSM_ATTRIBUTION, OSM_TILE_URL, numberedIcon } from "../utils/map";

export interface NumberedMarker {
  latitude: number;
  longitude: number;
  /** Number shown in the pin; matches the numbered card in the list. */
  label: number;
  popup?: string;
}

interface MapViewProps {
  latitude: number;
  longitude: number;
  /** Optional extra numbered markers (e.g. possible duplicates). */
  numberedMarkers?: NumberedMarker[];
  height?: string;
}

/** Read-only map showing a complaint location (and optional duplicates). */
export default function MapView({
  latitude,
  longitude,
  numberedMarkers = [],
  height = "320px",
}: MapViewProps) {
  return (
    <div className="overflow-hidden rounded-lg border border-slate-300">
      <MapContainer
        center={[latitude, longitude]}
        zoom={Math.max(MAP_ZOOM, 15)}
        style={{ height, width: "100%" }}
        scrollWheelZoom={false}
      >
        <TileLayer url={OSM_TILE_URL} attribution={OSM_ATTRIBUTION} />
        <Marker position={[latitude, longitude]}>
          <Popup>Reported location</Popup>
        </Marker>
        {numberedMarkers.map((marker) => (
          <Marker
            key={marker.label}
            position={[marker.latitude, marker.longitude]}
            icon={numberedIcon(marker.label)}
          >
            {marker.popup && <Popup>{marker.popup}</Popup>}
          </Marker>
        ))}
      </MapContainer>
    </div>
  );
}
