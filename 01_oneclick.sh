#!/usr/bin/env bash
# =============================================================================
# 01_oneclick.sh —— 按 AI Studio 官方持久化方案，一键装好 SDXL / NoobAI LoRA 全套
#
#   对应平台欢迎页第 3、4 段说明：
#     !mkdir /home/aistudio/external-libraries
#     !pip install xxx -t /home/aistudio/external-libraries     ← 截图示例漏了 -t
#     import sys; sys.path.append('/home/aistudio/external-libraries')
#
#   截图里的 `!pip install beautifulsoup4` 没有 -t，装进系统 site-packages，
#   重启环境就没了。本脚本一律带 -t，且只装缺的包。
#
#   用法（AI Studio 终端里，先点「启动环境」选 GPU）：
#     bash 01_oneclick.sh
#     MODEL=noobv TAGGER=1 bash 01_oneclick.sh
#     MODEL=none bash 01_oneclick.sh        # 只装环境，不下 6.5GB 底模
#     DRY_RUN=1 bash 01_oneclick.sh         # 只打印将要执行的命令
#
#   之后每次重启环境：
#     终端     source /home/aistudio/env.sh
#     Notebook import sys; sys.path.append('/home/aistudio/external-libraries')
# =============================================================================
set -euo pipefail

# ---- 可覆盖 ------------------------------------------------------------------
ROOT="${ROOT:-/home/aistudio}"
LIBS="${LIBS:-$ROOT/external-libraries}"
SD_DIR="${SD_DIR:-$ROOT/sd}"
SD_SCRIPTS="${SD_SCRIPTS:-$ROOT/sd-scripts}"
MODEL_DIR="${MODEL_DIR:-$ROOT/models}"
PY="${PY:-python3}"
PIP_INDEX="${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"
HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
GIT_MIRROR="${GIT_MIRROR:-}"
MODEL="${MODEL:-noob}"          # noob | noobv | both | none
VPRED="${VPRED:-1}"             # MODEL=noob 时是否顺带下 v-pred
TAGGER="${TAGGER:-0}"
TORCH_VER="${TORCH_VER:-2.3.1}"
TORCHVISION_VER="${TORCHVISION_VER:-0.18.1}"
CUDA_TAG="${CUDA_TAG:-cu121}"
DRY_RUN="${DRY_RUN:-0}"

log()  { printf '\n\033[1;36m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[FAIL]\033[0m %s\n' "$*" >&2; exit 1; }
run()  { if [ "$DRY_RUN" = "1" ]; then printf '  [DRY] %s\n' "$*"; else "$@"; fi; }

export HF_ENDPOINT

# 装到哪：venv 里就装 venv（91_venv_escape.sh 模式），否则装到 external-libraries
if [ -n "${VIRTUAL_ENV:-}" ]; then
  PIP_ARGS=()
  echo "  安装目标   当前 venv（$VIRTUAL_ENV）"
else
  PIP_ARGS=(--target "$LIBS")
  echo "  安装目标   $LIBS"
fi
if [ "${#PIP_ARGS[@]}" -gt 0 ]; then PIP_DESC="--target $LIBS"; else PIP_DESC=""; fi

# -----------------------------------------------------------------------------
# 0. 预检
# -----------------------------------------------------------------------------
log "预检"
echo "  持久化根   $ROOT"
echo "  依赖目录   $LIBS"
echo "  项目目录   $SD_DIR"
echo "  底模目录   $MODEL_DIR"
echo "  dry-run    $DRY_RUN"

command -v "$PY" >/dev/null 2>&1 || die "找不到 $PY"
"$PY" -V | sed 's/^/  /'

# ---- 平台拦截检测：AI Studio 的 Paddle 镜像会拦住 import torch --------------
if [ "${ESCAPED:-0}" != "1" ]; then
  TORCH_ERR=$("$PY" -c "import torch" 2>&1 || true)
  if printf '%s' "$TORCH_ERR" | grep -qi "PaddlePaddle\|system compatibility"; then
    warn "检测到 AI Studio Paddle 镜像拦截 import torch："
    printf '%s\n' "$TORCH_ERR" | head -3 | sed 's/^/    /'
    if [ -f "$(dirname "$0")/91_venv_escape.sh" ]; then
      log "自动改用 venv 方案（91_venv_escape.sh），它会绕开拦截后回来继续"
      bash "$(dirname "$0")/91_venv_escape.sh"
      exit $?
    else
      die "需要 91_venv_escape.sh 来绕开拦截，但同目录下没有它"
    fi
  fi
fi

