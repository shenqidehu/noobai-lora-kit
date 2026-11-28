#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
10_dataset.py —— 数据体检 / 整理 / 建 sd-scripts 目录 / 补 caption 模板

两段式用法（先看，再改）：

  # 1) 只体检，不动文件
  python 10_dataset.py --src ./raw --dst ./dataset --name mystyle --trigger mystyle --dry-run

  # 2) 确认后执行：重命名 + 建 10_mystyle 目录 + 缺的 caption 补模板
  python 10_dataset.py --src ./raw --dst ./dataset --name mystyle --repeat 10 --trigger mystyle --fix

产出结构（sd-scripts 只认这个）：

  dataset/
    10_mystyle/
      img_001.png
      img_001.txt
      ...

体检项：
  - 尺寸（短边 < --min-side 会警告；SDXL 基座低于 768 明显掉质量）
  - 完全重复（内容 md5）
  - 缺 caption
  - 步数估算 = 张数 × repeat × epochs
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import statistics
import sys
from pathlib import Path

try:  # Windows 控制台默认 GBK，强制 UTF-8 输出，Linux 下无副作用
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
CAPTION_EXT = ".txt"

C_OK = "\033[32m"
C_WARN = "\033[33m"
C_ERR = "\033[31m"
C_DIM = "\033[2m"
C_END = "\033[0m"


def color(s: str, c: str, enable: bool = True) -> str:
    return f"{c}{s}{C_END}" if enable else s


