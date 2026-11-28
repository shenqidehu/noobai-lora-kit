#!/usr/bin/env bash
# =============================================================================
# 91_venv_escape.sh —— 绕开 AI Studio Paddle 镜像对 import torch 的拦截
#
#   症状：
#     >>> import torch
#     Cannot run import torch because of system compatibility. AI Studio
#     prepared an entire environment based on PaddlePaddle already. ...
#
#   原因：镜像里 torch 这个名字被平台占了（stub 目录 / sitecustomize / .pth 注入），
#         import 一碰到就抛这句。跟显卡、跟你有没有装 torch 都无关。
#
#   解法：建一个干净的 venv。venv 的 sys.path 里没有系统 site-packages，
#         拦截器（不管装在哪一层）都加载不到。
#
#   用法：
#     bash 91_venv_escape.sh              # 诊断 + 建 venv + 装 torch + 验证
#     bash 91_venv_escape.sh --diagnose   # 只看诊断，不动手
#     bash 91_venv_escape.sh --no-torch   # 只建 venv，不装 torch
# =============================================================================
set -uo pipefail

ROOT="${ROOT:-/home/aistudio}"
VENV="${VENV:-$ROOT/venv}"
PY="${PY:-python3}"
PIP_INDEX="${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"
TORCH_VER="${TORCH_VER:-2.3.1}"
TORCHVISION_VER="${TORCHVISION_VER:-0.18.1}"
CUDA_TAG="${CUDA_TAG:-cu121}"

DIAGNOSE_ONLY=0
NO_TORCH=0
VENV_ONLY=0
for a in "$@"; do
  case "$a" in
    --diagnose) DIAGNOSE_ONLY=1 ;;
    --no-torch) NO_TORCH=1 ;;
    --venv-only) VENV_ONLY=1 ;;
  esac
done

log()  { printf '\n\033[1;36m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m[OK]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[FAIL]\033[0m %s\n' "$*" >&2; exit 1; }

# -----------------------------------------------------------------------------
# 第 0 步：诊断——拦截器到底装在哪
# -----------------------------------------------------------------------------
log "诊断"

echo "  python      : $(command -v "$PY")"
echo "  version     : $("$PY" -V 2>&1)"
echo "  PYTHONPATH  : ${PYTHONPATH:-<空>}"
echo "  PYTHONHOME  : ${PYTHONHOME:-<空>}"
echo "  PYTHONSTARTUP: ${PYTHONSTARTUP:-<空>}"
echo

"$PY" - <<'PY'
import importlib.util
import os
import site
import sys

print("  sys.path:")
for p in sys.path:
    print("    -", p)

print()
print("  find_spec('torch'):")
try:
    spec = importlib.util.find_spec("torch")
    if spec is None:
        print("    没找到（干净的：确实没装）")
    else:
        print("    origin:", spec.origin)
        print("    locations:", spec.submodule_search_locations)
        origin = spec.origin or ""
        if origin.endswith("__init__.py"):
            try:
                head = open(origin, encoding="utf-8", errors="ignore").read().splitlines()[:12]
                print("    前 12 行:")
                for line in head:
                    print("      ", line)
            except Exception as exc:
                print("    读不了:", exc)
except Exception as exc:
    print("    find_spec 抛错:", type(exc).__name__, exc)

print()
print("  site-packages 里有没有 torch / 拦截器:")
for d in set(site.getsitepackages() + [site.getusersitepackages()]):
    if not d or not os.path.isdir(d):
        continue
    t = os.path.join(d, "torch")
    if os.path.exists(t):
        kind = "目录" if os.path.isdir(t) else "文件"
        print(f"    ! {t}  ({kind})")
    for name in ("sitecustomize.py", "usercustomize.py"):
        f = os.path.join(d, name)
        if os.path.exists(f):
            print(f"    ! {f}")
    try:
        for f in os.listdir(d):
            if f.endswith(".pth"):
                print(f"    .pth {os.path.join(d, f)}")
    except Exception:
        pass

