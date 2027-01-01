import { useEffect, useRef } from "react";

export const REFRESH_MS = 30_000;

/** Call `load` every 30 seconds while the page is in view, and at once when it is looked at
 *  again. The first load is the caller's own. */
export function usePoll(load: () => void) {
  const latest = useRef(load);
  latest.current = load;
  useEffect(() => {
    const look = () => {
      if (!document.hidden) latest.current();
    };
    const timer = window.setInterval(look, REFRESH_MS);
    document.addEventListener("visibilitychange", look);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, []);
}
