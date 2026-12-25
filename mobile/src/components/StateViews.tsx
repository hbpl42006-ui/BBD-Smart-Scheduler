import type { ReactNode } from 'react';
import { View } from 'react-native';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { Text } from '@/components/ui/Text';

export function ErrorState({ message, onRetry, title = 'Could not load your timetable' }: { message: string; onRetry?: () => void; title?: string }) {
  return (
    <Card style={{ gap: 12, alignItems: 'flex-start' }} accessibilityRole="alert">
      <Text variant="bodyStrong">{title}</Text>
      <Text tone="muted">{message}</Text>
      {onRetry && <Button title="Try again" variant="secondary" onPress={onRetry} />}
    </Card>
  );
}

export function EmptyState({ icon, title, text }: { icon?: ReactNode; title: string; text?: string }) {
  return (
    <Card style={{ alignItems: 'center', gap: 10, paddingVertical: 32 }}>
      {icon}
      <Text variant="heading" style={{ textAlign: 'center' }}>{title}</Text>
      {!!text && <Text tone="muted" style={{ textAlign: 'center' }}>{text}</Text>}
    </Card>
  );
}

export function ListSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <View style={{ gap: 12 }} accessibilityLabel="Loading">
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} height={92} radius={16} />)}
    </View>
  );
}
