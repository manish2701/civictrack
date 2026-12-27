import { useState } from "react";

interface StarRatingProps {
  /** Selected rating 1-5, or 0/null for no rating. */
  value: number | null;
  /** Omit for a read-only display. */
  onChange?: (rating: number) => void;
  /** Accessible name for the group, e.g. "Your rating". */
  label?: string;
}

const STARS = [1, 2, 3, 4, 5];

/**
 * Five-star rating (Step 6). Interactive when onChange is given (clickable
 * buttons with hover preview), otherwise a read-only display.
 */
export default function StarRating({ value, onChange, label = "Rating" }: StarRatingProps) {
  const [hovered, setHovered] = useState<number | null>(null);
  const shown = hovered ?? value ?? 0;

  if (!onChange) {
    return (
      <span
        className="inline-flex items-center gap-0.5"
        role="img"
        aria-label={`${label}: ${value ?? 0} out of 5 stars`}
      >
        {STARS.map((star) => (
          <span
            key={star}
            aria-hidden="true"
            className={`text-xl leading-none ${
              star <= shown ? "text-amber-500" : "text-slate-300"
            }`}
          >
            ★
          </span>
        ))}
      </span>
    );
  }

  return (
    <span
      className="inline-flex items-center gap-0.5"
      role="radiogroup"
      aria-label={label}
      onMouseLeave={() => setHovered(null)}
    >
      {STARS.map((star) => (
        <button
          key={star}
          type="button"
          role="radio"
          aria-checked={value === star}
          aria-label={`${star} ${star === 1 ? "star" : "stars"}`}
          onClick={() => onChange(star)}
          onMouseEnter={() => setHovered(star)}
          onFocus={() => setHovered(star)}
          onBlur={() => setHovered(null)}
          className={`rounded px-0.5 text-3xl leading-none focus:outline-none focus:ring-2 focus:ring-slate-400 ${
            star <= shown ? "text-amber-500" : "text-slate-300 hover:text-amber-300"
          }`}
        >
          ★
        </button>
      ))}
    </span>
  );
}
