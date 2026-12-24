import { Download } from 'lucide-react-native';
import { useState } from 'react';
import { ActivityIndicator, Pressable, View } from 'react-native';
import { Text } from '@/components/ui/Text';
import { downloadMyPdf } from '@/lib/pdf';
import { radius } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';

/** 44 dp download icon for screen headers (Home, Week). Shows a spinner while busy and a short error under it. */
export function PdfIconButton({ fileName }: { fileName: string }) {
  const { colors } = useTheme();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run() {
    setBusy(true); setError('');
    try { await downloadMyPdf(fileName); } catch (e) { setError(e instanceof Error ? e.message : 'Download failed.'); } finally { setBusy(false); }
  }
  return (
    <View style={{ alignItems: 'flex-end', gap: 4, maxWidth: 220 }}>
      <Pressable accessibilityRole="button" accessibilityLabel="Download my timetable PDF" accessibilityState={{ busy }} onPress={run} disabled={busy} hitSlop={4}
        style={{ width: 44, height: 44, marginLeft: 8, borderRadius: radius.button, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.card, alignItems: 'center', justifyContent: 'center' }}>
        {busy ? <ActivityIndicator color={colors.primary} /> : <Download size={20} color={colors.primary} />}
      </Pressable>
      {!!error && <Text variant="caption" tone="danger" accessibilityRole="alert" style={{ textAlign: 'right' }}>{error}</Text>}
    </View>
  );
}
