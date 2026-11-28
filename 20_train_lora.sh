#!/usr/bin/env bash
# =============================================================================
# 20_train_lora.sh —— LoRA 训练入口（含「破甲」相关默认值）
#
#   bash 20_train_lora.sh <mode> <name>
#     mode: sd15 | sdxl | noob | noobv
#
#   例：
#     bash 20_train_lora.sh noob  mystyle
#     bash 20_train_lora.sh noobv mystyle        # 自动加 --v_parameterization
#     EPOCHS=8 bash 20_train_lora.sh noob mystyle
#     STEPS=200 IMAGES_ONLY=1 bash 20_train_lora.sh noob smoke   # 先跑通再上全量
#
#   可调环境变量（全部有默认值）：
#     EPOCHS=6          训练轮数
#     REPEAT=10         dataset 目录前缀，需与 10_dataset.py 的 --repeat 一致
#     DIM=32 ALPHA=16   网络容量
#     UNET_LR=1e-4      UNet 学习率（二次元别超 2e-4）
#     TE_LR=5e-5        文本编码器学习率（仅 TE=1 时生效）
#     BATCH=1 GRAD_ACC=1
#     RESO=1024        分辨率（1024 或 768）
#     OPT=AdamW8bit    优化器
#     FLIP=0            左右翻转增强。**破甲必须 0**：翻转会让手/胸/解剖左右错位
#     TE=0              1 = 同时训文本编码器（NoobAI 建议 0）
#     SHUFFLE=1         caption tag 打乱 + keep_tokens 1 保触发词
#     MIN_SNR=5         0 = 关闭
#     NOISE=0.03        0 = 关闭
#     SAVE_EVERY=2      每 N epoch 存 state（断点续训用）
#     MAX_STEPS=0       0 = 不限制；配合 smoke 测试可设 200
#     SEED=42
#     EXTRA="--foo 1"   追加任意 sd-scripts 参数
# =============================================================================
set -euo pipefail

MODE="${1:-}"
NAME="${2:-}"

if [ -z "$MODE" ] || [ -z "$NAME" ]; then
  sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'
  exit 2
fi

SD_DIR="${SD_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
cd "$SD_DIR"

# 环境（重启后必须先 source env.sh；这里做一次兜底）
if [ -f "$SD_DIR/env.sh" ] && [ -z "${VIRTUAL_ENV:-}" ]; then
  # shellcheck disable=SC1091
  source "$SD_DIR/env.sh"
fi
if [ -z "${VIRTUAL_ENV:-}" ] && [ "${DRY_RUN:-0}" != "1" ]; then
  echo "[FAIL] 没有激活 venv。先执行： cd $SD_DIR && source ./env.sh" >&2
  exit 3
fi

EPOCHS="${EPOCHS:-6}"
REPEAT="${REPEAT:-10}"
DIM="${DIM:-32}"
ALPHA="${ALPHA:-16}"
UNET_LR="${UNET_LR:-1e-4}"
TE_LR="${TE_LR:-5e-5}"
BATCH="${BATCH:-1}"
GRAD_ACC="${GRAD_ACC:-1}"
RESO="${RESO:-1024}"
OPT="${OPT:-AdamW8bit}"
FLIP="${FLIP:-0}"
TE="${TE:-0}"
SHUFFLE="${SHUFFLE:-1}"
MIN_SNR="${MIN_SNR:-5}"
NOISE="${NOISE:-0.03}"
SAVE_EVERY="${SAVE_EVERY:-2}"
MAX_STEPS="${MAX_STEPS:-0}"
SEED="${SEED:-42}"
EXTRA="${EXTRA:-}"

# -----------------------------------------------------------------------------
# 底模与脚本
# -----------------------------------------------------------------------------
# MODEL_ROOT：底模根目录。01_oneclick.sh 的方案下是 /home/aistudio/models，
# 00_setup.sh 的方案下是 ./models（相对 SD_DIR）。
MODEL_ROOT="${MODEL_ROOT:-models}"
# SD_SCRIPTS：kohya sd-scripts 的位置。默认 ./sd-scripts（相对 SD_DIR），
# 95_comfyui_adapter.sh 会通过 env.sh 指到 /home/aistudio/sd-scripts。
SD_SCRIPTS="${SD_SCRIPTS:-sd-scripts}"