def md5_of(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def image_size(path: Path):
    """返回 (w, h)；PIL 缺失时返回 None。"""
    try:
        from PIL import Image  # noqa: WPS433
    except Exception:
        return None
    try:
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None


def find_images(src: Path, recursive: bool) -> list[Path]:
    it = src.rglob("*") if recursive else src.glob("*")
    files = [p for p in it if p.is_file() and p.suffix.lower() in IMG_EXT]
    return sorted(files, key=lambda p: (p.parent.as_posix(), p.name.lower()))


def find_caption(img: Path) -> Path | None:
    for cand in (img.with_suffix(CAPTION_EXT), img.with_suffix(".caption")):
        if cand.exists():
            return cand
    return None


def fmt_size(w: int, h: int) -> str:
    return f"{w}x{h}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="LoRA 数据体检 / 整理")
    ap.add_argument("--src", default="./raw", help="原图目录（默认 ./raw）")
    ap.add_argument("--dst", default="./dataset", help="输出目录（默认 ./dataset）")
    ap.add_argument("--name", required=True, help="LoRA 名，用于目录 10_<name> 和触发词缺省值")
    ap.add_argument("--repeat", type=int, default=10, help="repeat 次数，目录前缀（默认 10）")
    ap.add_argument("--trigger", default=None, help="触发词，缺省等于 --name")
    ap.add_argument("--min-side", type=int, default=768, help="短边告警阈值（默认 768）")
    ap.add_argument("--epochs", type=int, default=6, help="仅用于步数估算（默认 6）")
    ap.add_argument("--mode", choices=["copy", "move", "symlink"], default="copy",
                    help="整理方式（默认 copy，最安全）")
    ap.add_argument("--caption-ext", default=".txt", help="caption 扩展名（默认 .txt）")
    ap.add_argument("--template", default="{trigger}, ", help="补 caption 的模板")
    ap.add_argument("--no-recursive", action="store_true", help="不递归子目录")
    ap.add_argument("--force", action="store_true", help="目标目录非空时清空重建")
    ap.add_argument("--dry-run", action="store_true", help="只报告，不改文件")
    ap.add_argument("--fix", action="store_true", help="执行整理（不写就等于 dry-run）")
    ap.add_argument("--json", default=None, help="把体检结果写到这个 json 路径")
    args = ap.parse_args(argv)

    src = Path(args.src).expanduser().resolve()
    dst = Path(args.dst).expanduser().resolve()
    trigger = args.trigger or args.name
    do_fix = args.fix and not args.dry_run

    if not src.is_dir():
        print(color(f"[FAIL] 源目录不存在: {src}", C_ERR))
        return 2

    images = find_images(src, recursive=not args.no_recursive)
    if not images:
        print(color(f"[FAIL] {src} 下没有图片（支持 {', '.join(sorted(IMG_EXT))}）", C_ERR))
        return 2

    # ---------------- 体检 ----------------
    print(f"\n扫描 {src}")
    print(f"  找到图片 {len(images)} 张\n")

    rows, hashes, no_pil = [], {}, False
    small, dup_groups = [], {}
    for p in images:
        size = image_size(p)
        if size is None:
            no_pil = True
            w = h = 0
        else:
            w, h = size
        digest = md5_of(p)
        cap = find_caption(p)
        rows.append({"path": p, "w": w, "h": h, "md5": digest, "caption": cap})
        hashes.setdefault(digest, []).append(p)
        if size and min(w, h) < args.min_side:
            small.append((p, w, h))

    for digest, group in hashes.items():
        if len(group) > 1:
            dup_groups[digest] = group

    sized = [(r["w"], r["h"]) for r in rows if r["w"]]
    if sized:
        shorts = sorted(min(w, h) for w, h in sized)
        longs = sorted(max(w, h) for w, h in sized)
        print("尺寸分布")
        print(f"  短边  min {shorts[0]} / 中位 {int(statistics.median(shorts))} / max {shorts[-1]}")
        print(f"  长边  min {longs[0]} / 中位 {int(statistics.median(longs))} / max {longs[-1]}")
        from collections import Counter
        common = Counter(sized).most_common(6)
        print("  常见尺寸  " + ", ".join(f"{fmt_size(w, h)}×{n}" for (w, h), n in common))
        if no_pil:
            print(color("  [WARN] 有图片读不出尺寸（损坏或 Pillow 缺失）", C_WARN))
    else:
        print(color("  [WARN] 无法读取任何图片尺寸 —— 可能没装 Pillow", C_WARN))

    print()
    if small:
        print(color(f"短边 < {args.min_side} 的 {len(small)} 张（SDXL 基座会糊，建议换素材）", C_WARN))
        for p, w, h in small[:10]:
            print(f"  - {p.name}  {fmt_size(w, h)}")
        if len(small) > 10:
            print(f"  ... 还有 {len(small) - 10} 张")
    else:
        print(color(f"尺寸检查通过：全部短边 >= {args.min_side}", C_OK))

    if dup_groups:
        total_dup = sum(len(g) - 1 for g in dup_groups.values())
        print(color(f"\n完全重复 {total_dup} 张（{len(dup_groups)} 组，md5 相同）", C_WARN))
        for i, (_d, g) in enumerate(list(dup_groups.items())[:5]):
            print(f"  组{i + 1}: " + ", ".join(x.name for x in g))
    else:
        print(color("\n无完全重复", C_OK))

    missing = [r for r in rows if r["caption"] is None]
    print(f"\ncaption：已有 {len(rows) - len(missing)} / 缺 {len(missing)}")
    if missing:
        for r in missing[:8]:
            print(f"  - 缺: {r['path'].name}")
        if len(missing) > 8:
            print(f"  ... 还有 {len(missing) - 8} 张")

    steps = len(rows) * args.repeat * args.epochs
    print(f"\n步数估算：{len(rows)} 张 × repeat {args.repeat} × epoch {args.epochs} = {steps} 步")
    if steps < 800:
        print(color("  偏少：二次元 LoRA 常见 1500~2500 步，考虑提高 repeat 或 epoch", C_WARN))
    elif steps > 3500:
        print(color("  偏多：过拟合风险，先降 epoch", C_WARN))

    # 素材里是否真的带目标内容（破甲提醒）
    caps = [r["caption"] for r in rows if r["caption"]]
    if caps:
        import re
        nsfw_hits = 0
        for c in caps[:200]:
            try:
                text = c.read_text(encoding="utf-8", errors="ignore").lower()
            except Exception:
                continue
            if re.search(r"\b(nude|nsfw|nipples?|topless|sex|explicit)\b", text):
                nsfw_hits += 1
        if nsfw_hits == 0:
            print(color("\n[提示] 现有 caption 里没有任何 NSFW tag。若目标是「破甲」效果，"
                        "素材本身必须含该内容，模型不会凭空长出来。", C_WARN))

    report = {
        "src": str(src), "dst": str(dst), "name": args.name, "trigger": trigger,
        "repeat": args.repeat, "epochs": args.epochs, "steps": steps,
        "count": len(rows),
        "images": [{"file": str(r["path"]), "w": r["w"], "h": r["h"], "md5": r["md5"],
                    "caption": str(r["caption"]) if r["caption"] else None} for r in rows],
        "duplicates": {d: [str(x) for x in g] for d, g in dup_groups.items()},
        "small": [{"file": str(p), "w": w, "h": h} for p, w, h in small],
        "missing_caption": [str(r["path"]) for r in missing],
    }
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n体检结果已写入 {args.json}")

    # ---------------- 整理 ----------------
    if not do_fix:
        print(f"\n{C_DIM}这是体检模式，没有改动任何文件。确认无误后加 --fix 执行整理：{C_END}")
        print(f"  python 10_dataset.py --src {args.src} --dst {args.dst} --name {args.name} "
              f"--repeat {args.repeat} --trigger {trigger} --fix")
        return 0

    out_dir = dst / f"{args.repeat:02d}_{args.name}"
    if out_dir.exists() and any(out_dir.iterdir()):
        if not args.force:
            print(color(f"\n[FAIL] {out_dir} 非空。加 --force 清空重建，或换 --name。", C_ERR))
            return 3
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 重复图只保留第一张
    seen, keep = set(), []
    for r in rows:
        if r["md5"] in seen:
            continue
        seen.add(r["md5"])
        keep.append(r)

    manifest = {"name": args.name, "trigger": trigger, "repeat": args.repeat,
                "out_dir": str(out_dir), "items": []}
    for idx, r in enumerate(keep, start=1):
        stem = f"img_{idx:03d}"
        target = out_dir / (stem + r["path"].suffix.lower())
        if args.mode == "move":
            shutil.move(str(r["path"]), target)
        elif args.mode == "symlink":
            os.symlink(r["path"], target)
        else:
            shutil.copy2(r["path"], target)

        cap_path = out_dir / (stem + args.caption_ext)
        if r["caption"]:
            shutil.copy2(r["caption"], cap_path)
            source_caption = "copied"
        else:
            text = args.template.format(trigger=trigger, name=args.name)
            cap_path.write_text(text.rstrip() + "\n", encoding="utf-8")
            source_caption = "template"
        manifest["items"].append({
            "index": idx, "src": str(r["path"]), "file": target.name,
            "caption": cap_path.name, "caption_from": source_caption,
            "w": r["w"], "h": r["h"],
        })

    (out_dir / "_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(color(f"\n已写入 {len(keep)} 张 -> {out_dir}", C_OK))
    tmpl = sum(1 for i in manifest["items"] if i["caption_from"] == "template")
    if tmpl:
        print(color(f"  其中 {tmpl} 个 caption 是模板占位，必须人工补 danbooru tag", C_WARN))
    print("  映射表：_manifest.json")
    print("\n下一步：")
    print(f"  1) 打标（手写或 tagger），确认每行第一个 tag 是 {trigger}")
    print(f"  2) bash 20_train_lora.sh noob {args.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
