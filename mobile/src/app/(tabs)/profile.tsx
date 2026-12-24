import { LogOut } from 'lucide-react-native';
import { useAuth } from '@/auth/AuthContext';
import { Screen } from '@/components/Screen';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Text } from '@/components/ui/Text';

export default function ProfileScreen() {
  const { user, signOut } = useAuth();
  return (
    <Screen>
      <Text variant="title" style={{ marginBottom: 16 }}>Profile</Text>
      <Card style={{ gap: 6, marginBottom: 16 }}>
        <Text variant="heading">{user?.faculty?.name || user?.display_name || user?.email}</Text>
        <Text tone="muted">{user?.email}</Text>
      </Card>
      <Button title="Sign out" variant="secondary" icon={<LogOut size={18} color="#0B2A5B" />} onPress={() => { void signOut(); }} />
    </Screen>
  );
}
