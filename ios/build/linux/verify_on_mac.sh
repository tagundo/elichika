#!/bin/bash
# Checks of a Linux-built IPA that need Apple's own tools: ios/build/linux/verify_on_mac.sh FILE.ipa...
set -euo pipefail
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
for ipa in "$@"; do
  rm -rf "$work/app"
  ditto -x -k "$ipa" "$work/app"
  app=$(echo "$work"/app/Payload/*.app)
  codesign --verify --deep --strict --verbose=2 "$app"
  # The debug symbols are no loadable image; the game's 32-bit helper slices are not asked for.
  find "$app" -name '*.dSYM' -prune -o -type f -print0 | while IFS= read -r -d '' file; do
    if file -b "$file" | grep -q 'Mach-O.*arm64'; then
      xcrun dyld_info -arch arm64 -validate_only "$file"
    fi
  done
  plutil -extract CFBundleIdentifier raw "$app/Info.plist"
  echo "OK $ipa"
done
