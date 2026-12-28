#!/bin/sh
set -eu
cd "$(dirname "$0")"
# Prefer an explicit environment. Homebrew isolates its Whisper package.
if [ -n "${WHISPER_PYTHON:-}" ]; then
  exec "$WHISPER_PYTHON" service.py "$@"
fi
if python3 -c 'import whisper' >/dev/null 2>&1; then
  exec python3 service.py "$@"
fi
if command -v brew >/dev/null 2>&1; then
  py="$(brew --prefix openai-whisper)/libexec/bin/python"
  if [ -x "$py" ]; then exec "$py" service.py "$@"; fi
fi
echo 'Set WHISPER_PYTHON to a Python executable with openai-whisper installed.' >&2
exit 1
