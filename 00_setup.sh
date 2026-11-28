#!/usr/bin/env bash
# =============================================================================
# 00_setup.sh —— 百度 AI Studio 一次性环境（全部落在持久化目录 work/ 下）
#
#   用法：
#     ANIME=1 bash 00_setup.sh              # 装 venv + torch + sd-scripts + NoobAI(eps)
#     ANIME=1 VPRED=1 bash 00_setup.sh      # 顺便下 v-pred 底模
#     ANIME=1 TAGGER=1 bash 00_setup.sh     # 顺便装 WD14 自动打标器
#     MODEL=sd15 bash 00_setup.sh           # SD1.5 基座（不下 NoobAI）
#
#   重启环境后只需要：  cd /home/aistudio/work/sd && source ./env.sh
#
#   平台限制（必须遵守）：
#     - /home/aistudio/data 不持久化，一切写 work/
#     - 系统 site-packages 不持久化，必须 venv 到 work/
#     - apt-get 被禁用，缺系统库只能换纯 Python 方案
# =============================================================================
set -euo pipefail

WORK="${WORK:-/home/aistudio/work}"
SD_DIR="${SD_DIR:-$WORK/sd}"
VENV="${VENV:-$WORK/venv}"
PY="${PY:-python3}"
TORCH_VER="${TORCH_VER:-2.3.1}"
TORCH_VISION_VER="${TORCH_VISION_VER:-0.18.1}"
CUDA_TAG="${CUDA_TAG:-cu121}"
MODEL="${MODEL:-noob}"                 # noob | sd15 | none
ANIME="${ANIME:-1}"
VPRED="${VPRED:-1}"
TAGGER="${TAGGER:-0}"
PIP_INDEX="${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"
HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
GIT_MIRROR="${GIT_MIRROR:-}"           # 例：https://ghfast.top/https://github.com