print()
for name in ("sitecustomize", "usercustomize"):
    try:
        m = __import__(name)
        print(f"  {name} 已加载: {getattr(m, '__file__', '?')}")
    except ImportError:
        print(f"  {name} 不存在")
PY

echo
echo "  import torch 的实际报错："
"$PY" -c "import torch" 2>&1 | tail -6 | sed 's/^/    /' || true

if [ "$DIAGNOSE_ONLY" = "1" ]; then
  echo
  echo "（--diagnose 模式，到此为止）"
  exit 0
fi

# -----------------------------------------------------------------------------
# 第 1 步：建 venv（关键：不带 --system-site-packages）
# -----------------------------------------------------------------------------
log "建 venv -> $VENV"

# 先把可能污染 sys.path 的环境变量清掉，否则 venv 也会继承
unset PYTHONPATH
unset PYTHONSTARTUP
export PYTHONNOUSERSITE=1

if [ -x "$VENV/bin/python" ]; then
  ok "已存在，复用"
else
  mkdir -p "$(dirname "$VENV")"
  if "$PY" -m venv "$VENV" 2>/tmp/_venv_err; then
    ok "创建成功"
  else
    warn "标准方式失败：$(tail -2 /tmp/_venv_err | tr '\n' ' ')"
    warn "改用 --without-pip + get-pip.py"
    "$PY" -m venv --without-pip "$VENV" || die "连 --without-pip 都失败，镜像可能砍了 venv 模块"
    curl -fsSL https://bootstrap.pypa.io/get-pip.py -o /tmp/get-pip.py || die "下载 get-pip.py 失败"
    "$VENV/bin/python" /tmp/get-pip.py -i "$PIP_INDEX" || die "get-pip 失败"
  fi
fi

if [ -x "$VENV/bin/python" ]; then
  VPY="$VENV/bin/python"
elif [ -x "$VENV/Scripts/python.exe" ]; then
  VPY="$VENV/Scripts/python.exe"      # Git Bash / Windows 下测试用
else
  die "$VENV 里没有 python（venv 建了但解释器缺失）"
fi

if [ -f "$VENV/bin/activate" ]; then
  # shellcheck disable=SC1091
  source "$VENV/bin/activate"
elif [ -f "$VENV/Scripts/activate" ]; then
  # shellcheck disable=SC1091
  source "$VENV/Scripts/activate"
fi
ok "已激活：$(command -v python)"

# -----------------------------------------------------------------------------
# 第 2 步：确认 venv 里没有拦截
# -----------------------------------------------------------------------------
log "确认 venv 干净"

"$VPY" - <<'PY'
import sys
bad = [p for p in sys.path if 'paddle' in p.lower()]
print("  sys.path 里有 paddle 相关路径:", bad or "没有")
print("  系统 site-packages 是否在 sys.path:", any('dist-packages' in p or ('site-packages' in p and 'venv' not in p) for p in sys.path))
PY

if "$VPY" -c "import sitecustomize" >/dev/null 2>&1; then
  warn "venv 里仍然能加载 sitecustomize —— 拦截可能更底层，继续看下面结果"
fi

if [ "$VENV_ONLY" = "1" ]; then
  ACT="$VENV/bin/activate"
  [ -f "$ACT" ] || ACT="$VENV/Scripts/activate"
  echo
  echo "（--venv-only 模式）venv 已建好：$VENV"
  echo "  手动激活： source $ACT"
  exit 0
fi

# -----------------------------------------------------------------------------
# 第 3 步：装 torch
# -----------------------------------------------------------------------------
if [ "$NO_TORCH" = "1" ]; then
  warn "跳过 torch（--no-torch）"
else
  log "装 torch ${TORCH_VER}+${CUDA_TAG}"
  if "$VPY" -c 'import torch, sys; sys.exit(0 if torch.cuda.is_available() else 1)' >/dev/null 2>&1; then
    ok "已经能用了，跳过安装"
  else
    "$VPY" -m pip install -q -U pip -i "$PIP_INDEX" || warn "升级 pip 失败，继续"
    "$VPY" -m pip install "torch==${TORCH_VER}" "torchvision==${TORCHVISION_VER}" \
      --index-url "https://download.pytorch.org/whl/${CUDA_TAG}" \
      || die "torch 装不上。网络问题可试 CUDA_TAG=cu118，或先 export PIP_INDEX="
    ok "torch 安装完成"
  fi

  log "验证"
  if "$VPY" - <<'PY'
