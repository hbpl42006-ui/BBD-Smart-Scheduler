import type { ReactElement, ReactNode } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, View, type RefreshControlProps } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { MAX_CONTENT_WIDTH } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

/** Safe area, keyboard avoidance and a centered column that does not stretch across a tablet. */
export function Screen({ children, scroll = true, edges = ['top', 'bottom'] as ('top' | 'bottom')[], maxWidth = MAX_CONTENT_WIDTH, padded = true, refreshControl }:
  { children: ReactNode; scroll?: boolean; edges?: ('top' | 'bottom')[]; maxWidth?: number; padded?: boolean; refreshControl?: ReactElement<RefreshControlProps> }) {
  const { colors } = useTheme();
  const inner = <View style={{ width: '100%', maxWidth, alignSelf: 'center', paddingHorizontal: padded ? 20 : 0, flexGrow: 1 }}>{children}</View>;
  return (
    <SafeAreaView edges={edges} style={{ flex: 1, backgroundColor: colors.background }}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        {scroll ? <ScrollView contentContainerStyle={{ flexGrow: 1, paddingVertical: 16 }} keyboardShouldPersistTaps="handled" refreshControl={refreshControl}>{inner}</ScrollView> : inner}
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}
