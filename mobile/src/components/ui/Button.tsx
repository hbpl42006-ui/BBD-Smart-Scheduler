import { ActivityIndicator, Pressable, type PressableProps } from 'react-native';
import Animated, { useAnimatedStyle, useSharedValue, withTiming } from 'react-native-reanimated';
import { radius, touch } from '@/theme';
import { useTheme } from '@/theme/ThemeProvider';
import { Text } from './Text';

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);
type Props = Omit<PressableProps, 'children'> & { title: string; variant?: 'primary' | 'secondary' | 'ghost'; loading?: boolean; icon?: React.ReactNode };

export function Button({ title, variant = 'primary', loading, disabled, icon, onPressIn, onPressOut, style, ...rest }: Props) {
  const { colors } = useTheme();
  const scale = useSharedValue(1);
  const animated = useAnimatedStyle(() => ({ transform: [{ scale: scale.value }] }));
  const inactive = disabled || loading;
  const background = variant === 'primary' ? colors.primary : 'transparent';
  const border = variant === 'secondary' ? colors.border : 'transparent';
  const tone = variant === 'primary' ? 'onPrimary' : 'primary';
  return (
    <AnimatedPressable
      accessibilityRole="button" accessibilityState={{ disabled: !!inactive, busy: !!loading }} accessibilityLabel={title}
      disabled={inactive}
      onPressIn={event => { scale.set(withTiming(0.97, { duration: 90 })); onPressIn?.(event); }}
      onPressOut={event => { scale.set(withTiming(1, { duration: 120 })); onPressOut?.(event); }}
      style={[animated, { minHeight: touch, borderRadius: radius.button, paddingHorizontal: 20, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 8,
        backgroundColor: background, borderWidth: variant === 'secondary' ? 1 : 0, borderColor: border, opacity: inactive ? 0.6 : 1 }, style as object]}
      {...rest}>
      {loading ? <ActivityIndicator color={variant === 'primary' ? colors.onPrimary : colors.primary} /> : icon}
      <Text variant="bodyStrong" tone={tone}>{title}</Text>
    </AnimatedPressable>
  );
}
