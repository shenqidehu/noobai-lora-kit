#!/usr/bin/env bash
# =============================================================================
# 95_comfyui_adapter.sh —— 把 LoRA 训练接到别人的 ComfyUI 项目里
#
#   场景：自建项目环境起不来，fork 了别人的 ComfyUI 项目（环境是活的）。
#         这个脚本负责在那套环境里找到能用的 python，训 LoRA，训完自动
#         把权重软链进 ComfyUI 的 models/loras —— 两边共用，不重复占空间。
#
#   用法：
#     bash 95_comfyui_adapter.sh                 # 只探测并报告（不改任何东西）
#     bash 95_comfyui_adapter.sh --install       # 装 sd-scripts + 依赖
#     bash 95_comfyui_adapter.sh --env           # 生成 env.sh（指向探测到的 python）
#     bash 95_comfyui_adapter.sh --link-checkpoint  # 底模软链进 ComfyUI checkpoints
#     bash 95_comfyui_adapter.sh --link-lora        # output/ 下所有 LoRA 软链进 loras
#     bash 95_comfyui_adapter.sh --all           # 上面四个一起
#
#   为什么要软链：底模 6.5GB、LoRA 几十 MB，ComfyUI 和训练各存一份就是浪费。
#   软链之后训练和出图用的是同一份文件，改一个两边都变。
# =============================================================================
set -uo pipefail

ROOT="${ROOT:-/home/aistudio}"
SD_DIR="${SD_DIR:-$ROOT/sd}"
SD_SCRIPTS="${SD_SCRIPTS:-$ROOT/sd-scripts}"
MODEL_ROOT="${MODEL_ROOT:-$ROOT/models}"
PIP_INDEX="${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"

DO_INSTALL=0
DO_ENV=0
DO_LINK_CKPT=0
DO_LINK_LORA=0
DO_ALL=0
DRY=0

for a in "$@"; do
  case "$a" in
    --install) DO_INSTALL=1 ;;
    --env) DO_ENV=1 ;;
    --link-checkpoint) DO_LINK_CKPT=1 ;;
    --link-lora) DO_LINK_LORA=1 ;;
    --all) DO_ALL=1 ;;
    --dry-run) DRY=1 ;;
    -h|--help) sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  esac
done
[ "$DO_ALL" = "1" ] && { DO_INSTALL=1; DO_ENV=1; DO_LINK_CKPT=1; DO_LINK_LORA=1; }

log()  { printf '\n\033[1;36m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m[OK]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[FAIL]\033[0m %s\n' "$*" >&2; exit 1; }
run()  { if [ "$DRY" = "1" ]; then printf '  [DRY] %s\n' "$*"; else "$@"; fi; }

# -----------------------------------------------------------------------------
# 1. 找 ComfyUI 根目录（custom_nodes 是它的标志性目录）
# -----------------------------------------------------------------------------
log "找 ComfyUI"
COMFY=""
while IFS= read -r d; do
  cand=$(dirname "$d")
  if [ -f "$cand/main.py" ]; then
    COMFY="$cand"
    break
  fi
done < <(find "$ROOT" -maxdepth 6 -type d -name "custom_nodes" 2>/dev/null)

if [ -z "$COMFY" ]; then
  warn "没找到 ComfyUI（找的是含 main.py 的 custom_nodes 父目录）"
  echo "  手动指定： COMFY=/home/aistudio/xxx/ComfyUI bash $0"
  COMFY="${COMFY:-}"
else
  ok "ComfyUI: $COMFY"
fi

# -----------------------------------------------------------------------------
# 2. 找模型目录
# -----------------------------------------------------------------------------
LORA_DIR=""
CKPT_DIR=""
if [ -n "$COMFY" ]; then
  for d in "$COMFY/models/loras" "$COMFY/models/Lora" "$COMFY/models/LoRA"; do
    [ -d "$d" ] && LORA_DIR="$d" && break
  done
  for d in "$COMFY/models/checkpoints" "$COMFY/models/Checkpoints"; do
    [ -d "$d" ] && CKPT_DIR="$d" && break
  done
  echo "  loras       : ${LORA_DIR:-（没找到，可手动 mkdir -p $COMFY/models/loras）}"
  echo "  checkpoints : ${CKPT_DIR:-（没找到）}"
  [ -d "$COMFY/custom_nodes" ] && echo "  自定义节点  : $(ls -1 "$COMFY/custom_nodes" 2>/dev/null | wc -l) 个"
