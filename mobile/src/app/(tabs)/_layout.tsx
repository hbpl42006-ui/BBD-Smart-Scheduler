import * as Haptics from 'expo-haptics';
import { Tabs } from 'expo-router';
import { CalendarDays, Home, PieChart, User } from 'lucide-react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import type { ColorValue } from 'react-native';
import { font } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

export default function TabsLayout() {
  const { colors } = useTheme();
  const insets = useSafeAreaInsets(); // room for the phone's own navigation buttons or gesture bar
  const icon = (Icon: typeof Home) => function TabIcon({ color, size }: { color: ColorValue; size: number }) { return <Icon color={String(color)} size={size} />; };
  return (
    <Tabs
      screenListeners={{ tabPress: () => { void Haptics.selectionAsync(); } }}
      screenOptions={{
        headerShown: false, tabBarActiveTintColor: colors.primary, tabBarInactiveTintColor: colors.muted,
        tabBarStyle: { backgroundColor: colors.card, borderTopColor: colors.border, height: 64 + insets.bottom, paddingTop: 6, paddingBottom: 8 + insets.bottom },
        tabBarLabelStyle: { fontFamily: font.medium, fontSize: 12 },
      }}>
      <Tabs.Screen name="index" options={{ title: 'Home', tabBarIcon: icon(Home) }} />
      <Tabs.Screen name="week" options={{ title: 'Week', tabBarIcon: icon(CalendarDays) }} />
      <Tabs.Screen name="workload" options={{ title: 'Workload', tabBarIcon: icon(PieChart) }} />
      <Tabs.Screen name="profile" options={{ title: 'Profile', tabBarIcon: icon(User) }} />
    </Tabs>
  );
}
