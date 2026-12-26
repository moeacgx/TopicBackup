#!/usr/bin/env sh
set -eu

DEFAULT_APP_DIR="/app"
WORK_ROOT="${SELF_UPDATE_WORK_DIR:-/app/data/self_update}"
CURRENT_DIR="$WORK_ROOT/current"
PREVIOUS_DIR="$WORK_ROOT/previous"
RAW_EXECUTABLE_NAME="${SELF_UPDATE_EXECUTABLE_NAME:-}"
case "$RAW_EXECUTABLE_NAME" in
  ""|telegram-auto-clone|telegram_auto_clone|telegramautoclone)
    EXECUTABLE_NAME="topicbackup"
    ;;
  *)
    EXECUTABLE_NAME="$RAW_EXECUTABLE_NAME"
    ;;
esac

mkdir -p /app/data /app/sessions "$WORK_ROOT"

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

if [ -x "$CURRENT_DIR/$EXECUTABLE_NAME" ] && "$CURRENT_DIR/$EXECUTABLE_NAME" --version >/dev/null 2>&1; then
  cd "$CURRENT_DIR"
  exec "./$EXECUTABLE_NAME"
fi

if [ -x "$PREVIOUS_DIR/$EXECUTABLE_NAME" ] && "$PREVIOUS_DIR/$EXECUTABLE_NAME" --version >/dev/null 2>&1; then
  echo "TopicBackup: 当前自更新版本启动自检失败，回退到上一版本运行" >&2
  cd "$PREVIOUS_DIR"
  exec "./$EXECUTABLE_NAME"
fi

if [ -x "$CURRENT_DIR/$EXECUTABLE_NAME" ]; then
  echo "TopicBackup: 当前自更新版本启动自检失败，回退到镜像内置版本运行" >&2
fi

cd "$DEFAULT_APP_DIR"
exec python /app/run_server.py
