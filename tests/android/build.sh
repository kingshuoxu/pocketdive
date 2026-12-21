#!/usr/bin/env bash
set -euo pipefail
: "${ANDROID_SDK_ROOT:?Set ANDROID_SDK_ROOT to your Android SDK}"
here="$(cd "$(dirname "$0")" && pwd)"
out="$(realpath -m "${1:?Pass a new output directory}")"
if [[ -e "$out" ]]; then echo "Output must not already exist" >&2; exit 1; fi
build="${ANDROID_BUILD_TOOLS:-$ANDROID_SDK_ROOT/build-tools/35.0.0}"
platform="$ANDROID_SDK_ROOT/platforms/android-28/android.jar"
mkdir -p "$out/classes" "$out/dex"
javac --release 8 -classpath "$platform" -d "$out/classes" "$here/FixtureActivity.java"
"$build/d8" --min-api 23 --lib "$platform" --output "$out/dex" \
  "$out"/classes/com/example/pocketdive/*.class
"$build/aapt" package -f -M "$here/AndroidManifest.xml" -I "$platform" -F "$out/fixture-unsigned.apk"
(cd "$out/dex"; "$build/aapt" add "$out/fixture-unsigned.apk" classes.dex)
"$build/zipalign" -f 4 "$out/fixture-unsigned.apk" "$out/fixture-aligned.apk"
keytool -genkeypair -keystore "$out/fixture.jks" -storepass fixture-test-key -keypass fixture-test-key \
  -alias fixture -keyalg RSA -keysize 2048 -validity 30 -dname 'CN=Disposable PocketDive test only'
"$build/apksigner" sign --ks "$out/fixture.jks" --ks-pass pass:fixture-test-key \
  --out "$out/fixture.apk" "$out/fixture-aligned.apk"
"$build/apksigner" verify "$out/fixture.apk"
