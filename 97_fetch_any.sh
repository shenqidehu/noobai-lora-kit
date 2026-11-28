#!/usr/bin/env bash
# =============================================================================
# 97_fetch_any.sh —— 下载失败时自动换源（GitHub 仓库 / HF 底模都能拉）
#
#   用法：
#     bash 97_fetch_any.sh sd-scripts      # 下 kohya-ss/sd-scripts
#     bash 97_fetch_any.sh noobai          # 下 NoobAI-XL 1.1 底模（6.5GB）
#     bash 97_fetch_any.sh noobai-vpred    # 下 v-pred 版
#     bash 97_fetch_any.sh list            # 只列出每个目标会试哪些源
#
#   行为：按顺序试每个镜像，第一个成功的就停；全部失败才报错。
#         仓库还会退一步走 zip 下载（有些环境 git 不通但 HTTP 通）。
#
#   可调：
#     THREADS=16        模型分段下载的线程数
#     ROOT=/home/aistudio
#     TIMEOUT=180       单个源最多等多久（秒）
# =============================================================================
set -uo pipefail

ROOT="${ROOT:-/home/aistudio}"
THREADS="${THREADS:-16}"
TIMEOUT="${TIMEOUT:-180}"
TARGET="${1:-}"
PY="${PY:-python3}"

log()  { printf '\n\033[1;36m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m[OK]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[FAIL]\033[0m %s\n' "$*" >&2; exit 1; }

# -----------------------------------------------------------------------------
# GitHub 仓库：git clone 多源 + zip 兜底
# -----------------------------------------------------------------------------
fetch_repo() {
  local slug="$1" dest="$2" branch="${3:-master}"
  local sources=(
    "https://github.com/${slug}.git"
    "https://ghfast.top/https://github.com/${slug}.git"
    "https://gh-proxy.com/https://github.com/${slug}.git"
    "https://ghproxy.net/https://github.com/${slug}.git"
    "https://kkgithub.com/${slug}.git"
    "https://gitclone.com/github.com/${slug}.git"
  )

  for s in "${sources[@]}"; do
    echo "  → $s"
    rm -rf "$dest"
    if timeout "$TIMEOUT" git clone --depth 1 "$s" "$dest" 2>/tmp/_fetch_err; then
      ok "clone 成功：$s"
      return 0
    fi
    echo "    ✗ $(tail -1 /tmp/_fetch_err 2>/dev/null | cut -c1-100)"
  done

  warn "所有 git 源都不通，改用 zip 下载"
  local zips=(
    "https://ghfast.top/https://github.com/${slug}/archive/refs/heads/${branch}.zip"
    "https://gh-proxy.com/https://github.com/${slug}/archive/refs/heads/${branch}.zip"
    "https://codeload.github.com/${slug}/zip/refs/heads/${branch}"
    "https://github.com/${slug}/archive/refs/heads/${branch}.zip"
  )
  for z in "${zips[@]}"; do
    echo "  → $z"
    rm -f /tmp/_repo.zip
    if timeout "$TIMEOUT" wget -q --timeout=60 --tries=1 -O /tmp/_repo.zip "$z" && [ -s /tmp/_repo.zip ]; then
      rm -rf /tmp/_repo_x && mkdir -p /tmp/_repo_x
      if "$PY" -c "import zipfile;zipfile.ZipFile('/tmp/_repo.zip').extractall('/tmp/_repo_x')" 2>/dev/null; then
        rm -rf "$dest"
        # zip 里通常多一层 sd-scripts-master/
        local inner
        inner=$(find /tmp/_repo_x -maxdepth 1 -mindepth 1 -type d | head -1)
        if [ -n "$inner" ]; then mv "$inner" "$dest"; else mv /tmp/_repo_x/* "$dest" 2>/dev/null; fi
        ok "zip 成功：$z"
        return 0
      fi
    fi
    echo "    ✗ 下载或解压失败"
  done
  return 1
}

# -----------------------------------------------------------------------------
# HF 模型：列文件 → 多线程下 → ModelScope 兜底
# -----------------------------------------------------------------------------
list_hf_files() {
  local repo="$1"
  "$PY" - "$repo" <<'PY' 2>/dev/null
import json, sys, urllib.request
repo = sys.argv[1]
for base in ("https://hf-mirror.com", "https://huggingface.co"):
    try:
        with urllib.request.urlopen(f"{base}/api/models/{repo}", timeout=25) as r:
            data = json.loads(r.read().decode())
        for item in data.get("siblings", []):
            name = item.get("rfilename", "")
            if name.endswith(".safetensors"):
                print(f"{base}/{repo}/resolve/main/{name}\t{name.split('/')[-1]}")
        break
    except Exception:
        continue
PY
}

fetch_model() {
  local repo="$1" dest="$2"
  mkdir -p "$dest"

  if compgen -G "$dest/*.safetensors" >/dev/null 2>&1; then
    ok "已存在：$(ls "$dest"/*.safetensors | head -1)"
    return 0
  fi

  echo "  列文件（hf-mirror / huggingface）..."
  local pairs
  pairs=$(list_hf_files "$repo")
  if [ -z "$pairs" ]; then
    warn "HF API 不通（镜像和官网都失败）"
  else
    echo "$pairs" | while IFS=$'\t' read -r url name; do echo "    找到 $name"; done
    local dl="$ROOT/sd/93_parallel_download.py"
    if [ -f "$dl" ]; then
      local failed=0
      while IFS=$'\t' read -r url name; do
        [ -z "$url" ] && continue
        log "多线程下载 $name"
        if ! "$PY" "$dl" --url "$url" --out "$dest/$name" --threads "$THREADS" --insecure; then
          failed=1
        fi
      done <<< "$pairs"
      if [ "$failed" = "0" ] && compgen -G "$dest/*.safetensors" >/dev/null 2>&1; then
        ok "下载完成"
        return 0
      fi
      warn "多线程下载没成功"
    else
      warn "找不到 $dl，改用单线程"
      while IFS=$'\t' read -r url name; do
        [ -z "$url" ] && continue
        timeout "$TIMEOUT" wget -c --timeout=60 -O "$dest/$name" "$url" || true
      done <<< "$pairs"
      if compgen -G "$dest/*.safetensors" >/dev/null 2>&1; then
        ok "下载完成"
        return 0
      fi
    fi
  fi

  # ---- ModelScope 兜底 ----
  warn "试 ModelScope"
  if ! command -v modelscope >/dev/null 2>&1; then
    "$PY" -m pip install -q modelscope -i https://pypi.tuna.tsinghua.edu.cn/simple \
      || warn "modelscope 装不上，跳过"
  fi
  if command -v modelscope >/dev/null 2>&1; then
    for mid in "$repo" "AI-ModelScope/$(basename "$repo")" "AI-ModelScope/${repo##*/}"; do
      echo "  → modelscope $mid"
      if timeout 1800 modelscope download --model "$mid" --local_dir "$dest" 2>/dev/null; then
        if compgen -G "$dest/*.safetensors" >/dev/null 2>&1; then
          ok "ModelScope 成功：$mid"
          return 0
        fi
      fi
    done
  fi

  return 1
}

