#!/usr/bin/env bash
set -euo pipefail

CONFIG_FILE="${1:-}"
if [ -z "$CONFIG_FILE" ]; then
  if [ -f "config.json" ]; then
    CONFIG_FILE="config.json"
  else
    CONFIG_FILE="config.toml"
  fi
fi

BACKUP_DIR=$(mktemp -d)
cp -p utils.sh "$BACKUP_DIR/utils.sh"
cleanup() {
  cp -p "$BACKUP_DIR/utils.sh" utils.sh 2>/dev/null || true
  rm -rf "$BACKUP_DIR"
}
trap cleanup EXIT

python3 - << 'PY'
from pathlib import Path

p = Path("utils.sh")
text = p.read_text(encoding="utf-8")
needle = "\tlocal stock_input=$1 patched_apk=$2 patcher_args=$3 cli_jar=$4 patches_jar=$5\n"
hook = '\tpython3 "${CWD}/.github/scripts/allow-custom-pkg-prefix.py" "$patches_jar" || return 1\n'
if needle not in text:
    raise SystemExit("ERROR: Could not find patch_apk signature line in utils.sh")
if hook not in text:
    text = text.replace(needle, needle + hook, 1)
    p.write_text(text, encoding="utf-8", newline="\n")
PY

./build.sh "$CONFIG_FILE"
python3 .github/scripts/verify-apk-packages.py "$CONFIG_FILE" build
