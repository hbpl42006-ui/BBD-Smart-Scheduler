import * as LocalAuthentication from 'expo-local-authentication';
import { Image } from 'expo-image';
import { Fingerprint } from 'lucide-react-native';
import { useCallback, useEffect, useState } from 'react';
import { View } from 'react-native';
import { Button } from '@/components/ui/Button';
import { Text } from '@/components/ui/Text';
import { useTheme } from '@/theme/ThemeProvider';

/** Shown over the app when the optional app lock is on. */
export function LockScreen({ onUnlock, onSignOut }: { onUnlock: () => void; onSignOut: () => void }) {
  const { colors } = useTheme();
  const [message, setMessage] = useState('');
  const unlock = useCallback(async () => {
    const result = await LocalAuthentication.authenticateAsync({ promptMessage: 'Unlock BBD Smart Scheduler' });
    if (result.success) onUnlock(); else setMessage('Not unlocked. Try again.');
  }, [onUnlock]);
  // Ask once when the lock appears; a failed attempt just leaves the Unlock button.
  useEffect(() => {
    LocalAuthentication.authenticateAsync({ promptMessage: 'Unlock BBD Smart Scheduler' }).then(result => { if (result.success) onUnlock(); }).catch(() => undefined);
  }, [onUnlock]);
  return (
    <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: 16, padding: 32, backgroundColor: colors.background }}>
      <Image source={require('../../assets/images/logo.png')} style={{ width: 56, height: 60 }} contentFit="contain" accessibilityLabel="BBD logo" />
      <Text variant="heading">App locked</Text>
      {!!message && <Text tone="muted">{message}</Text>}
      <Button title="Unlock" onPress={unlock} icon={<Fingerprint size={18} color={colors.onPrimary} />} />
      <Button title="Sign out" variant="ghost" onPress={onSignOut} />
    </View>
  );
}
