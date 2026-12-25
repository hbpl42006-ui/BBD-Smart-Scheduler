import { existsSync } from 'node:fs';
import { join } from 'node:path';

import type { ExpoConfig } from 'expo/config';

// APP_VARIANT=development allows plain http (local backend). Preview and production builds are HTTPS only.
const dev = process.env.APP_VARIANT === 'development';

// Firebase config for push. Used only when the file is present, so a build without it still succeeds
// (push registration then reports Firebase as not configured). The file is gitignored, so an EAS cloud build gets it
// from the EAS file environment variable GOOGLE_SERVICES_JSON (its value is the file's path on the build machine).
const googleServicesFile = process.env.GOOGLE_SERVICES_JSON
  ?? (existsSync(join(__dirname, 'google-services.json')) ? './google-services.json' : undefined);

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
    // Production builds take their versionCode from EAS (appVersionSource remote, autoIncrement in eas.json).
    // This value seeds that counter and is used by local and development builds.
    versionCode: 2,
    adaptiveIcon: {
      foregroundImage: './assets/images/android-icon-foreground.png',
      backgroundImage: './assets/images/android-icon-background.png',
      monochromeImage: './assets/images/android-icon-monochrome.png',
    },
    predictiveBackGestureEnabled: true,
    permissions: ['USE_BIOMETRIC', 'POST_NOTIFICATIONS'],
    ...(googleServicesFile ? { googleServicesFile } : {}),
  },
  plugins: [
    'expo-router',
    'expo-secure-store',
    ['expo-splash-screen', { backgroundColor: '#0B2A5B', image: './assets/images/splash-icon.png', imageWidth: 168 }],
    ['expo-build-properties', { android: { usesCleartextTraffic: dev } }],
    'expo-local-authentication',
    ['expo-notifications', {
      icon: './assets/images/android-icon-monochrome.png',
      color: '#0B2A5B',
      defaultChannel: 'timetable-updates-v1',
      sounds: ['./assets/sounds/chime.wav', './assets/sounds/bell.wav', './assets/sounds/soft.wav'],
    }],
  ],
  experiments: { typedRoutes: true, reactCompiler: true },
  owner: 'sonunipt',
  extra: { eas: { projectId: '868b3016-308e-40a3-ae99-56d29e55bc78' } },
};

export default config;