# -----------------------------------------------------------------------------
# 目标定义
# -----------------------------------------------------------------------------
case "$TARGET" in
  sd-scripts)
    log "下 kohya-ss/sd-scripts"
    fetch_repo "kohya-ss/sd-scripts" "$ROOT/sd-scripts" "master" \
      || die "sd-scripts 所有源都失败。最后手段：本地下 zip 再上传（见 UPLOAD.md）"
    ls "$ROOT/sd-scripts" | head -8
    ;;

  noobai)
    log "下 Laxhar/noobai-XL-1.1（约 6.5GB）"
    fetch_model "Laxhar/noobai-XL-1.1" "$ROOT/models/noob" \
      || die "底模所有源都失败。见下面手动方案"
    ls -lh "$ROOT/models/noob"
    ;;

  noobai-vpred)
    log "下 Laxhar/noobai-XL-Vpred-1.0（约 6.5GB）"
    fetch_model "Laxhar/noobai-XL-Vpred-1.0" "$ROOT/models/noobv" \
      || die "v-pred 底模所有源都失败"
    ls -lh "$ROOT/models/noobv"
    ;;

  list)
    cat <<'TXT'
可用目标：

  sd-scripts      kohya-ss/sd-scripts（GitHub，几 MB）
                  源：github / ghfast.top / gh-proxy.com / ghproxy.net
                      / kkgithub.com / gitclone.com
                  git 全不通时退到 zip：ghfast / gh-proxy / codeload / 直连

  noobai          Laxhar/noobai-XL-1.1（HF，6.5GB）
                  源：hf-mirror.com API → 多线程分段下载
                      兜底：ModelScope（Laxhar/… 或 AI-ModelScope/…）

  noobai-vpred    Laxhar/noobai-XL-Vpred-1.0（同上）

手动方案（脚本全失败时）：
  1) 本地浏览器打开 https://hf-mirror.com/Laxhar/noobai-XL-1.1/tree/main
  2) 下 .safetensors 那个文件
  3) 上传到 AI Studio「数据集」→ 挂载 → bash 94_mount_model.sh
TXT
    ;;

  *)
    sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'
    echo
    echo "可用目标： sd-scripts | noobai | noobai-vpred | list"
    exit 2
    ;;
esac
