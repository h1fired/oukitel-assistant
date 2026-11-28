import { useEffect, useState } from "react";

/** Re-render every second so relative times ("updated 5s ago") stay fresh. */
export function useNow(): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);
  return now;
}
