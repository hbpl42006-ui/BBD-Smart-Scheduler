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

## Checks

```bash
npm run typecheck && npm run lint && npm test
```
