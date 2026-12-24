import NetInfo from '@react-native-community/netinfo';
import { useEffect, useState } from 'react';

/** True while the phone has a network connection. */
export function useOnline() {
  const [online, setOnline] = useState(true);
  useEffect(() => NetInfo.addEventListener(state => setOnline(state.isConnected !== false && state.isInternetReachable !== false)), []);
  return online;
}
