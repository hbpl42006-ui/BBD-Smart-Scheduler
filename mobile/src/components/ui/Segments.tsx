import { Pressable, View } from 'react-native';
import { radius, touch } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';
import { Text } from './Text';

/** A row of choices where one is selected (a radio group with 48dp targets). */
export function Segments<T extends string | number>({ value, options, onChange, label, disabled }: {
  value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label: string; disabled?: boolean;
}) {
  const { colors } = useTheme();
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={label} style={{ flexDirection: 'row', gap: 8, opacity: disabled ? 0.45 : 1 }}>
      {options.map(option => {
        const active = option.value === value;
        return (
          <Pressable key={String(option.value)} accessibilityRole="radio" accessibilityLabel={`${label}: ${option.label}`}
            accessibilityState={{ checked: active, disabled }} disabled={disabled} onPress={() => onChange(option.value)}
            style={{ flex: 1, minHeight: touch, borderRadius: radius.button, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 4,
              backgroundColor: active ? colors.primary : colors.background, borderWidth: 1, borderColor: active ? colors.primary : colors.border }}>
            <Text variant="bodyStrong" numberOfLines={1} tone={active ? 'onPrimary' : 'text'}>{option.label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}
