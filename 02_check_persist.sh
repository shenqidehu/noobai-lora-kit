#!/usr/bin/env bash
# =============================================================================
# 02_check_persist.sh —— 验证 /home/aistudio/external-libraries 持久化到底生效没有
#
#   用法：
#     bash 02_check_persist.sh            # 第一次：打基线
#     # 然后 Notebook 菜单「重启 kernel」/ 或关掉环境重开
#     bash 02_check_persist.sh            # 第二次：对比，给结论
#
#   它检查四件事：
#     1. 目录是否在持久化区（/home/aistudio 下，且不是 /data）
#     2. 目录里到底有多少包、多大
#     3. 不加 sys.path 时系统能不能 import（能 = 你装错地方了）
#     4. 探测文件跨重启还在不在
# =============================================================================
set -uo pipefail

LIBS="${LIBS:-/home/aistudio/external-libraries}"
ROOT="${ROOT:-/home/aistudio}"
PY="${PY:-python3}"
PROBE="$LIBS/.persist_probe"
PKGS=("diffusers" "transformers" "accelerate" "safetensors" "omegaconf" "cv2" "numpy")

c_ok()   { printf '\033[32m%s\033[0m\n' "$*"; }
c_bad()  { printf '\033[31m%s\033[0m\n' "$*"; }
c_warn() { printf '\033[33m%s\033[0m\n' "$*"; }
hr()     { printf '%s\n' "------------------------------------------------------------"; }

hr
echo "1) 目录位置"
if [ ! -d "$LIBS" ]; then
  c_bad "  $LIBS 不存在 —— 还没装东西，先跑 01_oneclick.sh"
else
  case "$LIBS" in
    "$ROOT"/*) c_ok   "  $LIBS 在持久化根 $ROOT 下" ;;
    /home/aistudio/data*) c_bad "  $LIBS 在 /data 下 —— 该目录重启会还原，装这里等于没装" ;;
    *) c_warn "  $LIBS 不在 $ROOT 下，确认它所在分区是否持久" ;;
  esac
  echo "  大小：$(du -sh "$LIBS" 2>/dev/null | cut -f1)"
  echo "  顶层条目：$(ls -1 "$LIBS" 2>/dev/null | wc -l) 个"
  ls -1 "$LIBS" 2>/dev/null | head -8 | sed 's/^/    /'
  [ "$(ls -1 "$LIBS" 2>/dev/null | wc -l)" -gt 8 ] && echo "    ..."
fi

hr
echo "2) 系统路径能不能 import（能 import = 装错地方了）"
LEAK=0
for p in "${PKGS[@]}"; do
  if "$PY" -c "import $p" >/dev/null 2>&1; then
    echo "  系统里已有 $p（可能是镜像自带，也可能是你 -t 漏写装进去的）"
    LEAK=$((LEAK + 1))
  fi
done
if [ "$LEAK" -eq 0 ]; then
  c_ok "  系统路径干净，说明依赖确实只在 $LIBS 里"
fi

hr
echo "3) 加上 $LIBS 之后能不能 import"
FAIL=0
for p in "${PKGS[@]}"; do
  if PYTHONPATH="$LIBS:${PYTHONPATH:-}" "$PY" -c "import $p" >/dev/null 2>&1; then
    VER=$(PYTHONPATH="$LIBS:${PYTHONPATH:-}" "$PY" -c "import $p;print(getattr($p,'__version__','?'))" 2>/dev/null)
    printf '  \033[32mok\033[0m   %-14s %s\n' "$p" "$VER"
  else
    printf '  \033[31mMISS\033[0m %-14s\n' "$p"
    FAIL=$((FAIL + 1))
  fi
done
[ "$FAIL" -gt 0 ] && c_warn "  有 $FAIL 个包不在 $LIBS 里，重跑 01_oneclick.sh 或单独 pip install --target"

hr
echo "4) 跨重启探测"
mkdir -p "$LIBS" 2>/dev/null || true
if [ -f "$PROBE" ]; then
  c_ok "  探测文件还在：$(cat "$PROBE" 2>/dev/null)"
  echo "  -> 持久化生效（重启后目录内容没丢）"
  rm -f "$PROBE"
  echo "  已清除探测文件，下次运行重新打基线"
else
  if [ -d "$LIBS" ]; then
    date '+%Y-%m-%d %H:%M:%S' > "$PROBE" 2>/dev/null \
      && c_warn "  已打基线：$(cat "$PROBE") —— 现在重启 kernel，再跑一次本脚本" \
      || c_bad  "  写不进 $LIBS，检查权限或磁盘"
  else
    c_bad "  $LIBS 不存在，没法打基线"
  fi
fi

hr
echo "结论怎么读："
echo "  - 第 1 段：目录必须在 /home/aistudio 下、且不在 /data"
echo "  - 第 2 段：系统路径能 import 到 diffusers = 你装错地方了（漏 -t）"
echo "  - 第 3 段：全 ok 才说明依赖齐了"
echo "  - 第 4 段：重启后再跑一次，探测文件还在 = 持久化真的生效"
echo
echo "每次重启环境后的标准动作："
echo "  source /home/aistudio/env.sh"
echo "  或 Notebook 里：import sys; sys.path.append('$LIBS')"