case "$MODE" in
  sd15)  MODEL_DIR="$MODEL_ROOT/sd15";  TRAINER="$SD_SCRIPTS/train_network.py";      VPRED_FLAG="" ;;
  sdxl)  MODEL_DIR="$MODEL_ROOT/sdxl";  TRAINER="$SD_SCRIPTS/sdxl_train_network.py"; VPRED_FLAG="" ;;
  noob)  MODEL_DIR="$MODEL_ROOT/noob";  TRAINER="$SD_SCRIPTS/sdxl_train_network.py"; VPRED_FLAG="" ;;
  noobv) MODEL_DIR="$MODEL_ROOT/noobv"; TRAINER="$SD_SCRIPTS/sdxl_train_network.py"; VPRED_FLAG="--v_parameterization" ;;
  *) echo "[FAIL] 未知 mode: $MODE（可选 sd15|sdxl|noob|noobv）" >&2; exit 2 ;;
esac

# 选底模文件：MODEL 环境变量优先；否则目录里唯一/最大的 safetensors
pick_model() {
  local dir="$1"
  if [ -n "${MODEL:-}" ] && [ -f "$MODEL" ]; then echo "$MODEL"; return 0; fi
  if [ -n "${MODEL:-}" ] && [ -f "$dir/$MODEL" ]; then echo "$dir/$MODEL"; return 0; fi
  mapfile -t cands < <(find "$dir" -maxdepth 2 -name '*.safetensors' -size +100M 2>/dev/null | sort)
  if [ "${#cands[@]}" -eq 0 ]; then
    echo ""; return 1
  elif [ "${#cands[@]}" -eq 1 ]; then
    echo "${cands[0]}"; return 0
  else
    echo "[WARN] $dir 下有多个 safetensors，自动选最大的；用 MODEL=文件名 指定：" >&2
    printf '        %s\n' "${cands[@]}" >&2
    ls -S "${cands[@]}" | head -n 1
    return 0
  fi
}

BASE="$(pick_model "$MODEL_DIR")" || {
  echo "[FAIL] $MODEL_DIR 下没有底模。先跑 00_setup.sh，或 MODEL=/path/to.safetensors 指定。" >&2
  exit 4
}
if [ -z "$BASE" ]; then
  echo "[FAIL] 没找到底模文件（$MODEL_DIR）" >&2
  exit 4
fi

