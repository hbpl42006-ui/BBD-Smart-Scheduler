import { useState } from 'react';
import { View } from 'react-native';
import { useAuth } from '@/auth/AuthContext';
import { Screen } from '@/components/Screen';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Text } from '@/components/ui/Text';
import { TextField } from '@/components/ui/TextField';
import { useTheme } from '@/theme/ThemeProvider';

/** First login with a temporary password: the same rule as the website, a new password is required. */
export default function ChangePassword() {
  const { changePassword, signOut } = useAuth();
  const { colors } = useTheme();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [again, setAgain] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (next.length < 8) return setError('Use at least 8 characters.');
    if (next !== again) return setError('The two new passwords do not match.');
    setBusy(true); setError('');
    try { await changePassword(current, next); } catch (e) { setError(e instanceof Error ? e.message : 'Could not change the password.'); } finally { setBusy(false); }
  }
  return (
    <Screen maxWidth={460}>
      <View style={{ flex: 1, justifyContent: 'center', gap: 20 }}>
        <Text variant="title">Set a new password</Text>
        <Text tone="muted">You signed in with a temporary password. Choose your own to continue.</Text>
        <Card style={{ gap: 16 }}>
          <TextField label="Current password" secure value={current} onChangeText={setCurrent} autoCapitalize="none" autoComplete="current-password" />
          <TextField label="New password" secure value={next} onChangeText={setNext} autoCapitalize="none" autoComplete="new-password" />
          <TextField label="New password again" secure value={again} onChangeText={setAgain} autoCapitalize="none" autoComplete="new-password" />
          {!!error && <View accessibilityRole="alert" style={{ backgroundColor: colors.dangerBg, borderRadius: 12, padding: 12 }}><Text variant="small" tone="danger">{error}</Text></View>}
          <Button title="Save password" loading={busy} onPress={submit} />
          <Button title="Sign out" variant="ghost" onPress={() => { void signOut(); }} />
        </Card>
      </View>
    </Screen>
  );
}
