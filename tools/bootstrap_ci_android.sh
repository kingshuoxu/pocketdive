#!/usr/bin/env bash
# Install the same verified Google SDK components used in the local proof.
set -euo pipefail
: "${ANDROID_SDK_ROOT:?Set ANDROID_SDK_ROOT to a dedicated output directory}"
: "${ANDROID_AVD_HOME:?Set ANDROID_AVD_HOME to a dedicated output directory}"
mkdir -p "$ANDROID_SDK_ROOT" "$ANDROID_AVD_HOME/pocket-test.avd"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
while read -r sum source; do
  file="${source##*/}"
  (curl -fsSL --retry 2 --max-time 180 "https://dl.google.com/android/repository/$source" -o "$file" &&
    printf '%s  %s\n' "$sum" "$file" | sha1sum -c) &
  pids+=("$!")
done <<'ARCHIVES'
9a4e52b1d55bd2e24216b150aafae2503d3efba6 platform-28_r06.zip
2cfaa0bbb2336e9ec18ed3ecea84fa2e2af607bc build-tools_r35_linux.zip
ea47cb02c83c6194957d618fe62c3d68bccd7f38 platform-tools_r37.0.4-linux.zip
632639d71ab7f72fd5c4a25c8c1a91371e3027f9 emulator-linux_x64-17187113.zip
d47a85c8f4e9fd57df97814ad8884eeb0f3a0ef0 sys-img/android/x86_64-28_r04.zip
ARCHIVES
for pid in "${pids[@]}"; do wait "$pid"; done
unzip -q platform-28_r06.zip -d platform
unzip -q build-tools_r35_linux.zip -d build
unzip -q x86_64-28_r04.zip -d system
unzip -q platform-tools_r37.0.4-linux.zip -d "$ANDROID_SDK_ROOT"
unzip -q emulator-linux_x64-17187113.zip -d "$ANDROID_SDK_ROOT"
mkdir -p "$ANDROID_SDK_ROOT/platforms" "$ANDROID_SDK_ROOT/build-tools" "$ANDROID_SDK_ROOT/system-images/android-28/default"
mv platform/android-9 "$ANDROID_SDK_ROOT/platforms/android-28"
mv build/android-15 "$ANDROID_SDK_ROOT/build-tools/35.0.0"
mv system/x86_64 "$ANDROID_SDK_ROOT/system-images/android-28/default/"
cat > "$ANDROID_AVD_HOME/pocket-test.ini" <<EOF
avd.ini.encoding=UTF-8
path=$ANDROID_AVD_HOME/pocket-test.avd
target=android-28
EOF
cat > "$ANDROID_AVD_HOME/pocket-test.avd/config.ini" <<'EOF'
AvdId=pocket-test
PlayStore.enabled=false
abi.type=x86_64
hw.cpu.arch=x86_64
hw.cpu.ncore=2
hw.ramSize=2048
hw.lcd.width=480
hw.lcd.height=800
hw.lcd.density=160
hw.gpu.enabled=yes
hw.gpu.mode=swiftshader
hw.keyboard=yes
disk.dataPartition.size=2G
image.sysdir.1=system-images/android-28/default/x86_64/
tag.id=default
tag.display=Default
EOF
