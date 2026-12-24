# BBD Smart Scheduler, faculty app (Android)

Expo SDK 57, Expo Router, TypeScript. Only for faculty: own timetable, PDF, workload. Uses the existing Django API (see `API_NOTES.md`).

## Keep everything off drive C:

C: is almost full, so the SDK, Gradle, emulators and temp files live on F:.

| What | Where |
|---|---|
| Android SDK used for builds (platform 36, build tools 36.0.0, NDK 27.1.12297006, CMake 3.22.1, sdkmanager) | `F:\android_sdk` |
| Gradle cache (`GRADLE_USER_HOME`, set at user level) | `F:\android_work\gradle` |
| Emulators (`ANDROID_AVD_HOME`, set at user level): `Pixel7`, `PixelTablet` | `F:\android_work\avd` |
| Temp files for Metro, Gradle, Java | `F:\tmp` (set per session, see below) |

The emulator program and `adb` still run from the old SDK on C: (read only, nothing new is written there).

Set these in each new terminal (Git Bash) before building:

```bash
export JAVA_HOME="/c/Program Files/Android/Android Studio/jbr"
export ANDROID_HOME="F:/android_sdk" ANDROID_SDK_ROOT="F:/android_sdk"
export GRADLE_USER_HOME="F:/android_work/gradle" ANDROID_AVD_HOME="F:/android_work/avd"
export TEMP="F:\\tmp" TMP="F:\\tmp" JAVA_TOOL_OPTIONS="-Djava.io.tmpdir=F:\\tmp"
export APP_VARIANT=development    # allows http to the local backend; leave out for preview/production builds
```

`android/local.properties` must contain `sdk.dir=F\:/android_sdk`.

## API address

Copy `.env.example` to `.env`. `EXPO_PUBLIC_API_URL` includes `/api`.

- Emulator: `http://10.0.2.2:8000/api` (10.0.2.2 is the PC)
- Physical phone on the same Wi-Fi: `http://<PC IPv4 from ipconfig>:8000/api`
- Production: `https://api.bbdsmartscheduler.elyqon.online/api`

Run the backend so other devices can reach it: `python manage.py runserver 0.0.0.0:8000`.

## Run on the emulator

```bash
npm install
npx expo prebuild --platform android      # once, or after app.config.ts / plugin changes
cd android && ./gradlew assembleDebug -x lint && cd ..
"$LOCALAPPDATA/Android/Sdk/emulator/emulator.exe" -avd Pixel7 -no-snapshot -no-audio &
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
npx expo start --dev-client          # Metro; the debug app loads the JavaScript from here
```

## Run on your own Android phone (USB, uses much less disk than an emulator)

1. On the phone: Settings, About phone, tap "Build number" 7 times. Then Settings, Developer options, turn on "USB debugging".
2. Connect the USB cable, choose "File transfer", and accept the "Allow USB debugging" prompt on the phone.
3. `adb devices` must list the phone as `device` (not `unauthorized`).
4. Set `.env` to `http://<PC IPv4>:8000/api` (phone and PC on the same Wi-Fi), or keep `http://localhost:8000/api` and run `adb reverse tcp:8000 tcp:8000`.
5. `adb reverse tcp:8081 tcp:8081` (Metro), then `adb install -r android/app/build/outputs/apk/debug/app-debug.apk` and `npx expo start --dev-client`.
6. Open "BBD Smart Scheduler" on the phone.

## Build an installable APK (no Metro needed)

The release APK has the JavaScript inside, so it runs on its own. `EXPO_PUBLIC_API_URL` is baked in at build time.

```bash
npx expo prebuild --platform android --clean --no-install   # after an SDK or app.config.ts change
printf 'sdk.dir=F\\:/android_sdk\n' > android/local.properties
cd android
# local test build (http to the PC on the same Wi-Fi):
APP_VARIANT=development EXPO_PUBLIC_API_URL=http://<PC IPv4>:8000/api ./gradlew assembleRelease -x lint -PreactNativeArchitectures=x86_64,arm64-v8a
# production preview build (HTTPS only, real server):
EXPO_PUBLIC_API_URL=https://api.bbdsmartscheduler.elyqon.online/api ./gradlew assembleRelease -x lint -PreactNativeArchitectures=arm64-v8a,armeabi-v7a
```

