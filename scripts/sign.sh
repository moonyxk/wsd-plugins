#!/usr/bin/env bash
set +x
set -euo pipefail

if [ -z "${WSD_PLUGIN_SIGNING_KEY:-}" ]; then
  echo '::error::Set the WSD_PLUGIN_SIGNING_KEY repository secret before publishing.'
  exit 1
fi

workspace="${GITHUB_WORKSPACE:?GITHUB_WORKSPACE is required}"
package="${1:?Package path is required}"
key_file="$workspace/.wsd-signing-key"
sign_log="$workspace/target/sign-output.log"
if [ -e "$key_file" ] || [ -L "$key_file" ] || [ -e "$sign_log" ] || [ -L "$sign_log" ]; then
  echo '::error::Signing scratch files already exist; refusing to overwrite them.'
  exit 1
fi

umask 077
set -C
trap 'rm -f -- "$key_file" "$sign_log"' EXIT
printf '%s\n' "$WSD_PLUGIN_SIGNING_KEY" > "$key_file"
unset WSD_PLUGIN_SIGNING_KEY
if ! "$workspace/target/tooling/bin/wsd-plugin" sign "$package" --key "$key_file" > "$sign_log" 2>&1; then
  echo '::error::Signing failed; CLI output suppressed to protect the key.'
  exit 1
fi
