import type { ExpoConfig } from 'expo/config';

// APP_VARIANT=development allows plain http (local backend). Preview and production builds are HTTPS only.
const dev = process.env.APP_VARIANT === 'development';

const config: ExpoConfig = {
  name: 'BBD Smart Scheduler',
  slug: 'bbd-smart-scheduler',
  version: '1.0.0',
  orientation: 'default',
  icon: './assets/images/icon.png',
  scheme: 'bbdscheduler',
  userInterfaceStyle: 'automatic',
  android: {
    package: 'in.ac.bbdu.smartscheduler',
    versionCode: 1,
    adaptiveIcon: {
      foregroundImage: './assets/images/android-icon-foreground.png',
      backgroundImage: './assets/images/android-icon-background.png',
      monochromeImage: './assets/images/android-icon-monochrome.png',
    },
    predictiveBackGestureEnabled: true,
    permissions: ['USE_BIOMETRIC', 'POST_NOTIFICATIONS'],
  },
  plugins: [
    'expo-router',
    'expo-secure-store',
    ['expo-splash-screen', { backgroundColor: '#0B2A5B', image: './assets/images/splash-icon.png', imageWidth: 168 }],
    ['expo-build-properties', { android: { usesCleartextTraffic: dev } }],
    'expo-local-authentication',
    'expo-notifications',
  ],
  experiments: { typedRoutes: true, reactCompiler: true },
};

export default config;
