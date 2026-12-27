import { useEffect, useState } from "react";

import { fetchImageBlob } from "../services/complaints";

interface AuthImageProps {
  imageId: number;
  alt: string;
  className?: string;
}

/**
 * Renders an image from GET /images/{id}, which requires the Bearer token,
 * by fetching it as a blob and showing an object URL (revoked on unmount).
 */
export default function AuthImage({ imageId, alt, className }: AuthImageProps) {
  const [objectUrl, setObjectUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let url: string | null = null;
    setObjectUrl(null);
    setFailed(false);
    fetchImageBlob(imageId)
      .then((blob) => {
        if (cancelled) {
          return;
        }
        url = URL.createObjectURL(blob);
        setObjectUrl(url);
      })
      .catch(() => {
        if (!cancelled) {
          setFailed(true);
        }
      });
    return () => {
      cancelled = true;
      if (url) {
        URL.revokeObjectURL(url);
      }
    };
  }, [imageId]);

  if (failed) {
    return (
      <div
        className={`flex items-center justify-center bg-slate-100 text-xs text-slate-500 ${className ?? ""}`}
        role="img"
        aria-label={alt}
      >
        Image unavailable
      </div>
    );
  }
  if (!objectUrl) {
    return (
      <div
        className={`flex animate-pulse items-center justify-center bg-slate-100 text-xs text-slate-400 ${className ?? ""}`}
        aria-label={`Loading ${alt}`}
      >
        Loading…
      </div>
    );
  }
  return <img src={objectUrl} alt={alt} className={className} />;
}
