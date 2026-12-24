#!/bin/bash
# 科技圈大事记 · 在群晖 NAS（或任何 Linux 机器）上启动
#
# 群晖的系统里没有 Python 3，所以首次运行时会把上一层目录里的 python-runtime.tar.gz
# （从 python-build-standalone 下载的免安装版）解压到 runtime/，之后都用它来运行网站。
#
# 用法：在群晖「控制面板 → 任务计划」里新建「触发的任务 → 用户定义的脚本」，
#       事件选「开机」，用户选 root，脚本里写一行（路径按实际位置改）：
#           bash /volume1/<共享文件夹>/tech-chronicle/nas/start.sh
#       网站已经在运行时再执行这个脚本不会有任何影响，所以放心重复运行。
#
# 注意：这个脚本目前只在电脑上检查过语法，还没有在真实的群晖 NAS 上运行过。

# ---- 可以按需修改的设置 ----
PORT=8765
LISTEN="127.0.0.1"   # 只有本机能访问，外面的设备通过 Tailscale 进来；想让大家庭局域网直接访问就改成 0.0.0.0
ALLOW_HOSTS=()       # 额外允许访问的地址，例如 ("nas.local")。Tailscale 的地址不用写，默认就允许

# ---- 以下不用改 ----
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME="$APP_DIR/runtime"
PY="$RUNTIME/bin/python3"
LOG="$APP_DIR/data/server.log"

mkdir -p "$APP_DIR/data"

if [ ! -x "$PY" ]; then
  echo "$(date '+%Y-%m-%d %H:%M:%S') 第一次运行，正在解压运行环境……"
  rm -rf "$RUNTIME.tmp"
  mkdir -p "$RUNTIME.tmp" || exit 1
  # 先解压到临时目录再整体改名，中途被打断也不会留下半套文件
  if ! tar -xzf "$APP_DIR/python-runtime.tar.gz" -C "$RUNTIME.tmp" --strip-components=1; then
    echo "解压 python-runtime.tar.gz 失败，请确认这个文件和本脚本上一次目录放在一起。" >&2
    rm -rf "$RUNTIME.tmp"
    exit 1
  fi
  rm -rf "$RUNTIME"
  mv "$RUNTIME.tmp" "$RUNTIME"
fi

# 日志超过 5 MB 就换一个，免得越积越多
if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG" 2>/dev/null || echo 0)" -gt 5000000 ]; then
  mv -f "$LOG" "$LOG.1"
fi

ARGS=(--port "$PORT" --listen "$LISTEN")
for host in ${ALLOW_HOSTS[@]+"${ALLOW_HOSTS[@]}"}; do
  ARGS+=(--allow-host "$host")
done

cd "$APP_DIR" || exit 1
export PYTHONUTF8=1
# 网站已经在运行的话，server.py 会自己退出，不会出现第二份
SETSID="$(command -v setsid || true)"
echo "$(date '+%Y-%m-%d %H:%M:%S') 启动网站（端口 $PORT）"
${SETSID:+"$SETSID"} nohup "$PY" server.py "${ARGS[@]}" >>"$LOG" 2>&1 &
