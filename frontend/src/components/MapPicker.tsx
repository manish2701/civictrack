import { useEffect, useRef, useState } from "react";
import { MapContainer, Marker, TileLayer, useMap, useMapEvents } from "react-leaflet";

import { formatCoordinates } from "../utils/format";
import { MAP_CENTER, MAP_ZOOM, OSM_ATTRIBUTION, OSM_TILE_URL } from "../utils/map";

export interface LatLng {
  latitude: number;
  longitude: number;
}

function ClickHandler({ onPick }: { onPick: (point: LatLng) => void }) {
  useMapEvents({
    click(event) {
      onPick({ latitude: event.latlng.lat, longitude: event.latlng.lng });
    },
  });
  return null;
}

/** Recentres the map when the pin is set programmatically (geolocation). */
function Recenter({ point, nonce }: { point: LatLng | null; nonce: number }) {
  const map = useMap();
  const lastNonce = useRef(0);
  useEffect(() => {
    if (point && nonce !== lastNonce.current) {
      lastNonce.current = nonce;
      map.flyTo([point.latitude, point.longitude], Math.max(map.getZoom(), 15));
    }
  }, [map, point, nonce]);
  return null;
}

interface MapPickerProps {
  value: LatLng | null;
  onChange: (point: LatLng) => void;
}

/**
 * Click-to-place / draggable-pin location picker. "Use my location" uses
 * browser geolocation and falls back gracefully (message only) when the
 * user denies permission or it is unavailable.
 */
export default function MapPicker({ value, onChange }: MapPickerProps) {
  const [geoMessage, setGeoMessage] = useState<string | null>(null);
  const [locating, setLocating] = useState(false);
  const [recenterNonce, setRecenterNonce] = useState(0);

  const useMyLocation = () => {
    if (!("geolocation" in navigator)) {
      setGeoMessage("Geolocation is not available in this browser. Tap the map to place the pin.");
      return;
    }
    setLocating(true);
    setGeoMessage(null);
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setLocating(false);
        onChange({
          latitude: position.coords.latitude,
          longitude: position.coords.longitude,
        });
        setRecenterNonce((nonce) => nonce + 1);
      },
      () => {
        setLocating(false);
        setGeoMessage(
          "Could not get your location (permission denied or unavailable). Tap the map to place the pin instead.",
        );
      },
      { timeout: 10000 },
    );
  };

  return (
    <div>
      <div className="overflow-hidden rounded-lg border border-slate-300">
        <MapContainer
          center={value ? [value.latitude, value.longitude] : MAP_CENTER}
          zoom={MAP_ZOOM}
          style={{ height: "320px", width: "100%" }}
          scrollWheelZoom
        >
          <TileLayer url={OSM_TILE_URL} attribution={OSM_ATTRIBUTION} />
          <ClickHandler onPick={onChange} />
          <Recenter point={value} nonce={recenterNonce} />
          {value && (
            <Marker
              position={[value.latitude, value.longitude]}
              draggable
              eventHandlers={{
                dragend(event) {
                  const latlng = event.target.getLatLng();
                  onChange({ latitude: latlng.lat, longitude: latlng.lng });
                },
              }}
            />
          )}
        </MapContainer>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={useMyLocation}
          disabled={locating}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
        >
          {locating ? "Locating…" : "Use my location"}
        </button>
        <p className="text-sm text-slate-600" aria-live="polite">
          {value
            ? `Pin: ${formatCoordinates(value.latitude, value.longitude)} (drag or tap to adjust)`
            : "Tap the map to place the pin at the problem location."}
        </p>
      </div>
      {geoMessage && (
        <p className="mt-2 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800" role="alert">
          {geoMessage}
        </p>
      )}
    </div>
  );
}
