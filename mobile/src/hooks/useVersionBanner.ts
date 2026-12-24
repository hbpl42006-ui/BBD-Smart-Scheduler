import AsyncStorage from '@react-native-async-storage/async-storage';
import { useCallback, useEffect, useState } from 'react';

/** True when the published version differs from the one this phone saw last time ("Timetable updated"). */
export function useVersionBanner(version?: { id: string; label: string }) {
  const [changed, setChanged] = useState(false);
  useEffect(() => {
    if (!version) return;
    AsyncStorage.getItem('seen_version').then(seen => {
      if (!seen) AsyncStorage.setItem('seen_version', version.id).catch(() => undefined); // first run: nothing to announce
      else setChanged(seen !== version.id);
    }).catch(() => undefined);
  }, [version]);
  const dismiss = useCallback(() => { if (version) AsyncStorage.setItem('seen_version', version.id).catch(() => undefined); setChanged(false); }, [version]);
  return { changed, dismiss };
}