fi

# -----------------------------------------------------------------------------
# 3. 找能 import torch 的 python（这是整件事的关键）
# -----------------------------------------------------------------------------
log "找可用的 python"
PY_CANDIDATES=(python3 python)
for p in \
  "$ROOT/venv/bin/python" \
  "$ROOT/miniconda3/bin/python" \
  "$ROOT/anaconda3/bin/python" \
  /opt/conda/bin/python \
  /usr/local/bin/python3 ; do
  [ -x "$p" ] && PY_CANDIDATES+=("$p")
done
# ComfyUI 自带便携 python
if [ -n "$COMFY" ]; then
  while IFS= read -r p; do PY_CANDIDATES+=("$p"); done < <(
    find "$(dirname "$COMFY")" -maxdepth 3 -type f -name "python3*" -perm -u+x 2>/dev/null | head -5
  )
fi

GOOD_PY=""
TORCH_INFO=""
for p in "${PY_CANDIDATES[@]}"; do
  if ! command -v "$p" >/dev/null 2>&1 && [ ! -x "$p" ]; then
    continue
  fi
  info=$("$p" -c 'import torch,sys;print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "")' 2>/dev/null)
  if [ -n "$info" ]; then
    GOOD_PY="$p"
    TORCH_INFO="$info"
    break
  fi
done

if [ -n "$GOOD_PY" ]; then
  ok "python: $GOOD_PY"
  echo "  torch : $TORCH_INFO"
else
  warn "没有任何 python 能 import torch"
  echo "  先跑： bash $SD_DIR/91_venv_escape.sh"
  echo "  它建好的 venv 会被本脚本自动发现（$ROOT/venv/bin/python）"
fi

# -----------------------------------------------------------------------------
# 4. 装 sd-scripts
# -----------------------------------------------------------------------------
if [ "$DO_INSTALL" = "1" ]; then
  log "装 sd-scripts -> $SD_SCRIPTS"
  if [ -f "$SD_SCRIPTS/sdxl_train_network.py" ]; then
    ok "已存在"
  else
    run git clone --depth 1 https://github.com/kohya-ss/sd-scripts.git "$SD_SCRIPTS" \
      || die "clone 失败，试 GIT_MIRROR=https://ghfast.top/"
  fi

  if [ -z "$GOOD_PY" ]; then
    if [ "$DRY" = "1" ]; then
      warn "没有可用 python（DRY 模式继续，真实运行会在这里停下）"
    else
      die "没有可用 python，先跑 91_venv_escape.sh"
    fi
  fi
  log "装 sd-scripts 依赖（用 ${GOOD_PY:-<无>}）"
  if [ "$DRY" = "1" ]; then
    echo "  [DRY] $GOOD_PY -m pip install -r $SD_SCRIPTS/requirements.txt -i $PIP_INDEX"
  else
    "$GOOD_PY" -m pip install -q -r "$SD_SCRIPTS/requirements.txt" -i "$PIP_INDEX" \
      || warn "部分依赖失败，训练前跑一次自检"
    "$GOOD_PY" -m pip install -q -i "$PIP_INDEX" \
      "diffusers>=0.31" "accelerate>=0.33" "omegaconf>=2.3" "einops" \
      "opencv-python-headless" "numpy<2" "bitsandbytes>=0.43" "safetensors>=0.4" \
      || warn "有包没装上"
  fi
  ok "sd-scripts 就绪"
fi

# -----------------------------------------------------------------------------
# 5. 生成 env.sh（指向探测到的 python）
# -----------------------------------------------------------------------------
if [ "$DO_ENV" = "1" ]; then
  log "写 env.sh"
  if [ -z "$GOOD_PY" ]; then
    warn "没有可用 python，env.sh 只写路径，不激活环境"
  fi
  if [ "$DRY" = "1" ]; then
    echo "  [DRY] 生成 $ROOT/env.sh（python=$GOOD_PY）"
  else
    cat > "$ROOT/env.sh" <<EOF
# 由 95_comfyui_adapter.sh 生成
# python: ${GOOD_PY:-未找到}
EOF
    if [ -n "$GOOD_PY" ] && [ -f "$(dirname "$GOOD_PY")/activate" ]; then
      echo "source \"$(dirname "$GOOD_PY")/activate\"" >> "$ROOT/env.sh"
    elif [ -n "$GOOD_PY" ]; then
      cat >> "$ROOT/env.sh" <<EOF
