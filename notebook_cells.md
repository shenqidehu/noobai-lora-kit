# AI Studio Notebook 单元格版

项目 A1（10933547）现在是「未运行 / 已停止」——先点右上角「启动环境」选 GPU（V100 16G 起步），
再从上往下粘单元格。

---

## Cell 1 · 环境体检

````python
!nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
!python -V
!df -h /home/aistudio | tail -1
!ls /home/aistudio
````

看到 GPU 名字和显存才算环境起来了。`torch.cuda.is_available()` 在没启动 GPU 时一定是 False。

---

## Cell 2 · 一键安装（持久化到 external-libraries）

````python
# 已把 01_oneclick.sh 放到 /home/aistudio/sd/ 的话，直接跑它
!bash /home/aistudio/sd/01_oneclick.sh
````

没上传脚本时，用这段等价的最小版（只装 Python 依赖）：

````python
!mkdir -p /home/aistudio/external-libraries
!pip install --target=/home/aistudio/external-libraries -U \
    diffusers transformers accelerate safetensors omegaconf einops \
    opencv-python-headless "numpy<2" bitsandbytes huggingface_hub \
    -i https://pypi.tuna.tsinghua.edu.cn/simple
````

**关键**：`--target=/home/aistudio/external-libraries` 不能省。
截图里那句 `!pip install beautifulsoup4` 没有 `-t`，装进系统 site-packages，重启环境就没了。
平台示例把「建持久化目录」和「pip install」分成两个独立动作演示，放在一个单元格里很容易被读成配套。

---

## Cell 2.5 · 立刻验证持久化（强烈建议）

````python
# 第一次：打基线
!bash /home/aistudio/sd/02_check_persist.sh
````

然后**重启 kernel**（菜单 Kernel → Restart），再跑一次：

````python
!bash /home/aistudio/sd/02_check_persist.sh
````

第二次看到「探测文件还在 → 持久化生效」才算装对了。如果第二次说「已打基线」，说明目录被还原了 ——
那就是 `-t` 漏写，包装到了系统 site-packages。

脚本还检查：目录是否在 `/home/aistudio` 下且不在 `/data`、系统路径能不能 import 到 diffusers
（能 = 装错地方）、`$LIBS` 里 7 个关键包是否齐全。

---

## Cell 3 · 挂 sys.path（每次 kernel 启动跑一次）

````python
import sys, os

LIBS = '/home/aistudio/external-libraries'
if LIBS not in sys.path:
    sys.path.append(LIBS)          # 平台官方写法；带判断，重复跑不会重复加

os.environ['PYTHONPATH'] = LIBS + ':' + os.environ.get('PYTHONPATH', '')
os.environ.setdefault('HF_ENDPOINT', 'https://hf-mirror.com')
os.environ.setdefault('PYTORCH_CUDA_ALLOC_CONF', 'expandable_segments:True')
os.environ.setdefault('TOKENIZERS_PARALLELISM', 'false')
print('sys.path ok ->', LIBS)
````

---

## Cell 4 · 自检

````python
import torch, diffusers, transformers, safetensors
print('torch      ', torch.__version__, 'cuda', torch.version.cuda)
print('cuda avail ', torch.cuda.is_available(),
      torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')
print('diffusers  ', diffusers.__version__)
print('transformers', transformers.__version__)
````

任何一行报 `ModuleNotFoundError`，回到 Cell 2 补装那个包（记得带 `--target`）。

---

## Cell 5 · 下底模（约 6.5GB，下过就跳过）

````python
import os
os.environ['HF_ENDPOINT'] = 'https://hf-mirror.com'
!huggingface-cli download Laxhar/noobai-XL-1.1 \
    --local-dir /home/aistudio/models/noob --include "*.safetensors"
!ls -lh /home/aistudio/models/noob
````

v-pred 版换成 `Laxhar/noobai-XL-Vpred-1.0`、目录 `models/noobv`。
下完确认目录里**只有一个** `.safetensors`。

---

## Cell 6 · 数据 / 训练 / 出图 / 起 API

````python
%cd /home/aistudio/sd
!sed -i 's/\r$//' *.sh *.py
!python 10_dataset.py --src ./raw --dst ./dataset --name mystyle --trigger mystyle --dry-run
````

````python
%cd /home/aistudio/sd
!EPOCHS=6 bash 20_train_lora.sh noob mystyle 2>&1 | tee logs/mystyle.log
````

````python
%cd /home/aistudio/sd
!python 40_generate.py --base /home/aistudio/models/noob --lora output \
    --weight mystyle.safetensors --prompts prompts.txt \
    --size 832x1216 --steps 32 --cfg 5.0 --seeds 1-4 --lora-scale 0.8 \
    --hires 1.5 --hires-denoise 0.45 --unlock --rating explicit --grid --outdir out
````

````python
# 常驻 API（给 DSH 插件「云端」页签调用；端口不出网，另开终端打隧道）
%cd /home/aistudio/sd
!python 50_server.py --base /home/aistudio/models/noob --lora-dir output \
    --weight mystyle.safetensors --port 7860 --token mytoken
````

````python
# 隧道（终端里跑，不是在单元格里）
# cloudflared tunnel --url http://127.0.0.1:7860
````

---

## 六个坑（都来自截图那几段官方示例）

| # | 坑 | 正确做法 |
|---|---|---|
| 1 | `!pip install xxx` 没带 `-t` | `--target=/home/aistudio/external-libraries`，否则重启即丢 |
| 2 | `sys.path.append` 只跑一次 | 每次 kernel 启动都要跑；用 Cell 3 的带判断写法 |
| 3 | 把数据放 `/home/aistudio/data` | 该目录重启还原，只放临时数据集；模型/输出放 `/home/aistudio` 其它目录 |
| 4 | `!export EPOCHS=6` 想跨单元格生效 | `!` 每条是独立 shell，用 `%env EPOCHS=6` 或写 `os.environ` |
| 5 | 项目「未运行」就跑训练 | 先「启动环境」选 GPU，再验 `torch.cuda.is_available()` |
| 6 | 关浏览器后任务消失 | 容器只续 10 分钟；训练每 2 epoch 存 state，断了 `--resume` |

---

## 每次重启环境的最小恢复动作

终端版：

````bash
source /home/aistudio/env.sh      # 由 01_oneclick.sh 生成
````

Notebook 版（两个单元格，或合并成一个）：

````python
import sys; sys.path.append('/home/aistudio/external-libraries')
%cd /home/aistudio/sd
````
