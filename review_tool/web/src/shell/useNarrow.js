import { useEffect, useState } from "react";

// Whether the page is as narrow as a phone: the Layout has no narrow form, so a tool with a
// list and a chosen item shows them as two screens there, with a way back.

const NARROW_QUERY = "(max-width: 767px)";

export function useNarrow() {
  const [narrow, setNarrow] = useState(() => window.matchMedia?.(NARROW_QUERY).matches ?? false);
  useEffect(() => {
    const media = window.matchMedia?.(NARROW_QUERY);
    if (!media) return undefined;
    const change = () => setNarrow(media.matches);
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  }, []);
  return narrow;
}
