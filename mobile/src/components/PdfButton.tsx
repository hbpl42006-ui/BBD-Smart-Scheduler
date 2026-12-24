import { Download } from 'lucide-react-native';
import { useState } from 'react';
import { View } from 'react-native';
import { Button } from '@/components/ui/Button';
import { Text } from '@/components/ui/Text';
import { downloadMyPdf } from '@/lib/pdf';
import { useTheme } from '@/theme/ThemeProvider';

/** "Download my timetable (PDF)" with a busy state and a plain error under it. */
export function PdfButton({ fileName, variant = 'secondary', title = 'Download PDF' }: { fileName: string; variant?: 'primary' | 'secondary'; title?: string }) {
  const { colors } = useTheme();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run() {
    setBusy(true); setError('');
    try { await downloadMyPdf(fileName); } catch (e) { setError(e instanceof Error ? e.message : 'Download failed.'); } finally { setBusy(false); }
  }
  return (
    <View style={{ gap: 6 }}>
      <Button title={busy ? 'Preparing PDF' : title} variant={variant} loading={busy} onPress={run}
        icon={busy ? undefined : <Download size={18} color={variant === 'primary' ? colors.onPrimary : colors.primary} />} />
      {!!error && <Text variant="caption" tone="danger" accessibilityRole="alert">{error}</Text>}
    </View>
  );
}