log()  { printf '\n\033[1;36m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
warn() { printf '\n\033[1;33m[WARN]\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31m[FAIL]\033[0m %s\n' "$*" >&2; exit 1; }

# -----------------------------------------------------------------------------
# 0. 前置检查
# -----------------------------------------------------------------------------
log "工作目录: $SD_DIR"
mkdir -p "$SD_DIR"/{models,dataset,output,logs,raw,tools}
export HF_ENDPOINT

if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader | sed 's/^/    GPU: /'
else
  warn "没检测到 nvidia-smi —— 当前不是 GPU 环境，装完也跑不了训练/出图。"
fi

"$PY" -V | sed 's/^/    python: /'
if ! "$PY" -c 'import venv' >/dev/null 2>&1; then
  die "缺少 venv 模块。AI Studio 镜像一般自带；若确实没有，改用 conda 或换镜像。"
fi

# -----------------------------------------------------------------------------
# 1. venv（必须在 work/ 下，否则重启即丢）
# -----------------------------------------------------------------------------
if [ ! -x "$VENV/bin/python" ]; then
  log "创建 venv -> $VENV"
  "$PY" -m venv "$VENV"
else
  log "venv 已存在，复用"
fi
# shellcheck disable=SC1091
source "$VENV/bin/activate"
python -V | sed 's/^/    venv python: /'

pip install -q -U pip setuptools wheel -i "$PIP_INDEX" || warn "升级 pip 失败，继续"

# -----------------------------------------------------------------------------
# 2. torch（V100 = sm_70，cu121 轮子可直接用；不要装 cu124+ 的新驱动依赖）
# -----------------------------------------------------------------------------
if python -c 'import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)' >/dev/null 2>&1; then
  log "torch 已可用: $(python -c 'import torch;print(torch.__version__, torch.version.cuda)')"
else
  log "安装 torch ${TORCH_VER}+${CUDA_TAG}"
  pip install "torch==${TORCH_VER}" "torchvision==${TORCH_VISION_VER}" \
      --index-url "https://download.pytorch.org/whl/${CUDA_TAG}" || \
    die "torch 安装失败。若下载超时，改用：PIP_INDEX= 并重试，或换 TORCH_VER。"
fi

# -----------------------------------------------------------------------------
# 3. sd-scripts（kohya）—— 训练核心
# -----------------------------------------------------------------------------
SD_REPO="$SD_DIR/sd-scripts"
if [ ! -f "$SD_REPO/sdxl_train_network.py" ]; then
  log "clone kohya-ss/sd-scripts"
  rm -rf "$SD_REPO"
  git clone --depth 1 "${GIT_MIRROR}https://github.com/kohya-ss/sd-scripts.git" "$SD_REPO" \
    || die "clone 失败。试：GIT_MIRROR=https://ghfast.top/ bash 00_setup.sh"
else
  log "sd-scripts 已存在，跳过 clone"
fi

log "安装 sd-scripts 依赖"
pip install -q -r "$SD_REPO/requirements.txt" -i "$PIP_INDEX" || warn "requirements 部分失败，继续装关键包"

# -----------------------------------------------------------------------------
# 4. 推理/训练周边（sd-scripts 不依赖 diffusers，但 30/40 需要）
# -----------------------------------------------------------------------------
log "安装 diffusers / accelerate / 周边"
pip install -q -i "$PIP_INDEX" \
  "diffusers>=0.31" "transformers>=4.44" "accelerate>=0.33" "safetensors>=0.4" \
  "omegaconf>=2.3" "einops" "bitsandbytes>=0.43" "opencv-python-headless" \
  "numpy<2" "Pillow>=10" "huggingface_hub>=0.24" "tqdm" "sentencepiece" \
  "protobuf" "tensorboard" "imagesize" || warn "部分包安装失败，训练前请复查 import"

# -----------------------------------------------------------------------------
# 5. 自动打标器（可选）
# -----------------------------------------------------------------------------
if [ "$TAGGER" = "1" ]; then
  log "安装 WD14 tagger 依赖"
  pip install -q -i "$PIP_INDEX" onnxruntime-gpu onnx || pip install -q -i "$PIP_INDEX" onnxruntime onnx
fi

# -----------------------------------------------------------------------------
# 6. 底模
# -----------------------------------------------------------------------------
download_repo() {
  local repo="$1" dest="$2"
  mkdir -p "$dest"
  if compgen -G "$dest/*.safetensors" >/dev/null; then
    log "已存在 $(basename "$dest")/*.safetensors，跳过下载"
    return 0
  fi
  log "下载 $repo -> $dest （约 6.5GB）"
  if command -v huggingface-cli >/dev/null 2>&1; then
    huggingface-cli download "$repo" --local-dir "$dest" --include "*.safetensors" || \
      warn "下载中断，重跑本脚本会断点续传"
  else
    python - <<PY || warn "huggingface_hub 下载失败，可改用 ModelScope"
from huggingface_hub import snapshot_download
snapshot_download("$repo", local_dir="$dest", allow_patterns=["*.safetensors"])
PY
  fi
}

if [ "$MODEL" = "noob" ] || [ "$ANIME" = "1" ]; then
  download_repo "Laxhar/noobai-XL-1.1" "$SD_DIR/models/noob"
fi
if [ "$VPRED" = "1" ]; then
  download_repo "Laxhar/noobai-XL-Vpred-1.0" "$SD_DIR/models/noobv"
fi

# -----------------------------------------------------------------------------
# 7. env.sh —— 每次开机一条命令恢复全部环境
# -----------------------------------------------------------------------------
log "生成 env.sh"
cat > "$SD_DIR/env.sh" <<EOF
# 由 00_setup.sh 生成 —— 每次重启环境后执行：
#   cd $SD_DIR && source ./env.sh
export WORK="$WORK"
export SD_DIR="$SD_DIR"
export VENV="$VENV"
source "$VENV/bin/activate"

export HF_ENDPOINT="\${HF_ENDPOINT:-$HF_ENDPOINT}"
export HF_HOME="$WORK/hf"
export MODEL_ROOT="\${MODEL_ROOT:-models}"
export SDXL_BASE="\${SDXL_BASE:-models/noob}"
export TRANSFORMERS_CACHE="$WORK/hf/transformers"
export HF_HUB_ENABLE_HF_TRANSFER="\${HF_HUB_ENABLE_HF_TRANSFER:-0}"

export TOKENIZERS_PARALLELISM=false
export PYTHONUNBUFFERED=1
# 16G 卡碎片化严重，expandable_segments 能少一半 OOM
export PYTORCH_CUDA_ALLOC_CONF="\${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"

# 别名
alias train='bash $SD_DIR/20_train_lora.sh'
alias gen='python $SD_DIR/40_generate.py'
EOF
chmod +x "$SD_DIR/env.sh"

# -----------------------------------------------------------------------------
# 8. 自检
# -----------------------------------------------------------------------------
log "自检"
python - <<'PY'
import importlib, sys
need = ["torch", "diffusers", "transformers", "accelerate", "safetensors",
        "omegaconf", "cv2", "numpy", "PIL", "huggingface_hub"]
bad = []
for m in need:
    try:
        mod = importlib.import_module(m)
        v = getattr(mod, "__version__", "?")
        print(f"    ok   {m:16s} {v}")
    except Exception as e:
        bad.append(m)
        print(f"    FAIL {m:16s} {e}")
import torch
if torch.cuda.is_available():
    print("    cuda available:", torch.cuda.get_device_name(0),
          round(torch.cuda.get_device_properties(0).total_memory / 1024**3, 1), "GB")
else:
    print("    cuda NOT available")
sys.exit(1 if bad else 0)
PY
SELF=$?

echo
echo "============================================================"
if [ "$SELF" = "0" ]; then
  echo " 环境就绪。之后每次开机只需："
else
  echo " 有依赖缺失，见上面的 FAIL 行；重跑本脚本或单独 pip install。"
  echo " 之后每次开机仍需："
fi
echo "   cd $SD_DIR && source ./env.sh"
echo
echo " 下一步："
echo "   1) 把素材放到 $SD_DIR/raw/ ，或解压 zip 到这里"
echo "   2) python 10_dataset.py --src ./raw --dst ./dataset --name mystyle --trigger mystyle --dry-run"
echo "   3) bash 20_train_lora.sh noob mystyle"
echo "============================================================"