GPU_OK=0
if command -v nvidia-smi >/dev/null 2>&1; then
  if nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null | sed 's/^/  GPU: /'; then
    GPU_OK=1
  fi
fi
if [ "$GPU_OK" = "0" ]; then
  warn "没检测到 GPU。先回项目页点「启动环境」并选 GPU（V100 16G 起步），否则训练/出图跑不了。"
  warn "依赖仍会装好（持久化），只是这次跑不了推理。"
fi

AVAIL_GB=$(df -BG --output=avail "$ROOT" 2>/dev/null | tail -1 | tr -dc '0-9' || true)
if [ -n "${AVAIL_GB:-}" ]; then
  echo "  可用磁盘   ${AVAIL_GB}G"
  if [ "${AVAIL_GB:-0}" -lt 20 ] 2>/dev/null; then
    warn "可用空间不足 20G，装 torch + 底模可能失败，先清理 $ROOT 下的旧文件。"
  fi
fi

# -----------------------------------------------------------------------------
# 1. 目录骨架
# -----------------------------------------------------------------------------
log "建目录"
run mkdir -p "$LIBS" "$SD_DIR/logs" "$SD_DIR/dataset" "$SD_DIR/output" "$SD_DIR/raw" "$MODEL_DIR"

# -----------------------------------------------------------------------------
# 2. 依赖：只装缺的，全部 --target 到持久化目录
# -----------------------------------------------------------------------------
have() { "$PY" -c "import $1" >/dev/null 2>&1; }

TORCH_IN_LIBS=0
log "torch"
if "$PY" -c 'import torch, sys; sys.exit(0 if torch.cuda.is_available() else 1)' >/dev/null 2>&1; then
  echo "  系统 torch 可用：$("$PY" -c 'import torch;print(torch.__version__, torch.version.cuda)')"
elif "$PY" -c 'import torch' >/dev/null 2>&1; then
  echo "  已装 torch，但 CUDA 不可用 —— 大概率是环境没启动 GPU，先启动再重跑。"
else
  log "torch ${TORCH_VER}+${CUDA_TAG} -> $LIBS"
  if [ "$DRY_RUN" = "1" ]; then
    echo "  [DRY] pip install $PIP_DESC torch==${TORCH_VER} torchvision==${TORCHVISION_VER} --index-url https://download.pytorch.org/whl/${CUDA_TAG}"
  else
    pip install -q ${PIP_ARGS[@]+"${PIP_ARGS[@]}"} "torch==${TORCH_VER}" "torchvision==${TORCHVISION_VER}" \
      --index-url "https://download.pytorch.org/whl/${CUDA_TAG}" \
      || die "torch 安装失败：网络或 CUDA_TAG 不对（V100 用 cu121）"
    TORCH_IN_LIBS=1
  fi
fi

log "其余依赖（缺什么装什么）"
MISSING=()
check_pkg() { # $1=import 名  $2=pip 名
  if have "$1"; then
    echo "  ok   $2"
  else
    echo "  miss $2"
    MISSING+=("$2")
  fi
}
# numpy 必须 <2：装的是 2.x 时 diffusers/sd-scripts 都会炸，所以单独判版本
if "$PY" -c 'import numpy, sys; sys.exit(0 if int(numpy.__version__.split(".")[0]) < 2 else 1)' >/dev/null 2>&1; then
  NUMPY_VER=$("$PY" -c 'import numpy;print(numpy.__version__)' 2>/dev/null || echo '?')
  echo "  ok   numpy $NUMPY_VER"
else
  echo "  miss numpy<2（当前不是 1.x）"
  MISSING+=("numpy<2")
fi
check_pkg PIL "Pillow>=10"
check_pkg safetensors "safetensors>=0.4"
check_pkg omegaconf "omegaconf>=2.3"
check_pkg cv2 "opencv-python-headless"
check_pkg einops "einops"
check_pkg transformers "transformers>=4.44"
check_pkg accelerate "accelerate>=0.33"
check_pkg diffusers "diffusers>=0.31"
check_pkg huggingface_hub "huggingface_hub>=0.24"
check_pkg bitsandbytes "bitsandbytes>=0.43"
check_pkg tqdm "tqdm"
check_pkg sentencepiece "sentencepiece"
if [ "$TAGGER" = "1" ]; then
  check_pkg onnxruntime "onnxruntime-gpu"
  check_pkg onnx "onnx"
fi

