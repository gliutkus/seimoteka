import { useState } from "react";
import { election2024 } from "./election2024";

export function MpPortrait({
  id,
  name,
  url,
  large = false,
}: {
  id: number;
  name: string;
  url?: string | null;
  large?: boolean;
}) {
  const [failed, setFailed] = useState<string>();
  const src = url || (election2024[id] ? `/portraits/${id}.jpg` : undefined);
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const initials = (parts[0]?.[0] ?? "") + (parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? "") : "");
  return (
    <span
      aria-hidden="true"
      className={`relative grid shrink-0 place-items-center overflow-hidden rounded-2xl bg-[#def0e9] font-semibold text-[#00765c] ${large ? "h-28 w-24 text-2xl" : "h-20 w-16 text-lg"}`}
    >
      {initials}
      {src && failed !== src && (
        <img
          key={src}
          src={src}
          alt=""
          loading="lazy"
          decoding="async"
          className="absolute inset-0 size-full object-cover object-top"
          onError={() => setFailed(src)}
        />
      )}
    </span>
  );
}
