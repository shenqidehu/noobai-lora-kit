#!/usr/bin/env bash
# =============================================================================
# 98_status.sh —— 一条命令看清进度，并告诉你下一步做什么
#
#   bash 98_status.sh
#
# 它只读不写：检查环境、sd-scripts、底模、素材、LoRA，然后给出唯一的下一步。
# 卡住的时候先跑它，别猜。
# =============================================================================
set -uo pipefail

ROOT="${ROOT:-/home/aistudio}"
SD_DIR="${SD_DIR:-$ROOT/sd}"
MODEL_ROOT="${MODEL_ROOT:-$ROOT/models}"
COMFY="${COMFY:-$ROOT/sd-comfyui}"
PY="${PY:-}"
PYTHONPATH="${PYTHONPATH:-}"

ok()   { printf '\033[1;32m ✅ \033[0m%s\n' "$*"; }
no()   { printf '\033[1;31m ❌ \033[0m%s\n' "$*"; }
warn() { printf '\033[1;33m ⚠️  \033[0m%s\n' "$*"; }
hr()   { printf '%s\n' "────────────────────────────────────────────────────────────"; }

NEXT=()
add_next() { NEXT+=("$*"); }

hr
echo " 环境"
hr

# ---- 找 python ----
if [ -z "$PY" ]; then
  for cand in \
    "$COMFY/venv/bin/python3" \
    "$ROOT/venv-sd/bin/python3" \
    "$ROOT/venv/bin/python3" \
    "$(command -v python3 2>/dev/null)"; do
    [ -x "$cand" ] || continue
    if "$cand" -c "import torch" >/dev/null 2>&1; then PY="$cand"; break; fi
  done
fi

if [ -z "$PY" ]; then
  no "没有能 import torch 的 python"
  add_next "bash $SD_DIR/91_venv_escape.sh"
else
  info=$("$PY" -c 'import torch;print(torch.__version__, torch.cuda.is_available())' 2>/dev/null)
  if [ -z "$info" ]; then
    no "python $PY 但 import torch 失败"
    add_next "用这个解释器试：$PY -c 'import torch' 2>&1 | head -3"
    add_next "如果是 PaddlePaddle 拦截：bash $SD_DIR/91_venv_escape.sh"
  else
    ver=${info%% *}
    cuda=${info##* }
    if [ "$cuda" = "True" ]; then
      ok "python $("$PY" -V 2>&1 | awk '{print $2}')   torch $ver   cuda True"
    else
      warn "torch $ver 但 cuda False（没分到 GPU？）"
      add_next "回项目页「启动环境」选 V100，或跑 bash $SD_DIR/90_doctor.py"
    fi
  fi
  echo "     解释器：$PY"
  nv=$("$PY" -c 'import numpy;print(numpy.__version__)' 2>/dev/null)
  case "$nv" in
    1.*) ok "numpy $nv" ;;
    2.*) no "numpy $nv —— 必须降到 1.26.4：$PY -m pip install 'numpy==1.26.4'"
         add_next "$PY -m pip install 'numpy==1.26.4'" ;;
    *)   warn "numpy 未知" ;;
  esac
fi

hr
echo " sd-scripts"
hr

if [ -f "$ROOT/sd-scripts/sdxl_train_network.py" ]; then
  ok "已就绪：$ROOT/sd-scripts"
elif [ -f "$SD_DIR/sd-scripts/sdxl_train_network.py" ]; then
  ok "已就绪：$SD_DIR/sd-scripts"
else
  no "没装"
  add_next "cd $ROOT && git clone --depth 1 https://ghfast.top/https://github.com/kohya-ss/sd-scripts.git sd-scripts"
fi

hr
echo " 底模"
hr

mapfile -t CKPTS < <(find "$ROOT" -maxdepth 4 -name "*.safetensors" -size +2G \
  -not -path "*/output/*" 2>/dev/null | head -10)

if [ "${#CKPTS[@]}" -gt 0 ]; then
  for f in "${CKPTS[@]}"; do
    printf '   %6s  %s\n' "$(du -h "$f" | cut -f1)" "$f"
  done
  ok "找到 ${#CKPTS[@]} 个底模文件"
else
  no "没有任何 >2GB 的 .safetensors"
  add_next "bash $SD_DIR/97_fetch_any.sh noobai      # 6.5GB，多源自动重试"
fi

hr
echo " 素材与产物"
hr

RAW_N=0
[ -d "$SD_DIR/raw" ] && RAW_N=$(find "$SD_DIR/raw" -maxdepth 1 -type f \( -name '*.png' -o -name '*.jpg' -o -name '*.jpeg' -o -name '*.webp' \) 2>/dev/null | wc -l)
if [ "$RAW_N" -gt 0 ]; then
  ok "raw/ 有 $RAW_N 张图"
else
  warn "raw/ 是空的"
  add_next "把 20~40 张同画风的图放进 $SD_DIR/raw/"
fi

DS_N=0
[ -d "$SD_DIR/dataset" ] && DS_N=$(find "$SD_DIR/dataset" -maxdepth 2 -type f -name '*.png' -o -maxdepth 2 -type f -name '*.jpg' 2>/dev/null | wc -l)
if [ "$DS_N" -gt 0 ]; then
  ok "dataset/ 已整理 $DS_N 张"
else
  warn "dataset/ 还没整理"
  [ "$RAW_N" -gt 0 ] && add_next "python $SD_DIR/10_dataset.py --src ./raw --dst ./dataset --name mystyle --trigger mystyle --fix"
fi

LORA_N=0
[ -d "$SD_DIR/output" ] && LORA_N=$(find "$SD_DIR/output" -maxdepth 1 -name '*.safetensors' 2>/dev/null | wc -l)
if [ "$LORA_N" -gt 0 ]; then
  ok "output/ 有 $LORA_N 个 LoRA"
  ls -lh "$SD_DIR/output"/*.safetensors 2>/dev/null | sed 's/^/   /'
else
  warn "output/ 还没有 LoRA"
  [ "$DS_N" -gt 0 ] && add_next "bash $SD_DIR/20_train_lora.sh noob mystyle"
fi

hr
echo " ComfyUI"
hr

if [ -d "$COMFY" ]; then
  ok "目录：$COMFY"
  for d in "$COMFY/models/loras" "$COMFY/models/checkpoints"; do
    [ -d "$d" ] || continue
    n=$(find "$d" -maxdepth 1 \( -name '*.safetensors' -o -type l \) 2>/dev/null | wc -l)
    printf '   %-32s %s 个\n' "$d" "$n"
  done
  if [ "$LORA_N" -gt 0 ]; then
    linked=$(find "$COMFY/models/loras" -maxdepth 1 -type l 2>/dev/null | wc -l)
    [ "$linked" -eq 0 ] && add_next "bash $SD_DIR/95_comfyui_adapter.sh --link-lora --link-checkpoint"
  fi
else
  warn "没找到 $COMFY"
fi

hr
echo " 下一步"
hr

if [ "${#NEXT[@]}" -eq 0 ]; then
  ok "全部就绪。可以直接出图："
  echo
  echo "   source $ROOT/env.sh"
  echo "   python $SD_DIR/40_generate.py --prompts $SD_DIR/prompts.example.txt --seeds 1-4 --unlock --rating explicit --grid --outdir out"
else
  i=1
  for cmd in "${NEXT[@]}"; do
    printf ' %d) %s\n' "$i" "$cmd"
    i=$((i + 1))
  done
fi
hr