if [ "${#MISSING[@]}" -gt 0 ]; then
  echo "  -> ${MISSING[*]}"
  if [ "$DRY_RUN" = "1" ]; then
    echo "  [DRY] pip install $PIP_DESC $(printf '%q ' "${MISSING[@]}")-i $PIP_INDEX"
  else
    pip install -q --upgrade ${PIP_ARGS[@]+"${PIP_ARGS[@]}"} "${MISSING[@]}" -i "$PIP_INDEX" \
      || warn "有包没装上，稍后手动：pip install --target $LIBS <包名> -i $PIP_INDEX"
  fi
else
  echo "  依赖齐全，跳过"
fi

# -----------------------------------------------------------------------------
# 3. sd-scripts
# -----------------------------------------------------------------------------
log "sd-scripts"
if [ -f "$SD_SCRIPTS/sdxl_train_network.py" ]; then
  echo "  已存在：$SD_SCRIPTS"
else
  run git clone --depth 1 "${GIT_MIRROR}https://github.com/kohya-ss/sd-scripts.git" "$SD_SCRIPTS" \
    || die "clone 失败。试：GIT_MIRROR=https://ghfast.top/ bash 01_oneclick.sh"
fi

if [ -f "$SD_SCRIPTS/requirements.txt" ]; then
  log "sd-scripts 依赖"
  if [ "$DRY_RUN" = "1" ]; then
    echo "  [DRY] pip install $PIP_DESC -r $SD_SCRIPTS/requirements.txt -i $PIP_INDEX"
  else
    pip install -q --upgrade ${PIP_ARGS[@]+"${PIP_ARGS[@]}"} -r "$SD_SCRIPTS/requirements.txt" -i "$PIP_INDEX" \
      || warn "requirements 部分失败，训练前跑一次自检"
  fi
fi

# -----------------------------------------------------------------------------
# 4. 底模
# -----------------------------------------------------------------------------
download_model() {
  local repo="$1" dest="$2"
  local here
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  run mkdir -p "$dest"
  if [ "$DRY_RUN" != "1" ] && compgen -G "$dest/*.safetensors" >/dev/null 2>&1; then
    echo "  已存在 $dest/*.safetensors，跳过"
    return 0
  fi
  log "下载 $repo -> $dest（约 6.5GB）"
  if [ "$DRY_RUN" = "1" ]; then
    echo "  [DRY] 多线程：93_parallel_download.py --url <resolve> --out $dest/xxx.safetensors"
    echo "  [DRY] 回退：  snapshot_download('$repo', local_dir='$dest')"
    return 0
  fi

  # ---- 优先：多线程分段下载（16 线程，断了重跑接着下）----
  if [ "${PARALLEL:-1}" != "0" ] && [ -f "$here/93_parallel_download.py" ]; then
    log "用多线程下载器（PARALLEL=0 可关，THREADS=${THREADS:-16}）"
    local pairs
    pairs=$("$PY" - "$repo" "$dest" <<'PY' 2>/dev/null || true
import json, sys, urllib.request
repo, dest = sys.argv[1], sys.argv[2]
api = f"https://hf-mirror.com/api/models/{repo}"
try:
    with urllib.request.urlopen(api, timeout=30) as r:
        data = json.loads(r.read().decode())
except Exception:
    sys.exit(0)
for item in data.get("siblings", []):
    name = item.get("rfilename", "")
    if name.endswith(".safetensors"):
        base = name.split("/")[-1]
        print(f"https://hf-mirror.com/{repo}/resolve/main/{name}\t{dest}/{base}")
PY
)
    if [ -n "$pairs" ]; then
      local failed=0
      while IFS=$'\t' read -r url out; do
        [ -z "$url" ] && continue
        echo "  -> $(basename "$out")"
        if ! "$PY" "$here/93_parallel_download.py" --url "$url" --out "$out" \
             --threads "${THREADS:-16}" --insecure; then
          failed=1
          break
        fi
      done <<< "$pairs"
      if [ "$failed" = "0" ] && compgen -G "$dest/*.safetensors" >/dev/null 2>&1; then
        echo "  多线程下载完成"
        return 0
      fi
      warn "多线程下载没成功，回退到 huggingface_hub"
    fi
  fi

  # ---- 回退：huggingface_hub ----
  PYTHONPATH="$LIBS:${PYTHONPATH:-}" "$PY" - "$repo" "$dest" <<'PY' || warn "下载中断，重跑本脚本会续传"
import sys
from huggingface_hub import snapshot_download
repo, dest = sys.argv[1], sys.argv[2]
snapshot_download(repo, local_dir=dest, allow_patterns=["*.safetensors"])
PY
}

