import * as Haptics from 'expo-haptics';
import { Tabs } from 'expo-router';
import { Bell, CalendarDays, Home, PieChart, Search, User } from 'lucide-react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import type { ColorValue } from 'react-native';
import { useUnreadUpdates } from '@/api/hooks';
import { useAuth } from '@/auth/AuthContext';
import { accessOf } from '@/lib/access';
import { font } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

export default function TabsLayout() {
  const { colors, isTablet } = useTheme();
  const insets = useSafeAreaInsets(); // room for the phone's own navigation buttons or gesture bar
  // Personal tabs for anyone linked to a Faculty record, Browse for HOD, Dean, Coordinator and Super Admin.
  // href null hides a tab; the server refuses the data anyway.
  const access = accessOf(useAuth().user);
  const personal = access.has_own_timetable ? undefined : null;
  const unread = useUnreadUpdates(access.has_own_timetable).data ?? 0; // timetable changes not opened yet
  const icon = (Icon: typeof Home) => function TabIcon({ color, size }: { color: ColorValue; size: number }) { return <Icon color={String(color)} size={size} />; };
  return (
    <Tabs
      screenListeners={{ tabPress: () => { void Haptics.selectionAsync(); } }}
      screenOptions={{
        headerShown: false, tabBarActiveTintColor: colors.primary, tabBarInactiveTintColor: colors.muted,
        // Phone: bottom tab bar above the system navigation. Tablet: a navigation rail on the left.
        tabBarPosition: isTablet ? 'left' : 'bottom',
        tabBarVariant: isTablet ? 'material' : 'uikit',
        tabBarStyle: isTablet
          ? { backgroundColor: colors.card, borderRightColor: colors.border, width: 96, paddingTop: 16 + insets.top }
          : { backgroundColor: colors.card, borderTopColor: colors.border, height: 64 + insets.bottom, paddingTop: 6, paddingBottom: 8 + insets.bottom },
        tabBarLabelStyle: { fontFamily: font.medium, fontSize: 12 },
      }}>
      <Tabs.Screen name="index" options={{ title: 'Home', tabBarIcon: icon(Home), href: personal }} />
      <Tabs.Screen name="week" options={{ title: 'Week', tabBarIcon: icon(CalendarDays), href: personal }} />
      <Tabs.Screen name="workload" options={{ title: 'Workload', tabBarIcon: icon(PieChart), href: personal }} />
      <Tabs.Screen name="updates" options={{ title: 'Updates', tabBarIcon: icon(Bell), href: personal, tabBarBadge: unread > 0 ? (unread > 9 ? '9+' : unread) : undefined, tabBarAccessibilityLabel: unread > 0 ? `Updates, ${unread} new` : 'Updates' }} />
      <Tabs.Screen name="browse" options={{ title: 'Browse', tabBarIcon: icon(Search), href: access.can_browse ? undefined : null }} />
      <Tabs.Screen name="profile" options={{ title: 'Profile', tabBarIcon: icon(User) }} />
    </Tabs>
  );
}