# -----------------------------------------------------------------------------
# 数据集目录
# -----------------------------------------------------------------------------
DATA_DIR="dataset/${REPEAT}_${NAME}"
if [ ! -d "$DATA_DIR" ]; then
  shopt -s nullglob
  cands=(dataset/*_"${NAME}")
  shopt -u nullglob
  if [ "${#cands[@]}" -eq 1 ]; then
    DATA_DIR="${cands[0]}"
    echo "[INFO] 数据集目录自动匹配：$DATA_DIR"
  else
    echo "[FAIL] 找不到数据集目录 dataset/${REPEAT}_${NAME}" >&2
    echo "       先跑： python 10_dataset.py --src ./raw --dst ./dataset --name $NAME --repeat $REPEAT --trigger $NAME --fix" >&2
    exit 5
  fi
fi

N_IMG=$(find "$DATA_DIR" -maxdepth 1 -type f \( -name '*.png' -o -name '*.jpg' -o -name '*.jpeg' -o -name '*.webp' \) | wc -l | tr -d ' ')
if [ "$N_IMG" = "0" ]; then
  echo "[FAIL] $DATA_DIR 里没有图片" >&2
  exit 5
fi

STEPS=$((N_IMG * REPEAT * EPOCHS))
echo "============================================================"
echo " mode      : $MODE   (v-pred: $([ -n "$VPRED_FLAG" ] && echo yes || echo no))"
echo " 底模      : $BASE"
echo " 数据集    : $DATA_DIR  ($N_IMG 张)"
echo " 计划步数  : $N_IMG × $REPEAT × $EPOCHS = $STEPS"
echo " flip_aug  : $FLIP   (破甲必须 0)"
echo " 输出      : output/${NAME}.safetensors"
echo "============================================================"
echo

# -----------------------------------------------------------------------------
# 输出 / 续训
# -----------------------------------------------------------------------------
mkdir -p output logs
OUT="$PWD/output/${NAME}.safetensors"
LOG="logs/${NAME}_$(date +%Y%m%d_%H%M%S).log"

RESUME_ARGS=()
for st in "output/${NAME}-state" "output/${NAME}/state" "output/${NAME}"; do
  if [ -d "$st" ] && ls "$st" >/dev/null 2>&1; then
    if ls "$st"/*state* >/dev/null 2>&1 || ls "$st"/0* >/dev/null 2>&1; then
      echo "[INFO] 发现断点状态 $st，自动 --resume"
      RESUME_ARGS=(--resume "$st")
      break
    fi
  fi
done
if [ "${#RESUME_ARGS[@]}" -eq 0 ] && [ -f "$OUT" ]; then
  echo "[INFO] $OUT 已存在，本次会覆盖（想保留先改名）"
fi

# -----------------------------------------------------------------------------
# 参数拼装
# -----------------------------------------------------------------------------
ARGS=(
  --pretrained_model_name_or_path "$BASE"
  --train_data_dir "$(dirname "$DATA_DIR")"
  --output_dir output
  --output_name "$NAME"
  --save_model_as safetensors
  --network_module networks.lora
  --network_dim "$DIM"
  --network_alpha "$ALPHA"
  --resolution "$RESO,$RESO"
  --enable_bucket
  --min_bucket_reso 512
  --max_bucket_reso 2048
  --bucket_reso_steps 64
  --train_batch_size "$BATCH"
  --gradient_accumulation_steps "$GRAD_ACC"
  --gradient_checkpointing
  --learning_rate "$UNET_LR"
  --unet_lr "$UNET_LR"
  --text_encoder_lr "$TE_LR"
  --lr_scheduler cosine
  --lr_warmup_steps 0
  --optimizer_type "$OPT"
  --mixed_precision fp16
  --save_precision fp16
  --no_half_vae
  --mem_eff_attn
  --max_data_loader_n_workers 2
  --persistent_data_loader_workers
  --save_every_n_epochs "$SAVE_EVERY"
  --save_state
  --seed "$SEED"
  --logging_dir "logs/${NAME}_tb"
)

# TE=0（默认）：只训 UNet，NoobAI 的文本编码器已经很饱，动它容易崩
if [ "$TE" = "1" ]; then
  echo "[INFO] TE=1：同时训练文本编码器（NoobAI 上容易崩，慎用）"
else
  ARGS+=(--network_train_unet_only)
fi

# 破甲关键：flip_aug 默认关；开了就不能用 latent 缓存（缓存的是未翻转的 latent）
if [ "$FLIP" = "1" ]; then
  ARGS+=(--flip_aug)
  echo "[WARN] FLIP=1：左右翻转已开。二次元/人物 LoRA 会出现解剖错位，破甲场景务必关掉。"
else
  ARGS+=(--cache_latents --cache_latents_to_disk)
fi

if [ "$SHUFFLE" = "1" ]; then
  ARGS+=(--shuffle_caption --keep_tokens 1)
fi

if [ "$MIN_SNR" != "0" ]; then
  ARGS+=(--min_snr_gamma "$MIN_SNR")
fi

if [ "$NOISE" != "0" ]; then
  ARGS+=(--noise_offset "$NOISE")
fi

if [ -n "$VPRED_FLAG" ]; then
  ARGS+=("$VPRED_FLAG")
fi

if [ "$MAX_STEPS" != "0" ]; then
  ARGS+=(--max_train_steps "$MAX_STEPS")
else
  ARGS+=(--max_train_epochs "$EPOCHS")
fi

if [ -n "$EXTRA" ]; then
  # shellcheck disable=SC2206
  ARGS+=($EXTRA)
fi

# -----------------------------------------------------------------------------
# 启动
# -----------------------------------------------------------------------------
if [ "${DRY_RUN:-0}" = "1" ]; then
  echo "[DRY_RUN] 不会真的训练，只打印将要执行的命令："
  echo
  printf 'accelerate launch --num_cpu_threads_per_process 8 --mixed_precision fp16 \\\n  %s \\\n' "$TRAINER"
  printf '    %s\n' "${ARGS[@]}"
  if [ "${#RESUME_ARGS[@]}" -gt 0 ]; then
    printf '    %s\n' "${RESUME_ARGS[@]}"
  fi
  exit 0
fi

echo "[CMD] accelerate launch $TRAINER ... （完整参数见日志 $LOG）"
echo
set +e
accelerate launch \
  --num_cpu_threads_per_process 8 \
  --mixed_precision fp16 \
  "$TRAINER" \
  "${ARGS[@]}" \
  "${RESUME_ARGS[@]}" \
  2>&1 | tee "$LOG"
RC=${PIPESTATUS[0]}
set -e

echo
if [ "$RC" = "0" ]; then
  echo "============================================================"
  echo " 训练完成： $OUT"
  echo " 日志：     $LOG"
  echo " 下一步：   python 30_infer.py --base $MODEL_DIR --lora output --weight ${NAME}.safetensors \\"
  echo "              --prompt \"${NAME}, 1girl, solo\" --out test.png"
  echo "============================================================"
else
  echo "[FAIL] 训练退出码 $RC，看 $LOG 最后 40 行：" >&2
  tail -n 40 "$LOG" >&2
  echo >&2
  echo "常见原因：" >&2
  echo "  - OOM            -> BATCH=1 DIM=16 RESO=768 重试" >&2
  echo "  - v-pred 出噪点  -> 确认用的是 noobv 模式（自动加 --v_parameterization）" >&2
  echo "  - 找不到数据集    -> dataset 目录名必须是 {repeat}_{name}" >&2
  exit "$RC"
fi
