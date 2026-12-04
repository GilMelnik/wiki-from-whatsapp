import { useCallback, useEffect, useState } from "react";
import { useStoredState } from "@shell";
import { addressOf, EMPTY_ADDRESS, readAddress, TOOL_ID } from "./claims.js";

// The page's search and chosen claim live in its address (`/claims?q=…&claim=…`): a link opens
// them, a reload keeps them, Back returns to the claim opened before. The last address is also
// remembered, so the Claims tab opened from the header shows the last search again.

function currentAddress(remembered) {
  const address = readAddress(window.location.search);
  return address.q ? address : remembered;
}

/** `[address, go]`: `go(next, {push})` shows `next` and writes it into the address bar (a new
 * history entry with `push`, else in place). */
export function useAddress() {
  const [remembered, remember] = useStoredState(TOOL_ID, "address", EMPTY_ADDRESS);
  const [address, setAddress] = useState(() => currentAddress(remembered));
  const go = useCallback(
    (next, { push = false } = {}) => {
      window.history[push ? "pushState" : "replaceState"](null, "", addressOf(next));
      setAddress(next);
      remember(next);
    },
    [remember]
  );
  useEffect(() => {
    // A remembered search shown on a bare /claims goes into the address too.
    if (address.q && !readAddress(window.location.search).q) go(address);
    const onBack = () => setAddress(readAddress(window.location.search));
    window.addEventListener("popstate", onBack);
    return () => window.removeEventListener("popstate", onBack);
  }, []);
  return [address, go];
}
