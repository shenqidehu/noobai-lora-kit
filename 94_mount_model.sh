#!/usr/bin/env bash
# =============================================================================
# 94_mount_model.sh —— 把上传/挂载进来的底模落位到 models/ 并校验完整性
#
#   场景：你在本地下好了 NoobAI（6.5GB），通过 AI Studio 的「数据集」上传，
#         挂载后出现在 /home/aistudio/data/dataXXXXX/ 里。这个脚本负责：
#           找文件 → 校验 safetensors 头 → 软链或复制到 models/noob|noobv
#
#   用法：
#     bash 94_mount_model.sh                    # 自动扫描并落位（软链，省空间）
#     bash 94_mount_model.sh --copy             # 复制（占 6.5GB，但重启不依赖挂载）
#     bash 94_mount_model.sh --from /home/aistudio/upload
#     bash 94_mount_model.sh --dry-run          # 只看扫到什么
#
#   为什么默认软链：/home/aistudio/data 是挂载点，重启后还在，软链最省空间。
#   但如果你会「卸载数据集」，那就用 --copy。
# =============================================================================
set -uo pipefail

ROOT="${ROOT:-/home/aistudio}"
MODEL_ROOT="${MODEL_ROOT:-$ROOT/models}"
PY="${PY:-python3}"
MIN_MB="${MIN_MB:-1024}"          # 小于 1GB 的文件不当作底模
MODE="link"
DRY=0
SCAN_DIRS=()

while [ $# -gt 0 ]; do
  case "$1" in
    --copy) MODE="copy" ;;
    --link) MODE="link" ;;
    --dry-run) DRY=1 ;;
    --from) shift; SCAN_DIRS+=("$1") ;;
    --min-mb) shift; MIN_MB="$1" ;;
    -h|--help) sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  esac
  shift
done

log()  { printf '\n\033[1;36m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m[OK]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[FAIL]\033[0m %s\n' "$*" >&2; exit 1; }

if [ "${#SCAN_DIRS[@]}" -eq 0 ]; then
  SCAN_DIRS=("$ROOT/data" "$ROOT" "$ROOT/upload" "$ROOT/models")
fi

log "扫描目录"
for d in "${SCAN_DIRS[@]}"; do
  echo "  $d $([ -d "$d" ] && echo '✓' || echo '（不存在）')"
done

log "找候选（> ${MIN_MB}MB 的 .safetensors / .ckpt）"
CANDIDATES=()
while IFS= read -r f; do
  CANDIDATES+=("$f")
done < <(
  for d in "${SCAN_DIRS[@]}"; do
    [ -d "$d" ] || continue
    find "$d" -maxdepth 4 -type f \( -name '*.safetensors' -o -name '*.ckpt' \) \
      -size +"${MIN_MB}"M 2>/dev/null
  done | sort -u
)

if [ "${#CANDIDATES[@]}" -eq 0 ]; then
  warn "没找到大于 ${MIN_MB}MB 的模型文件"
  echo
  echo "检查清单："
  echo "  1) 数据集挂载了吗？  ls /home/aistudio/data"
  echo "  2) 上传的是 zip 吗？ 先解压： unzip -o xxx.zip -d /home/aistudio/upload"
  echo "  3) 文件真的下完整了吗？  本地看 SHA256 对不对"
  exit 2
fi

for f in "${CANDIDATES[@]}"; do
  printf '  %8s  %s\n' "$(du -h "$f" | cut -f1)" "$f"
done

# -----------------------------------------------------------------------------
# 校验：safetensors 头是 8 字节小端长度 + JSON
# -----------------------------------------------------------------------------
log "校验文件完整性"
VALID=()
for f in "${CANDIDATES[@]}"; do
  if "$PY" - "$f" <<'PY'
import json, struct, sys
p = sys.argv[1]
try:
    with open(p, "rb") as fh:
        raw = fh.read(8)
        if len(raw) < 8:
            print("  文件太短"); sys.exit(1)
        n = struct.unpack("<Q", raw)[0]
        if n <= 0 or n > 200 * 1024 * 1024:
            print(f"  头部长度异常 {n}"); sys.exit(1)
        head = fh.read(n)
        meta = json.loads(head)
    tensors = [k for k in meta if k != "__metadata__"]
    print(f"  {len(tensors)} 个张量")
    sys.exit(0)
except Exception as exc:
    print(f"  {type(exc).__name__}: {exc}")
    sys.exit(1)
PY
  then
    ok "$(basename "$f")"
    VALID+=("$f")
  else
    warn "$(basename "$f") 校验失败 —— 文件可能没下完整，别用它"
  fi
done

if [ "${#VALID[@]}" -eq 0 ]; then
  die "没有可用文件"
fi

# -----------------------------------------------------------------------------
# 落位：按文件名判断 eps / v-pred
# -----------------------------------------------------------------------------
log "落位（$MODE）"
mkdir -p "$MODEL_ROOT/noob" "$MODEL_ROOT/noobv"

for f in "${VALID[@]}"; do
  base=$(basename "$f")
  lower=$(printf '%s' "$base" | tr '[:upper:]' '[:lower:]')
  case "$lower" in
    *vpred*|*v-pred*|*v_pred*) target="$MODEL_ROOT/noobv" ;;
    *) target="$MODEL_ROOT/noob" ;;
  esac
  dst="$target/$base"

  if [ "$DRY" = "1" ]; then
    echo "  [DRY] $f  ->  $dst"
    continue
  fi

  if [ -e "$dst" ] || [ -L "$dst" ]; then
    echo "  已存在，跳过：$dst"
    continue
  fi

  if [ "$MODE" = "copy" ]; then
    echo "  复制 $base -> $target/（6.5GB 要几分钟）"
    cp -v "$f" "$dst" || warn "复制失败：$f"
  else
    ln -sf "$f" "$dst"
    echo "  软链 $dst -> $f"
  fi
done

# -----------------------------------------------------------------------------
# 收尾：给个能直接用的命令
# -----------------------------------------------------------------------------
log "结果"
for d in "$MODEL_ROOT/noob" "$MODEL_ROOT/noobv"; do
  [ -d "$d" ] || continue
  n=$(find "$d" -maxdepth 1 -type f -o -type l 2>/dev/null | wc -l)
  echo "  $d : $n 个"
  ls -lh "$d" 2>/dev/null | tail -n +2 | sed 's/^/    /'
done

echo
echo "============================================================"
echo " 下一步："
echo "   source $ROOT/env.sh"
echo "   bash $ROOT/sd/20_train_lora.sh noob mystyle"
echo
echo " 确认能加载："
echo "   python -c \"from diffusers import StableDiffusionXLPipeline as P; import glob; f=glob.glob('$MODEL_ROOT/noob/*.safetensors')[0]; p=P.from_single_file(f, add_watermarker=False); print('ok', type(p.scheduler).__name__)\""
echo "============================================================"
