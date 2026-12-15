#!/usr/bin/env bash
# Build a small disposable test APK. No keys or binaries are read from the repository.
set -euo pipefail
umask 077
out=$1
mkdir -p "$out"/{classes,dex}
fetch() {
  local file=$1 sum=$2 url=$3
  curl -fsSL --retry 3 --max-time 90 "$url" -o "$out/$file"
  echo "$sum  $out/$file" | sha256sum -c -
}
fetch platform.zip 16fdb74c55e59ae3ef52def135aec713508467bd56d7dabcd8c9be31fa8b20f3 https://dl.google.com/android/repository/platform-34-ext7_r03.zip
fetch tools.zip e858c4b60069d0431051b225d384413b1643e1289b00a4825aed347f25bd510f https://dl.google.com/android/repository/build-tools_r34-linux.zip
unzip -p "$out/platform.zip" android-34/android.jar > "$out/android.jar"
for tool in d8 apksigner; do
  unzip -p "$out/tools.zip" "android-14/lib/$tool.jar" > "$out/$tool.jar"
done
javac --release 8 -parameters -proc:none -encoding UTF-8 -cp "$out/android.jar" -d "$out/classes" qa/*.java
jar --create --file "$out/probe.jar" -C "$out/classes" .
java -cp "$out/d8.jar" com.android.tools.r8.D8 --min-api 29 --lib "$out/android.jar" --output "$out/dex" "$out/probe.jar"
aapt package -f -M qa/AndroidManifest.xml -I "$out/android.jar" -F "$out/base.apk"
zip -jq "$out/base.apk" "$out/dex/classes.dex"
export SIGN_PASS
SIGN_PASS=$(openssl rand -hex 24)
keytool -genkeypair -alias probe -keyalg RSA -keysize 2048 -keystore "$out/probe.p12" -validity 1 \
  -storepass:env SIGN_PASS -keypass:env SIGN_PASS -dname CN=TemporaryProbe
java -jar "$out/apksigner.jar" sign --ks "$out/probe.p12" --ks-pass env:SIGN_PASS --out "$out/test.apk" "$out/base.apk"
unset SIGN_PASS
rm -f "$out/probe.p12"
java -jar "$out/apksigner.jar" verify "$out/test.apk"
