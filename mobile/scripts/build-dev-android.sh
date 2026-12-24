#!/bin/bash
# Debug dev-client build in F:\m with a disk watchdog (stops if C: or F: < 1 GB free).
export JAVA_HOME='C:\Program Files\Android\Android Studio\jbr'
export ANDROID_HOME='F:\android_sdk' ANDROID_SDK_ROOT='F:\android_sdk'
export GRADLE_USER_HOME='F:\android_work\gradle'
export TEMP='F:\tmp' TMP='F:\tmp' npm_config_cache='F:\npm-cache'
export APP_VARIANT=development NODE_ENV=development
export GRADLE_OPTS='-Djava.io.tmpdir=F:/tmp'
LOG=/f/android_work/logs/m_build.log
cd /f/m/android
./gradlew assembleDebug --no-daemon --console=plain > "$LOG" 2>&1 &
GPID=$!
while kill -0 $GPID 2>/dev/null; do
  for d in /c /f; do
    free=$(df -BM --output=avail "$d" | tail -1 | tr -dc '0-9')
    if [ "$free" -lt 1024 ]; then
      echo "DISK LOW on $d: ${free}MB, stopping build" | tee -a "$LOG"
      ./gradlew --stop >/dev/null 2>&1; kill $GPID 2>/dev/null
    fi
  done
  sleep 20
done
wait $GPID; echo "gradle exit=$?" >> "$LOG"
tail -25 "$LOG"
df -h /c /f | tail -2
