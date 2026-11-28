#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成「零基础一键.ipynb」——零基础用户双击打开、从上往下按 Shift+Enter 即可。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent.parent
OUT = HERE / "零基础一键.ipynb"
REPO = "https://github.com/shenqidehu/noobai-lora-kit.git"
MIRROR = "https://ghfast.top/" + REPO


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(True)}


def code(text: str) -> dict:
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": text.strip("\n").splitlines(True),
    }


CELLS = [
    md("""
# 🎨 零基础版：训一个自己的画风 LoRA

你只需要做三件事：

1. **右上角点「启动环境」**，选 **V100 16G**（没有 V100 就选任意带 GPU 的）
2. **从上往下，每一格按 `Shift + Enter`**（或者菜单「运行全部」）
3. 中间有一格要你**把图片拖进左边 `sd/raw` 文件夹**，照做就行

全程 1~2 小时，烧 1 个算力点左右。挂着去干别的，回来看结果。

> 每一步都写了「要等多久」和「看到什么算成功」。看到 ❌ 就照后面的提示做。
"""),

    md("""
## 第 1 步 · 看看有没有 GPU（10 秒）

成功的样子：打印出一行带 `V100` 或 `A100` 和显存的文字。

失败的样子：`❌ 没有 GPU` —— 回项目页点「启动环境」，选 GPU，再回来重跑这一格。
"""),
    code("""
# 第 1 步：检查 GPU
!nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || echo "❌ 没有 GPU：请点右上角「启动环境」，选 V100 16G，再重跑这一格"
"""),

    md("""
## 第 2 步 · 装环境（15~40 分钟，去泡杯茶）

这一格会自动做四件事：

1. 从 GitHub 下载脚本（慢的话自动换镜像）
2. 把 Python 依赖装到持久化目录（重启不会丢）
3. 下载 NoobAI-XL 底模（6.5 GB）
4. 自检并生成两个入口文件

**成功的样子**：最后打印一堆 `ok`，并且出现 `安装完成`。

**中途断网**：再跑一次这一格，会断点续传，不会从头再来。

> **如果看到 `Cannot run import torch ... PaddlePaddle`**：
> 那是 AI Studio 的 Paddle 镜像在拦 torch，不是显卡问题。
> 这一格会自动检测到并改用 venv 方案（`91_venv_escape.sh`），你不用管，让它跑完就行。
"""),
    code(f"""
%%bash
cd /home/aistudio || exit 1

# 已经下过就不重复下
if [ -f /home/aistudio/sd/01_oneclick.sh ]; then
  echo "✅ 脚本已存在，跳过下载"
else
  rm -rf sd
  echo "正在下载脚本..."
  git clone --depth 1 {REPO} sd || {{
    echo "GitHub 有点慢，换镜像重试..."
    git clone --depth 1 {MIRROR} sd
  }}
fi

cd /home/aistudio/sd || exit 1
sed -i 's/\\r$//' *.sh *.py 2>/dev/null
echo ""
echo "开始装环境（这一步最久，别关页面）..."
bash 01_oneclick.sh
"""),

    md("""
## 第 3 步 · 放图片（唯一需要你动手的地方）

**左边文件树** → 双击 `sd` → 双击 `raw` → 把图片拖进去。

放多少张：**20~40 张**，同一个画风（或同一个角色）。

要求（很重要，决定了效果）：

| 要求 | 为什么 |
|---|---|
| 每张短边 ≥ 1024 | 低于 768 会糊成一团 |
| 无水印、无文字、无截图 | 模型会把这些一起学进去 |
| 风格统一 / 同一个角色 | 不统一就学不出一个「风格」 |

**没有图片？** 跳过这一格也能跑完流程，只是训练出来的东西没意义。
想看完整效果，先去找 20 张同画风的图。

放好之后，跑下一格。
"""),

    md("""
## 第 4 步 · 检查并整理图片（1 分钟）

它会告诉你：有几张、尺寸够不够、有没有重复、缺不缺描述文件。

**成功的样子**：`尺寸检查通过` + `已写入 N 张`。

**看到 `短边 < 768`**：那几张最好换掉，或者接受画质损失。

**看到 `[FAIL] 源目录不存在`**：图片没放进 `sd/raw`，回第 3 步。
"""),
    code("""
%%bash
cd /home/aistudio/sd || exit 1

if [ -z "$(ls -A raw 2>/dev/null)" ]; then
  echo "❌ sd/raw 是空的 —— 回第 3 步把图片拖进去"
  echo "   （如果你想先看流程，可以继续跑下一格，但训练出来没意义）"
  exit 0
fi

python 10_dataset.py --src ./raw --dst ./dataset --name mystyle --repeat 10 --trigger mystyle --fix
"""),

    md("""
## 第 5 步 · 开始训练（40~70 分钟）

默认参数已经调好了，不用改。想改名字就改下面 `mystyle` 这个词（三处一起改）。

**成功的样子**：刷出一堆 `steps: ... loss: ...`，最后 `训练完成`。

**关掉浏览器会怎样**：容器只续 10 分钟，训练会被掐断。
脚本每 2 轮存一次进度，断了再跑这一格会自动接着训。

**中途想看进度**：往下滚，`loss` 在慢慢降就正常。`loss` 一直是 0 或者 nan 才要担心。
"""),
    code("""
%%bash
cd /home/aistudio/sd || exit 1

if [ ! -d dataset/10_mystyle ]; then
  echo "❌ 还没有整理好的数据 —— 先跑第 4 步"
  exit 1
fi

N=$(find dataset/10_mystyle -maxdepth 1 -type f \\( -name '*.png' -o -name '*.jpg' \\) | wc -l)
echo "素材 $N 张，预计 $((N * 10 * 6)) 步"
echo ""

bash 20_train_lora.sh noob mystyle 2>&1 | tee logs/train.log
"""),

    md("""
## 第 6 步 · 出图（5~10 分钟）

下面这句里的文字就是你要画的内容。`mystyle` 是触发词，必须放最前面。

想改画面就改引号里的字，比如：

- `mystyle, 1girl, solo, cherry blossoms, outdoors`
- `mystyle, 1boy, upper body, classroom, rain`
- `mystyle, 1girl, solo, night city, neon, cinematic lighting`

**成功的样子**：刷出 `[1/4] ... [4/4]`，最后 `完成 4 张`。
"""),
    code("""
%%bash
cd /home/aistudio/sd || exit 1

if [ ! -f output/mystyle.safetensors ]; then
  echo "❌ 还没训练出 LoRA —— 先跑第 5 步"
  exit 1
fi

python 40_generate.py \\
  --prompt "mystyle, 1girl, solo, cherry blossoms, very awa, masterpiece" \\
  --size 832x1216 --steps 28 --cfg 5.0 --seeds 1-4 --lora-scale 0.8 \\
  --hires 1.5 --hires-denoise 0.45 \\
  --unlock --rating explicit --grid --outdir out
"""),

    md("""
## 第 7 步 · 看图（马上）

出图结果直接显示在下面。往下滚就能看到。
"""),
    code("""
import glob
from IPython.display import Image, display

files = sorted(glob.glob('/home/aistudio/sd/out/*.png'))
if not files:
    print('❌ 还没有图 —— 先跑第 6 步')
else:
    print(f'共 {len(files)} 张，下面显示前 8 张')
    for f in files[:8]:
        display(Image(filename=f, width=360))
"""),

    md("""
## 第 8 步 · 打包下载（1 分钟）

把所有成品图和 LoRA 权重打成一个 zip，放项目根目录，从左边文件树右键下载。
"""),
    code("""
%%bash
cd /home/aistudio/sd || exit 1
rm -f /home/aistudio/成果.zip
zip -r -q /home/aistudio/成果.zip out output 2>/dev/null
ls -lh /home/aistudio/成果.zip && echo "" && echo "👉 左边文件树 → 双击 成果.zip 下载"
"""),

    md("""
---

## 出问题了看这里

| 你看到的 | 怎么办 |
|---|---|
| `❌ 没有 GPU` | 项目页点「启动环境」→ 选 V100 16G |
| `git clone` 一直转 | 再跑一次第 2 格，会自动换镜像 |
| 装环境时红字一片 | 再跑一次第 2 格，断点续传 |
| `sd/raw 是空的` | 图片没拖进去，回第 3 步 |
| 训练 `loss` 是 nan | 素材太少或坏了，换素材重来 |
| 出图全黑 / 全噪点 | 底模下坏了，删掉 `models/noob` 重跑第 2 格 |
| 出的图全是衣服、没有想要的效果 | 见下面的「破甲」说明 |
| 重启环境后 `import torch` 失败 | 跑第 2 格最后一行的 `source /home/aistudio/env.sh` |

## 关于「破甲」（出无遮挡图）

第 6 格里已经默认打开了三个开关：

- `--unlock` —— 负向压掉马赛克/审查痕迹
- `--rating explicit` —— 提高露骨构图概率
- 不加载 SDXL 隐形水印

想去掉就把这两个参数删掉。想更强，把 `--lora-scale 0.8` 提到 `0.9`（再高衣服会回弹）。

**训练侧的铁律**：素材里角色穿的每件衣服都要能被描述出来，否则模型会把「衣服」当成风格的一部分，之后压不掉。
`20_train_lora.sh` 已经默认 `FLIP=0`（不左右翻转），这一项开着会让手和身体左右错位。

## 每次重启环境（第二天回来）

只需要跑这一格，然后就能直接跳到第 5 / 6 步：
"""),
    code("""
%%bash
source /home/aistudio/env.sh 2>/dev/null && echo "✅ 环境已恢复" || echo "❌ 环境没装好，回去跑第 2 格"
cd /home/aistudio/sd && python -c "import torch, diffusers; print('torch', torch.__version__, '| cuda', torch.cuda.is_available())"
"""),

    md("""
## 进阶（会了上面再来看）

- **给 DSH 插件用**：跑 `python 50_server.py --lora-dir output --port 7860 --token TOKEN`，
  再用 `cloudflared tunnel --url http://127.0.0.1:7860` 拿到公网地址，填进插件「云端」页签。
- **换底模**：`MODEL=noobv bash 01_oneclick.sh`（v-pred 版，出图更好但更挑参数）
- **换参数**：`EPOCHS=8 bash 20_train_lora.sh noob mystyle`、`DIM=16`（省显存）、`BATCH=1`
- **完整文档**：项目里的 `README.md`（全流程）、`UPLOAD.md`（传文件）、`notebook_cells.md`（逐格说明）
"""),
]


def main() -> int:
    nb = {
        "cells": CELLS,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.10"},
            "dsh": {"generated_by": "tools/make_notebook.py", "kit": "noobai-lora-kit"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    OUT.write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已生成 {OUT}  ({OUT.stat().st_size} 字节, {len(CELLS)} 个单元格)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