# 直接把探测到的解释器放到 PATH 最前面
export PATH="$(dirname "$GOOD_PY"):\$PATH"
alias python="$GOOD_PY"
alias python3="$GOOD_PY"
EOF
    fi
    cat >> "$ROOT/env.sh" <<EOF

export MODEL_ROOT="$MODEL_ROOT"
export SDXL_BASE="$MODEL_ROOT/noob"
export SD_SCRIPTS="$SD_SCRIPTS"
export HF_ENDPOINT="\${HF_ENDPOINT:-https://hf-mirror.com}"
export TOKENIZERS_PARALLELISM=false
export PYTHONUNBUFFERED=1
export PYTORCH_CUDA_ALLOC_CONF="\${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"
EOF
    [ -n "$COMFY" ] && echo "export COMFYUI_HOME=\"$COMFY\"" >> "$ROOT/env.sh"
    cat >> "$ROOT/env.sh" <<EOF

cd "$SD_DIR" 2>/dev/null || true
alias train='bash $SD_DIR/20_train_lora.sh'
alias gen='python $SD_DIR/40_generate.py'
alias api='python $SD_DIR/50_server.py'
EOF
    chmod +x "$ROOT/env.sh"
    ok "$ROOT/env.sh"
  fi
fi

# -----------------------------------------------------------------------------
# 6. 底模软链进 ComfyUI
# -----------------------------------------------------------------------------
if [ "$DO_LINK_CKPT" = "1" ]; then
  log "底模 -> ComfyUI checkpoints"
  if [ -z "$CKPT_DIR" ]; then
    warn "没找到 checkpoints 目录，先确认 COMFY=$COMFY"
  else
    found=0
    for f in "$MODEL_ROOT"/noob/*.safetensors "$MODEL_ROOT"/noobv/*.safetensors; do
      [ -e "$f" ] || continue
      found=1
      dst="$CKPT_DIR/$(basename "$f")"
      if [ -e "$dst" ] || [ -L "$dst" ]; then
        echo "  已存在：$(basename "$dst")"
      else
        run ln -sf "$f" "$dst"
        echo "  链 $(basename "$f") -> $CKPT_DIR/"
      fi
    done
    [ "$found" = "0" ] && warn "$MODEL_ROOT 下没有底模，先跑 01_oneclick.sh"
  fi
fi

# -----------------------------------------------------------------------------
# 7. LoRA 软链进 ComfyUI
# -----------------------------------------------------------------------------
if [ "$DO_LINK_LORA" = "1" ]; then
  log "LoRA -> ComfyUI loras"
  if [ -z "$LORA_DIR" ]; then
    warn "没找到 loras 目录"
  else
    found=0
    for f in "$SD_DIR"/output/*.safetensors; do
      [ -e "$f" ] || continue
      found=1
      dst="$LORA_DIR/$(basename "$f")"
      if [ -e "$dst" ] || [ -L "$dst" ]; then
        echo "  已存在：$(basename "$dst")"
      else
        run ln -sf "$f" "$dst"
        echo "  链 $(basename "$f") -> $LORA_DIR/"
      fi
    done
    [ "$found" = "0" ] && warn "$SD_DIR/output 下还没有 LoRA，先训练"
  fi
fi

# -----------------------------------------------------------------------------
# 总结
# -----------------------------------------------------------------------------
log "总结"
echo "  ComfyUI     : ${COMFY:-未找到}"
echo "  可用 python : ${GOOD_PY:-无}"
echo "  torch       : ${TORCH_INFO:-无}"
echo "  sd-scripts  : $([ -f "$SD_SCRIPTS/sdxl_train_network.py" ] && echo 就绪 || echo 未安装)"
echo "  loras       : ${LORA_DIR:-未找到}"
echo "  checkpoints : ${CKPT_DIR:-未找到}"

if [ -n "$GOOD_PY" ] && [ -n "$COMFY" ]; then
  echo
  echo "============================================================"
  echo " 下一步："
  echo "   source $ROOT/env.sh"
  echo "   bash $SD_DIR/10_dataset.py --src ./raw --dst ./dataset --name mystyle --trigger mystyle --fix"
  echo "   bash $SD_DIR/20_train_lora.sh noob mystyle"
  echo "   bash $0 --link-lora            # 训完链进 ComfyUI"
  echo "============================================================"
fi