The APK is `android/app/build/outputs/apk/release/app-release.apk`. It is signed with the debug key: fine for testing,
not for the Play Store (that needs `eas build --profile production`, see `eas.json`).

Notes for this PC: 8 GB RAM, so build only the CPUs you need (`x86_64` for the emulator, `arm64-v8a` for phones);
React Native 0.88 needs platform `android-37.0` and build tools `37.0.0` in `F:\android_sdk`. If a C++ step fails with
"ninja: failed recompaction: Permission denied", delete that library's `android/.cxx` folder and build again.

## Development build (push, reminder sounds and voice)

Expo Go cannot receive push messages or play custom notification sounds, so reminders are tested in a development build.

Windows limits paths to 260 characters and long paths are off on this PC, so the native build runs from a short copy:

```bash
robocopy "F:\BBD Smart Scheduler\mobile" F:\m /E /XD node_modules android ios .expo dist   # copy the project
cd /f/m && npm ci                                                                           # packages (cache on F:)
APP_VARIANT=development npx expo prebuild --platform android --no-install                  # android/ from app.config.ts
# android/local.properties: sdk.dir=F\:/android_sdk ; gradle.properties: reactNativeArchitectures=arm64-v8a
bash scripts/build-dev-android.sh                                                             # assembleDebug, stops if a drive drops below 1 GB
```

APK: `F:\m\android\app\build\outputs\apk\debug\app-debug.apk`

Install without a cable: `python scripts/serve_apk.py <apk>` prints a QR code; scan it on the phone (same Wi-Fi), download, Install.
With a cable: `F:\android_sdk\platform-tools\adb.exe install -r <apk>`.

Then run Metro from this folder and open the app (it finds Metro on the LAN, or scan the QR):

```bash
npx expo start --dev-client --lan
```

`google-services.json` (Firebase, gitignored) is used only when it is in this folder. Without it the build still works:
the phone schedules its own reminders, and server push shows "not set up in this build".

### Reminders on the phone
- The next 7 days of reminders are scheduled from the saved timetable (works offline), with temporary changes applied.
- A server reminder (data-only FCM message) for the same class has the same id, so only one notification shows.
- Speak aloud: chime first, then Hindi (hi-IN) or English (en-IN) at rate 0.9. No voice in Do Not Disturb.
- Profile > Class reminders: on/off, 5/10/15/30 minutes, sound, voice and language, morning summary, Send a test reminder.

### Server job
`python manage.py send_class_reminders` every minute (cron). Dry run: `python manage.py simulate_reminders --email <faculty> --at "2026-12-28 09:50"`.

## Install on a phone or tablet

- USB: `adb install -r android/app/build/outputs/apk/release/app-release.apk`
- Without USB: copy the APK to the phone (WhatsApp to yourself, Drive or cable), open it, allow "Install unknown apps" for that app once.
- Updating keeps the login; uninstalling removes it.

## What to test

| Check | How |
|---|---|
| Login and errors | wrong password, airplane mode, a non faculty account ("This app is for faculty") |
| First login | an account with a temporary password must show "Set a new password" |
| Home | next class chip (neutral, amber within 15 min, "Now"), today at a glance, tomorrow, this week strip opens Week on that day |
| Week | opens on today (Monday at the weekend), swipe days, tap a class for details; tablet: grid with the detail panel |
| Workload | hours and courses match the web Faculty Workload report for the same faculty |
| PDF | Download opens the share sheet; the file is the same as the web one |
| Offline | turn on airplane mode and reopen: saved timetable with "Last updated ..., offline"; turn it off: refreshes by itself |
| Dark mode | Profile, Appearance, Dark |
| Tablet | rail on the left, Week grid and detail side by side in landscape, detail under the grid in portrait |

## Checks

```bash
npm run typecheck && npm run lint && npm test
```