import sys
try:
    import torch
except Exception as exc:
    print("  import torch 仍然失败：", type(exc).__name__, exc)
    sys.exit(1)
print("  torch", torch.__version__, "| 编译 CUDA", torch.version.cuda)
print("  cuda.is_available():", torch.cuda.is_available())
if torch.cuda.is_available():
    print("  GPU:", torch.cuda.get_device_name(0),
          round(torch.cuda.get_device_properties(0).total_memory / 1024 ** 3, 1), "GB")
sys.exit(0 if torch.cuda.is_available() else 2)
PY
  then
    ok "torch + CUDA 都正常"
  else
    RC=$?
    if [ "$RC" = "2" ]; then
      warn "torch 能 import，但看不到 CUDA —— 回到 90_doctor.py 查第 1/2 层（环境有没有分到 GPU）"
    else
      die "venv 里 import torch 还是失败，说明拦截在更底层（见上面诊断里的 sitecustomize / .pth）"
    fi
  fi
fi

# -----------------------------------------------------------------------------
# 第 4 步：其余依赖
# -----------------------------------------------------------------------------
log "装其余依赖"
"$VPY" -m pip install -q -i "$PIP_INDEX" \
  "diffusers>=0.31" "transformers>=4.44" "accelerate>=0.33" "safetensors>=0.4" \
  "omegaconf>=2.3" "einops" "bitsandbytes>=0.43" "opencv-python-headless" \
  "numpy<2" "Pillow>=10" "huggingface_hub>=0.24" "tqdm" "sentencepiece" \
  || warn "有包没装上，稍后可单独补"

# -----------------------------------------------------------------------------
# 第 5 步：写入口
# -----------------------------------------------------------------------------
log "写入口脚本"
cat > "$ROOT/env.sh" <<EOF
# 由 91_venv_escape.sh 生成 —— 每次重启环境后执行：
#   source $ROOT/env.sh
#
# 这个 venv 里没有系统的 site-packages，Paddle 镜像的 torch 拦截不会生效。
source "$VENV/bin/activate"

export MODEL_ROOT="$ROOT/models"
export SDXL_BASE="$ROOT/models/noob"
export HF_ENDPOINT="\${HF_ENDPOINT:-https://hf-mirror.com}"
export HF_HOME="$ROOT/hf"
export TOKENIZERS_PARALLELISM=false
export PYTHONUNBUFFERED=1
export PYTORCH_CUDA_ALLOC_CONF="\${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"
# 关键：不让任何外部 PYTHONPATH 把系统包带回来
unset PYTHONPATH
export PYTHONNOUSERSITE=1

cd "$ROOT/sd" 2>/dev/null || true
alias train='bash $ROOT/sd/20_train_lora.sh'
alias gen='python $ROOT/sd/40_generate.py'
alias api='python $ROOT/sd/50_server.py'
EOF
chmod +x "$ROOT/env.sh"

echo
echo "============================================================"
echo " venv 已就绪：$VENV"
echo " 之后每次重启环境："
echo "   source $ROOT/env.sh"
echo
echo " 验证："
echo "   python -c \"import torch; print(torch.__version__, torch.cuda.is_available())\""
echo "============================================================"

# -----------------------------------------------------------------------------
# 第 6 步：回到 01_oneclick.sh 继续装 sd-scripts 和底模（venv 已激活）
# -----------------------------------------------------------------------------
if [ "${SKIP_KIT:-0}" != "1" ] && [ -f "$ROOT/sd/01_oneclick.sh" ]; then
  echo
  log "继续装 sd-scripts 与底模（venv 模式下 pip 会装进 venv）"
  ESCAPED=1 bash "$ROOT/sd/01_oneclick.sh"
fi
