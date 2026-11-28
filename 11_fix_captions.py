#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
11_fix_captions.py —— 检查并规范化 caption txt（把你桌面上那些 txt 变成能用的）

  # 1) 只检查，不改文件
  python 11_fix_captions.py --src ./raw --trigger mystyle

  # 2) 确认后写回
  python 11_fix_captions.py --src ./raw --trigger mystyle --apply

它会做这些规范化（都是 danbooru / NoobAI 的规矩）：

  - 全角逗号「，」、顿号「、」→ 半角逗号
  - 换行 → 空格（caption 必须一行）
  - 下划线 blue_hair → blue hair
  - 多个空格 → 一个
  - 重复 tag 去重（保留首次出现顺序）
  - 括号转义 (xxx) → \\(xxx\\)，已经有反斜杠的不重复加
  - 触发词必须在第一个，缺了就补，位置不对就挪到最前

报告会指出：
  - 哪些图片缺 txt
  - 哪些 txt 里有中文（NoobAI 不认）
  - 哪些是整句自然语言（能用但效果差）
  - 每个文件的 tag 数
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
C_OK, C_WARN, C_ERR, C_DIM, C_END = "\033[32m", "\033[33m", "\033[31m", "\033[2m", "\033[0m"

CJK = re.compile(r"[\u4e00-\u9fff]")
SENTENCE = re.compile(r"\b(is|are|was|were|with|the|and|of|in|on)\b", re.I)


def color(s: str, c: str) -> str:
    return f"{c}{s}{C_END}"


def read_text(path: Path) -> tuple[str, str]:
    """按 utf-8 → gbk → latin-1 顺序试，返回 (内容, 实际编码)。"""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", "ignore"), "latin-1"


def normalize(text: str, trigger: str, underscore: bool = True) -> str:
    s = text.strip()
    # 换行 / 制表 → 空格
    s = re.sub(r"[\r\n\t]+", " ", s)
    # 全角标点 → 半角
    s = s.replace("，", ",").replace("、", ",").replace("；", ",").replace(";", ",")
    s = s.replace("（", "(").replace("）", ")")
    # 下划线 → 空格
    if underscore:
        s = s.replace("_", " ")
    # 括号转义：没被反斜杠转义的 ( ) 加反斜杠
    s = re.sub(r"(?<!\\)\((?!\\)", r"\\(", s)
    s = re.sub(r"(?<!\\)\)", r"\\)", s)
    # 切 tag
    parts = [p.strip() for p in s.split(",")]
    parts = [p for p in parts if p]
    # 去重（保序）
    seen, uniq = set(), []
    for p in parts:
        key = p.lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(p)
    # 触发词放最前
    trig_low = trigger.lower()
    uniq = [p for p in uniq if p.lower() != trig_low]
    return ", ".join([trigger] + uniq)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="检查并规范化 caption")
    ap.add_argument("--src", default="./raw")
    ap.add_argument("--trigger", required=True)
    ap.add_argument("--apply", action="store_true", help="写回文件（默认只报告）")
    ap.add_argument("--no-underscore", action="store_true", help="不把下划线换成空格")
    ap.add_argument("--caption-ext", default=".txt")
    args = ap.parse_args(argv)

    src = Path(args.src).expanduser().resolve()
    if not src.is_dir():
        print(color(f"[FAIL] 目录不存在：{src}", C_ERR))
        return 2

    imgs = sorted(p for p in src.iterdir()
                  if p.is_file() and p.suffix.lower() in IMG_EXT)
    if not imgs:
        print(color(f"[FAIL] {src} 下没有图片", C_ERR))
        return 2

    has, missing = [], []
    for img in imgs:
        cap = img.with_suffix(args.caption_ext)
        if not cap.exists():
            cap = img.with_suffix(".caption")
        (has if cap.exists() else missing).append((img, cap if cap.exists() else None))

    print(f"\n扫描 {src}")
    print(f"  图片 {len(imgs)} 张，有 caption {len(has)}，缺 {len(missing)}\n")

    if missing:
        print(color(f"缺 caption 的 {len(missing)} 张（训练时会被跳过或写模板）", C_WARN))
        for img, _ in missing[:10]:
            print(f"  - {img.name}")
        if len(missing) > 10:
            print(f"  ... 还有 {len(missing) - 10} 张")
        print()

    changed, problems = 0, []
    for img, cap in has:
        text, enc = read_text(cap)
        fixed = normalize(text, args.trigger, underscore=not args.no_underscore)

        notes = []
        if enc not in ("utf-8", "utf-8-sig"):
            notes.append(f"编码 {enc}")
        if CJK.search(text):
            notes.append("含中文（NoobAI 不认）")
        tags = [t for t in fixed.split(",") if t.strip()]
        if len(tags) <= 2:
            notes.append("tag 太少")
        if SENTENCE.search(text) and text.count(",") <= 1:
            notes.append("像整句自然语言（效果差）")
        if "_" in text:
            notes.append("含下划线")
        if text.strip() != fixed.strip():
            notes.append("需规范化")

        if notes:
            problems.append((cap.name, notes, text, fixed))
        if text.strip() != fixed.strip():
            changed += 1
            if args.apply:
                cap.write_text(fixed + "\n", encoding="utf-8")

    if problems:
        print(color(f"需要注意的 {len(problems)} 个文件", C_WARN))
        for name, notes, before, after in problems[:12]:
            print(f"  {name}")
            print(f"    问题：{', '.join(notes)}")
            print(f"    原：{C_DIM}{before[:100]}{C_END}")
            print(f"    改：{after[:100]}")
        if len(problems) > 12:
            print(f"  ... 还有 {len(problems) - 12} 个")
        print()

    if args.apply:
        print(color(f"已写回 {changed} 个文件（统一 UTF-8 + 规范化）", C_OK))
    else:
        print(color(f"{changed} 个文件需要规范化。确认后加 --apply 写回", C_DIM))

    print("\n下一步：")
    print(f"  python 10_dataset.py --src {args.src} --dst ./dataset --name <你的名字> \\")
    print(f"      --repeat 10 --trigger {args.trigger} --fix --force")
    print(color("  （--force 会清空 dataset/ 重建，把新 caption 一起带过去）", C_DIM))
    return 0


if __name__ == "__main__":
    sys.exit(main())
