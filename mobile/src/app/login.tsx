import { LogIn } from 'lucide-react-native';
import { useState } from 'react';
import { Image } from 'expo-image';
import { View } from 'react-native';
import Animated, { FadeInDown } from 'react-native-reanimated';
import { useAuth } from '@/auth/AuthContext';
import { Screen } from '@/components/Screen';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Text } from '@/components/ui/Text';
import { TextField } from '@/components/ui/TextField';
import { useTheme } from '@/theme/ThemeProvider';

export default function Login() {
  const { signIn } = useAuth();
  const { colors, isTablet } = useTheme();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (busy) return;
    if (!email.trim() || !password) { setError('Enter your university email and password.'); return; }
    setBusy(true); setError('');
    try { await signIn(email, password); } catch (e) { setError(e instanceof Error ? e.message : 'Unable to sign in. Please try again.'); } finally { setBusy(false); }
  }

  return (
    <Screen maxWidth={isTablet ? 460 : 560}>
      <View style={{ flex: 1, justifyContent: 'center', gap: 28, paddingVertical: 24 }}>
        <Animated.View entering={FadeInDown.duration(500)} style={{ alignItems: 'center', gap: 12 }}>
          <Image source={require('../../assets/images/logo.png')} style={{ width: 64, height: 68 }} contentFit="contain" accessibilityLabel="BBD logo" />
          <Text variant="title" style={{ textAlign: 'center' }}>BBD Smart Scheduler</Text>
          <Text tone="muted" style={{ textAlign: 'center' }}>Your timetable, always up to date.</Text>
        </Animated.View>
        <Animated.View entering={FadeInDown.delay(120).duration(500)}>
          <Card style={{ gap: 16, padding: 20 }}>
            <Text variant="heading">Sign in</Text>
            <TextField label="University email" value={email} onChangeText={setEmail} placeholder="name@bbdu.ac.in" keyboardType="email-address"
              autoCapitalize="none" autoCorrect={false} autoComplete="username" textContentType="username" returnKeyType="next" />
            <TextField label="Password" secure value={password} onChangeText={setPassword} autoCapitalize="none" autoCorrect={false}
              autoComplete="current-password" textContentType="password" returnKeyType="go" onSubmitEditing={submit} />
            {!!error && <View accessibilityRole="alert" accessibilityLiveRegion="polite" style={{ backgroundColor: colors.dangerBg, borderRadius: 12, padding: 12 }}><Text variant="small" tone="danger">{error}</Text></View>}
            <Button title="Sign in" loading={busy} onPress={submit} icon={busy ? undefined : <LogIn size={18} color={colors.onPrimary} />} />
          </Card>
        </Animated.View>
        <Text variant="caption" tone="muted" style={{ textAlign: 'center' }}>For BBD University faculty and authorised staff, School of Engineering. Accounts are created by the university.</Text>
      </View>
    </Screen>
  );
}
