import { Eye, EyeOff } from 'lucide-react-native';
import { useState } from 'react';
import { Pressable, TextInput, View, type TextInputProps } from 'react-native';
import { font, radius, touch } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';
import { Text } from './Text';

type Props = TextInputProps & { label: string; secure?: boolean };

export function TextField({ label, secure, style, ...rest }: Props) {
  const { colors } = useTheme();
  const [hidden, setHidden] = useState(!!secure);
  const [focused, setFocused] = useState(false);
  return (
    <View style={{ gap: 6 }}>
      <Text variant="small" style={{ fontFamily: font.medium }}>{label}</Text>
      <View style={{ minHeight: touch, borderRadius: radius.button, borderWidth: focused ? 2 : 1, borderColor: focused ? colors.primary : colors.border, backgroundColor: colors.card, flexDirection: 'row', alignItems: 'center' }}>
        <TextInput
          {...rest}
          accessibilityLabel={label}
          secureTextEntry={hidden}
          onFocus={event => { setFocused(true); rest.onFocus?.(event); }}
          onBlur={event => { setFocused(false); rest.onBlur?.(event); }}
          placeholderTextColor={colors.muted}
          style={[{ flex: 1, minHeight: touch - 2, paddingHorizontal: 14, fontFamily: font.regular, fontSize: 16, color: colors.text }, style]}
        />
        {secure && (
          <Pressable accessibilityRole="button" accessibilityLabel={hidden ? 'Show password' : 'Hide password'} hitSlop={6}
            onPress={() => setHidden(value => !value)} style={{ width: touch, height: touch, alignItems: 'center', justifyContent: 'center' }}>
            {hidden ? <Eye size={20} color={colors.muted} /> : <EyeOff size={20} color={colors.muted} />}
          </Pressable>
        )}
      </View>
    </View>
  );
}
