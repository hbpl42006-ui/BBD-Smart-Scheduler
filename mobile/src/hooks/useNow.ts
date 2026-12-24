import { useEffect, useState } from 'react';

/** Current time, refreshed every `everyMs` (30 s by default) so countdowns stay right. */
export function useNow(everyMs = 30_000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const id = setInterval(() => setNow(new Date()), everyMs); return () => clearInterval(id); }, [everyMs]);
  return now;
}
