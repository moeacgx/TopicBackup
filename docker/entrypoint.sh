#!/usr/bin/env sh
set -eu

DEFAULT_APP_DIR="/app"
WORK_ROOT="${SELF_UPDATE_WORK_DIR:-/app/data/self_update}"
CURRENT_DIR="$WORK_ROOT/current"
PREVIOUS_DIR="$WORK_ROOT/previous"
IMAGE_ROLLBACK_MARKER=".image_version"
LEGACY_EXECUTABLE_NAME="telegram-auto-clone"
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

candidate_works() {
  candidate_dir="$1"
  [ -x "$candidate_dir/$EXECUTABLE_NAME" ] || return 1
  (cd "$candidate_dir" && "./$EXECUTABLE_NAME" --version >/dev/null 2>&1)
}

QUARANTINE_INDEX=0
FALLBACK_TO_IMAGE=0
quarantine_dir() {
  source_dir="$1"
  if [ -e "$source_dir" ] || [ -L "$source_dir" ]; then
    QUARANTINE_INDEX=$((QUARANTINE_INDEX + 1))
    source_name="${source_dir##*/}"
    failed_dir="$WORK_ROOT/failed-${source_name}-$(date +%s)-$$-${QUARANTINE_INDEX}"
    mv "$source_dir" "$failed_dir"
    echo "TopicBackup: 已将异常目录 $source_name 隔离为 ${failed_dir##*/}" >&2
  fi
}

# 旧版自更新目录只含旧可执行文件名时不再启动，隔离它，避免污染 current/previous。
if [ -d "$CURRENT_DIR" ] && [ ! -e "$CURRENT_DIR/$EXECUTABLE_NAME" ] && [ -e "$CURRENT_DIR/$LEGACY_EXECUTABLE_NAME" ]; then
  echo "TopicBackup: 检测到旧版自更新目录（仅含 $LEGACY_EXECUTABLE_NAME），隔离该目录" >&2
  FALLBACK_TO_IMAGE=1
  quarantine_dir "$CURRENT_DIR"
fi

if candidate_works "$CURRENT_DIR"; then
  # 当前版本可用时，顺便排除损坏的 previous，避免面板把它当成可回退版本。
  if [ -e "$PREVIOUS_DIR" ] && [ ! -e "$PREVIOUS_DIR/$IMAGE_ROLLBACK_MARKER" ] && ! candidate_works "$PREVIOUS_DIR"; then
    echo "TopicBackup: 上一版本目录自检失败，隔离 previous" >&2
    quarantine_dir "$PREVIOUS_DIR"
  fi
  cd "$CURRENT_DIR"
  exec "./$EXECUTABLE_NAME"
fi

if [ -e "$CURRENT_DIR" ]; then
  echo "TopicBackup: 当前自更新版本自检失败，隔离 current 并尝试回退" >&2
  FALLBACK_TO_IMAGE=1
  quarantine_dir "$CURRENT_DIR"
fi

if candidate_works "$PREVIOUS_DIR"; then
  echo "TopicBackup: 正在将上一版本切换为 current 并启动" >&2
  mv "$PREVIOUS_DIR" "$CURRENT_DIR"
  cd "$CURRENT_DIR"
  exec "./$EXECUTABLE_NAME"
fi

# 进入镜像启动分支后，previous 中的镜像回退标记已被消费；current 正常启动时仍保留该标记。
if [ -e "$PREVIOUS_DIR" ]; then
  if [ -e "$PREVIOUS_DIR/$IMAGE_ROLLBACK_MARKER" ]; then
    echo "TopicBackup: 已进入镜像内置版本，隔离已消费的 previous 回退标记目录" >&2
  else
    echo "TopicBackup: 上一版本目录无效，隔离 previous" >&2
  fi
  FALLBACK_TO_IMAGE=1
  quarantine_dir "$PREVIOUS_DIR"
fi

if [ "$FALLBACK_TO_IMAGE" -eq 1 ]; then
  echo "TopicBackup: 自更新版本不可用，回退到镜像内置版本运行" >&2
else
  echo "TopicBackup: 启动镜像内置版本" >&2
fi
cd "$DEFAULT_APP_DIR"
exec python /app/run_server.py