case "$MODEL" in
  noob)  download_model "Laxhar/noobai-XL-1.1" "$MODEL_DIR/noob"
         [ "$VPRED" = "1" ] && download_model "Laxhar/noobai-XL-Vpred-1.0" "$MODEL_DIR/noobv" ;;
  noobv) download_model "Laxhar/noobai-XL-Vpred-1.0" "$MODEL_DIR/noobv" ;;
  both)  download_model "Laxhar/noobai-XL-1.1" "$MODEL_DIR/noob"
         download_model "Laxhar/noobai-XL-Vpred-1.0" "$MODEL_DIR/noobv" ;;
  none)  echo "  跳过底模（MODEL=none）" ;;
  *)     die "MODEL 只能是 noob / noobv / both / none" ;;
esac

# -----------------------------------------------------------------------------
# 5. 两个入口：env.sh（终端）+ env.py（Notebook）
# -----------------------------------------------------------------------------
log "写入口脚本"
if [ "$DRY_RUN" = "1" ]; then
  echo "  [DRY] 生成 $ROOT/env.sh 与 $ROOT/env.py"
else
  cat > "$ROOT/env.sh" <<EOF
# 由 01_oneclick.sh 生成 —— 每次重启环境后执行：
#   source $ROOT/env.sh
export LIBS="$LIBS"
export PYTHONPATH="$LIBS:\${PYTHONPATH:-}"
export MODEL_ROOT="$MODEL_DIR"
export SDXL_BASE="$MODEL_DIR/noob"
export HF_ENDPOINT="\${HF_ENDPOINT:-$HF_ENDPOINT}"
export HF_HOME="$ROOT/hf"
export TOKENIZERS_PARALLELISM=false
export PYTHONUNBUFFERED=1
export PYTORCH_CUDA_ALLOC_CONF="\${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"
EOF

  if [ "$TORCH_IN_LIBS" = "1" ]; then
    cat >> "$ROOT/env.sh" <<EOF
# torch 在 $LIBS 里，把它自带的 CUDA 运行库加进搜索路径
export LD_LIBRARY_PATH="$LIBS/torch/lib:\${LD_LIBRARY_PATH:-}"
EOF
  fi

  cat >> "$ROOT/env.sh" <<EOF

cd "$SD_DIR" 2>/dev/null || true
alias train='bash $SD_DIR/20_train_lora.sh'
alias gen='python $SD_DIR/40_generate.py'
alias api='python $SD_DIR/50_server.py'
EOF

  cat > "$ROOT/env.py" <<EOF
# Notebook 单元格：每次 kernel 启动跑一次
import sys
sys.path.insert(0, "$LIBS")
EOF

  chmod +x "$ROOT/env.sh" 2>/dev/null || true
fi

# -----------------------------------------------------------------------------
# 6. 自检
# -----------------------------------------------------------------------------
log "自检"
RC=0
if [ "$DRY_RUN" = "1" ]; then
  echo "  [DRY] 跳过真实 import 检查"
else
  PYTHONPATH="$LIBS:${PYTHONPATH:-}" "$PY" - <<'PY' || RC=$?
import importlib, sys
need = ["torch", "diffusers", "transformers", "accelerate", "safetensors",
        "omegaconf", "cv2", "numpy", "PIL", "huggingface_hub"]
bad = []
for m in need:
    try:
        mod = importlib.import_module(m)
        print(f"    ok   {m:16s} {getattr(mod, '__version__', '?')}")
    except Exception as e:
        bad.append(m)
        print(f"    FAIL {m:16s} {e}")
try:
    import torch
    print("    cuda:", torch.cuda.is_available(),
          torch.cuda.get_device_name(0) if torch.cuda.is_available() else "")
except Exception:
    pass
sys.exit(1 if bad else 0)
PY
fi

echo
echo "============================================================"
if [ "$RC" = "0" ]; then
  echo " 安装完成。之后每次重启环境："
else
  echo " 有依赖缺失（见上面 FAIL）。重跑本脚本，或手动："
  echo "   pip install --target $LIBS <包名> -i $PIP_INDEX"
  echo " 之后每次重启环境："
fi
echo
echo "   终端     source $ROOT/env.sh"
echo "   Notebook import sys; sys.path.append('$LIBS')"
echo
echo " 下一步："
echo "   1) 把 10_dataset.py 等脚本放到 $SD_DIR/"
echo "   2) python $SD_DIR/10_dataset.py --src ./raw --dst ./dataset --name mystyle --trigger mystyle --dry-run"
echo "   3) bash $SD_DIR/20_train_lora.sh noob mystyle"
echo "   4) python $SD_DIR/50_server.py --base $MODEL_DIR/noob --port 7860 --token TOKEN"
echo "============================================================"
