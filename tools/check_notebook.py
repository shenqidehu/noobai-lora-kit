#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查「零基础一键.ipynb」里每个代码单元格的语法（bash -n / ast.parse）。"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent.parent
NB = HERE / "零基础一键.ipynb"
BASH_CANDIDATES = [
    r"C:\Program Files\Git\bin\bash.exe",
    "/bin/bash",
    "/usr/bin/bash",
]


def find_bash():
    for p in BASH_CANDIDATES:
        if Path(p).exists():
            return p
    return None


def main() -> int:
    nb = json.loads(NB.read_text(encoding="utf-8"))
    bash = find_bash()
    bad = 0

    for i, cell in enumerate(c for c in nb["cells"] if c["cell_type"] == "code"):
        src = "".join(cell["source"])
        # 跳过注释行后再判断，否则「# 说明 + !命令」会被误当成纯 Python
        lines = [ln for ln in src.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        first = lines[0].strip() if lines else ""

        if first.startswith("%%bash"):
            body = "\n".join(src.splitlines()[1:])
            if bash is None:
                print(f"  cell {i}: 跳过（找不到 bash）")
                continue
            with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False,
                                             encoding="utf-8", newline="\n") as f:
                f.write(body)
                tmp = f.name
            try:
                r = subprocess.run([bash, "-n", tmp], capture_output=True, text=True)
                if r.returncode == 0:
                    print(f"  cell {i}: bash 语法 OK（{len(body)} 字符）")
                else:
                    bad += 1
                    print(f"  cell {i}: bash 语法错误\n{r.stderr}")
            finally:
                os.unlink(tmp)
        elif first.startswith("%") or first.startswith("!"):
            print(f"  cell {i}: 魔法命令，跳过语法检查（{first[:40]}）")
        else:
            try:
                ast.parse(src)
                print(f"  cell {i}: python 语法 OK（{len(src)} 字符）")
            except SyntaxError as e:
                bad += 1
                print(f"  cell {i}: python 语法错误 {e}")

    # 结构检查
    print()
    codes = [c for c in nb["cells"] if c["cell_type"] == "code"]
    print(f"单元格总数 {len(nb['cells'])}，代码格 {len(codes)}")
    joined = "\n".join("".join(c["source"]) for c in nb["cells"])
    for needle, label in [
        ("nvidia-smi", "GPU 检查"),
        ("01_oneclick.sh", "一键装环境"),
        ("10_dataset.py", "素材整理"),
        ("20_train_lora.sh", "训练"),
        ("40_generate.py", "出图"),
        ("--unlock", "破甲开关"),
        ("--rating explicit", "rating tag"),
        ("成果.zip", "打包下载"),
        ("env.sh", "重启恢复"),
    ]:
        print(f"  {'ok  ' if needle in joined else 'MISS'} {label}（{needle}）")
        if needle not in joined:
            bad += 1

    print()
    print("全部通过" if bad == 0 else f"{bad} 项问题")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
