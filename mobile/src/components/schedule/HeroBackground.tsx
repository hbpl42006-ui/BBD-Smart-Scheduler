import Svg, { Defs, LinearGradient, Rect, Stop } from 'react-native-svg';
import { StyleSheet } from 'react-native';
import { useTheme } from '@/theme/ThemeProvider';

/** Soft navy gradient behind the Next class card (react-native-svg, no extra package). */
export function HeroBackground() {
  const { dark } = useTheme();
  const [from, to] = dark ? ['#1E4FB8', '#0E2A5E'] : ['#123A7A', '#071C3F'];
  return (
    <Svg style={StyleSheet.absoluteFill} preserveAspectRatio="none" viewBox="0 0 100 100">
      <Defs>
        <LinearGradient id="hero" x1="0" y1="0" x2="1" y2="1">
          <Stop offset="0" stopColor={from} />
          <Stop offset="1" stopColor={to} />
        </LinearGradient>
      </Defs>
      <Rect x="0" y="0" width="100" height="100" fill="url(#hero)" />
    </Svg>
  );
}
