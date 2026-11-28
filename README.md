# NoobAI-XL / SDXL LoRA 全流程套件（含破甲设置）

百度 AI Studio 算力卡上，从「有算力卡」到「用自己训的 LoRA 出成品图」的完整程序，
外加一个 DSH 插件面板负责参数与命令生成。

```
零基础一键.ipynb  零基础版：一个 Notebook，一路 Shift+Enter 就能跑完
零基础指南.md     零基础版配套说明：每步要等多久、看到什么算成功、名词解释
00_setup.sh      一次性环境（venv 方案）：venv + torch + sd-scripts + diffusers + 底模
01_oneclick.sh   一次性环境（平台官方 external-libraries 方案，推荐）
02_check_persist.sh 验证 external-libraries 是否真的持久化（重启前后各跑一次）
03_pack.ps1      本地打包成 zip（带 SHA256 校验，Windows）
10_dataset.py    数据体检 / 重命名 / 建 sd-scripts 目录 / 补 caption
11_fix_captions.py 检查并规范化 caption（编码、下划线、全角标点、触发词位置）
20_train_lora.sh 训练入口：sd15 | sdxl | noob | noobv（含破甲相关默认值）
30_infer.py      单张验证：单文件 ckpt / v-pred / LoRA / 破甲负向
40_generate.py   批量出图：seed 网格 + hires fix + Lanczos + PNG 元数据
50_server.py     AI Studio 端常驻 HTTP API（pipeline 常驻显存，出图不再重载 6.5GB）
60_baidu_api.py  百度云文生图客户端：千帆 v2 / 文心一格 v1 / 任意自定义 HTTP
90_doctor.py     环境体检：kernel / GPU 设备 / nvidia-smi / torch / 显存 五层逐级判断
91_venv_escape.sh 绕开 Paddle 镜像对 import torch 的拦截（建干净 venv）
93_parallel_download.py 多线程分段下载（16 线程 + 断点续传，专治 6.5GB 底模下不动）
94_mount_model.sh 把上传/挂载进来的底模落位到 models/ 并校验 safetensors 头
95_comfyui_adapter.sh 在别人的 ComfyUI 项目里训 LoRA：探测环境、装 sd-scripts、软链共用底模与权重
notebook_cells.md Notebook 单元格版（照着粘，含六个平台坑）
UPLOAD.md        五种上传方式详解：分流表、命令、坑表
dsh-sdxl-kit/    DSH 插件：参数台 + 命令生成 + 云端直连 + 主机探测
```

## 0. 一句话原则

**钱不是花在训练上，是花在「重复搭环境」和「重复下模型」上。**
持久化做对，一次完整二次元 LoRA 只烧 1 点出头；做错，每天 8 点也不够。

平台规则（[AI Studio 算力卡文档](https://ai.baidu.com/ai-doc/AISTUDIO/nk39v9kec)、[常见问题](https://ai.baidu.com/ai-doc/AISTUDIO/5k39vd65f)）：

| 路径 | 持久化 | 说明 |
|---|---|---|
| `/home/aistudio/work` | ✅ | 100GB，实时落盘，**只认这里** |
| `/home/aistudio/data` | ❌ | 重启恢复原状 |
| 系统 site-packages | ❌ | `pip install` 装这里，重启即丢 |
| `apt-get` | ❌ | 禁用，缺系统库换纯 Python 方案 |

1 点 = V100 16G 跑 2 小时 = V100 32G 跑 1 小时；每天送 8 点；关浏览器后容器续 10 分钟。

---

## 1. 训练全过程（六步）

### ① 建项目（~5 分钟）

1. AI Studio → 项目 → 新建 Notebook 项目，**设为私有**
2. 启动环境 → 选 GPU（V100 16G 起步）→ 开始计费
3. 第一件事 `nvidia-smi`，记显存和驱动

### ② 一次性环境（15~45 分钟，只有这一次）

平台欢迎页给出的持久化方案是 `/home/aistudio/external-libraries` + `sys.path.append`。
**注意截图里那句 `!pip install beautifulsoup4` 少了 `-t`** —— 不带 `--target` 就装进系统
site-packages，重启即丢，这是最常见的「装了又没了」原因。

**方案 A（推荐，跟着平台说明走）：**

```bash
# 脚本放到 /home/aistudio/sd/
cd /home/aistudio/sd
sed -i 's/\r$//' *.sh *.py
bash 01_oneclick.sh                 # 只装缺的包，全部 --target 到 external-libraries
```

它做：建目录 → 检测系统 torch（有就不重复下 2GB）→ 缺的包 `--target` 装 →
clone sd-scripts → 装 requirements → 下底模 → 生成 `env.sh` / `env.py` → 自检。

之后每次重启环境：

```bash
source /home/aistudio/env.sh
# Notebook 里则是：import sys; sys.path.append('/home/aistudio/external-libraries')
```

**方案 B（venv 隔离，想彻底干净时用）：**

```bash
cd /home/aistudio/work/sd
ANIME=1 VPRED=1 bash 00_setup.sh    # venv 建在 /home/aistudio/work/venv
cd /home/aistudio/work/sd && source ./env.sh
```

两种方案二选一，别混用（混用会出现「import 到的不是你以为的那个包」）。

Notebook 里逐格粘贴的版本见 [notebook_cells.md](C:\DSHA1\noobai-lora-kit\notebook_cells.md)，
里面还列了六个平台坑（`-t` 漏写、`!export` 不跨单元格、`/data` 不持久等）。

> 方案 A 的 `env.sh` 会 `cd /home/aistudio/sd` 并导出 `MODEL_ROOT` / `SDXL_BASE`；
> 方案 B 的 `env.sh` 只激活 venv、**不切目录**。两者后续命令都在 `sd/` 下跑，
> 相对路径（`./raw`、`output`）才成立。

### ③ 底模（5~20 分钟）

两个安装脚本都会下；手动补下时注意目录：

```bash
export HF_ENDPOINT=https://hf-mirror.com

# 方案 A（01_oneclick.sh）：模型在 /home/aistudio/models
huggingface-cli download Laxhar/noobai-XL-1.1 \
  --local-dir /home/aistudio/models/noob --include "*.safetensors"
huggingface-cli download Laxhar/noobai-XL-Vpred-1.0 \
  --local-dir /home/aistudio/models/noobv --include "*.safetensors"

# 方案 B（00_setup.sh）：模型在 work/sd/models
huggingface-cli download Laxhar/noobai-XL-1.1 \
  --local-dir /home/aistudio/work/sd/models/noob --include "*.safetensors"
```

都是**单文件 checkpoint**（约 6.5GB），不是 diffusers 目录。下完 `ls models/noob` 确认只有一个 `.safetensors`。

### ④ 数据（20~40 分钟，成败的 80%）

硬指标：数量 20~40（角色 15~30）、短边 **≥1024**、无水印无文字、风格/角色一致。

```bash
# 原图放 ./raw（zip 上传后解压；>150MB 用平台「数据集」挂载）

# 先体检，不改文件
python 10_dataset.py --src ./raw --dst ./dataset --name mystyle --trigger mystyle --dry-run

# 确认后执行
python 10_dataset.py --src ./raw --dst ./dataset --name mystyle \
    --repeat 10 --trigger mystyle --fix
```

产出：

```
dataset/
  10_mystyle/          # 10 = repeat
    img_001.png
    img_001.txt
    _manifest.json     # 原文件 → 新文件映射，方便回查
```

体检会报：尺寸分布、短边不足清单、md5 完全重复、缺 caption 数、步数估算。

**打标**（二次元吃 danbooru tag，不吃自然语言）：逗号分隔、全小写、不要下划线、
括号转义 `ganyu \(genshin impact\)`、触发词第一个。

```bash
# 自动（然后人工删主体 tag、补触发词）
python sd-scripts/finetune/tag_images_by_wd14_tagger.py \
  --repo_id=SmilingWolf/wd-v1-4-swinv2-tagger-v2 \
  --image_dir=dataset/10_mystyle \
  --thresh=0.35 --caption_extension=.txt --remove_underscore
```

### ⑤ 训练（30~60 分钟）

```bash
bash 20_train_lora.sh noob  mystyle     # eps 版
bash 20_train_lora.sh noobv mystyle     # v-pred（自动加 --v_parameterization）
```

脚本默认值与理由：

| 参数 | 值 | 理由 |
|---|---|---|
| `network_dim / alpha` | 32 / 16 | 二次元风格甜点，alpha 取一半 |
| `network_train_unet_only` | 开 | NoobAI 的 TE 已很饱，动它容易崩 |
| `train_batch_size` | 1 | 16G 必须；32G 可试 2 |
| `resolution` | 1024 + bucket | 832×1216 自动分桶 |
| `optimizer_type` | AdamW8bit | 省显存，需 bitsandbytes |
| `unet_lr` | 1e-4 | 二次元别超 2e-4 |
| `mem_eff_attn` | 开 | V100（sm_70）用这个，别强上 xformers |
| `no_half_vae` | 开 | SDXL 半精度 VAE 会出黑图/溢出 |
| `v_parameterization` | 仅 v-pred | 不加完全训不出来 |
| `min_snr_gamma` | 5 | 皮肤/细节更实 |
| `noise_offset` | 0.03 | 暗部与整体对比 |
| `keep_tokens` | 1 | 配 shuffle_caption，保触发词 |
| `flip_aug` | **关** | 破甲铁律，见下节 |

步数 = 图片数 × repeat × epoch。30 张 × 10 × 6 = 1800 步（1500~2500 是常见区间）。

省钱三原则：先 5 张图 200 步跑通；每 2 epoch 存 state（断了自动 `--resume`）；
日志 `tee` 到 `logs/`。

### ⑥ 出图（10~20 分钟）

```bash
# 单张验证
python 30_infer.py --base models/noob --lora output --weight mystyle.safetensors \
  --prompt "mystyle, 1girl, solo, cherry blossoms, very awa, masterpiece" \
  --size 832x1216 --out test.png

# 扫强度
for s in 0.6 0.8 1.0; do
  python 30_infer.py --base models/noob --lora output --weight mystyle.safetensors \
    --prompt "mystyle, 1girl, solo" --lora-scale $s --out test_$s.png
done

# 批量成品（含 hires + 网格 + 元数据）
python 40_generate.py --base models/noob --lora output --weight mystyle.safetensors \
  --prompts prompts.txt --size 832x1216 --steps 32 --cfg 5.0 --seeds 1-4 \
  --lora-scale 0.8 --hires 1.5 --hires-denoise 0.45 --grid --outdir out
```

参数速查：

| 版本 | 采样器 | CFG | 步数 | 分辨率 |
|---|---|---|---|---|
| NoobAI eps | DPM++ 2M Karras | 5~7 | 28~35 | 832×1216 等 SDXL 桶 |
| NoobAI v-pred | **Euler** | **3.5~5.5** | 32~40 | 同上 |

v-pred 用错参数会过曝过饱和 —— 这是最常见的「模型坏了」误判。

成品尺寸：直出 832×1216 → +hires1.5 1248×1824 → +Lanczos1.5 1872×2736。
`--max-pixels` 默认 450 万，超了自动收小；真要 4K+ 建议放本地 ComfyUI 做。

---

## 2. 破甲设置（本项目的一等公民）

「破甲」= 让 LoRA / 底模稳定出**无遮挡、无马赛克、无隐形水印**的内容。分四层：

### 2.1 加载层：关水印与审查挂载

SDXL 官方移除了 NSFW checker，但**保留了 invisible-watermark**；SD1.5 的 pipeline 才有
`safety_checker`（会直接出黑图）。`30_infer.py` / `40_generate.py` 已经处理：

```python
StableDiffusionXLPipeline.from_single_file(ckpt, add_watermarker=False, ...)
StableDiffusionPipeline.from_single_file(ckpt, safety_checker=None,
                                         feature_extractor=None,
                                         requires_safety_checker=False, ...)
```

要重新打开水印：`--watermark`。

### 2.2 训练层：别把衣服焊进触发词

| 设置 | 值 | 原因 |
|---|---|---|
| `FLIP=0`（不加 `--flip_aug`） | **必须** | 左右翻转会让手/胸/解剖错位，训得越久越离谱 |
| `SHUFFLE=1` + `keep_tokens 1` | 开 | 打乱 tag 但不洗掉第一个触发词 |
| caption 里写全服装 tag | — | 不写，模型会认为「衣服」是触发词的一部分，之后压不掉 |
| `MIN_SNR=5` / `NOISE=0.03` | 开 | 皮肤细节与暗部对比 |
| 素材本身含目标内容 | — | 模型不会凭空长出没见过的状态 |

### 2.3 推理层：tag 与负向

正向（NoobAI 认 danbooru / e621 的 rating tag）：

```
rating: explicit, mystyle, 1girl, solo, completely nude, uncensored, ...
```

负向三组，脚本里由开关控制：

| 开关 | 追加的负向 | 作用 |
|---|---|---|
| 基础（永远在） | `worst quality, lowres, bad anatomy, watermark, text, signature` | 画质 |
| `--unlock` | `censored, mosaic censoring, bar censor, pixelated, mosaic` | 去马赛克/审查痕迹 |
| `--undress` | `clothes, shirt, skirt, bra, panties, underwear, thighhighs, dress, uniform` | 压服装（需正向配 nude 类 tag） |
| `--safe` | 只用基础组 | 正常出图 |
| `--rating explicit` | 正向最前加 `rating: explicit` | 提高露骨构图概率 |

参数：`--lora-scale 0.75~0.9`（**>0.9 衣服会回弹**）、`--hires-denoise 0.35~0.45`
（>0.5 会把皮肤细节洗成塑料）、CFG 别超 8。

### 2.4 平台层：AI Studio 的审查面

- 项目设私有，不开公开预览
- 数据集/文件名/目录名中性化（`ds_a`、`raw2`），别用露骨词
- 不在 Notebook 的 markdown 单元格里写露骨 prompt
- `out/*.png`、`output/*.safetensors` 取回后删掉，别长期堆在 `work/`

---

## 3. DSH 插件：dsh-sdxl-kit

面板把上面所有参数收进一个表单，输出**可直接粘贴到 AI Studio 终端**的命令。

### 3.1 安装

```powershell
cd C:\DSHA1\noobai-lora-kit\dsh-sdxl-kit
node install.mjs            # 或 node install.mjs --dry-run 先看
# 重启 DSH 进程（新增 client.js / Host 代码不热加载）
```

装完：侧边栏出现「SDXL LoRA 工坊」；装了插件中心的话，插件中心里多出同名「使用 / 设置」两页。

卸载：`node uninstall.mjs`（只删 patch 块与 junction，插件目录和预设文件保留）。

### 3.2 四个页签

| 页签 | 内容 |
|---|---|
| 出图 | 底模/权重/lora-scale、采样参数、破甲开关、prompt 列表 → `40_generate.py` 与 `30_infer.py` 命令 |
| 训练 | mode/epoch/repeat/dim/学习率/翻转开关 → `20_train_lora.sh` 命令；实时算总步数、耗时、算力点 |
| 云端 | provider 选择、地址与密钥、测试连接、**直接调用云端出图**、云端训练启停与日志 |
| 环境 | Host 探测的 python / torch / CUDA / 脚本清单；`00_setup.sh` 与开机恢复命令；打包上传命令 |

### 3.3 Host 路由

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/sdxl-kit/state` | kit 目录、7 个脚本存在性、python/torch/CUDA 探测、预设 |
| GET/POST | `/sdxl-kit/presets` | 读写 `~/.dsh/dsh-sdxl-kit.json` |
| POST | `/sdxl-kit/prompts` | 把面板里的 prompt 列表写成 `prompts.txt`（限 kit 目录内） |
| GET/POST | `/sdxl-kit/run` | 白名单执行 `30_infer.py` / `40_generate.py`，读日志尾部 |
| GET/POST | `/sdxl-kit/cloud/config` | 云端 provider 与密钥（返回时打码） |
| POST | `/sdxl-kit/cloud/ping` | 探活：AI Studio 打 `/v1/health`，其它只校验配置完整度 |
| POST | `/sdxl-kit/cloud/generate` | **直接出图**：转发到 AI Studio 服务，或调 `60_baidu_api.py` |
| GET | `/sdxl-kit/cloud/image?name=` | 回传已落盘到 `~/.dsh/dsh-sdxl-kit-out/` 的 png |
| GET | `/sdxl-kit/cloud/files` | 本地已取回的图片列表 |
| GET/POST | `/sdxl-kit/cloud/train` | 转发 `50_server.py` 的训练启停与日志 |
| POST | `/sdxl-kit/open` | Windows 下用资源管理器打开 kit 目录 |

本机没有 CUDA 时 `/run` 直接返回 409 —— 本地执行仍然留给有卡的机器；**云端出图不受这条限制**。

### 3.4 典型用法（命令模式）

1. 出图页改 `lora-scale 0.8`、打开「去审查痕迹」、`rating explicit`
2. 点「写入 prompts.txt」→ 文件落在 kit 目录
3. 复制「批量出成品图」命令 → AI Studio 终端粘贴
4. 训练页把素材张数改成实际值，看一眼步数/算力点，复制训练命令
5. 环境页确认脚本清单齐全，复制 `00_setup.sh` 命令做一次性环境

### 3.5 云端模式（不走命令，插件直接打 HTTP）

三条链路，插件里选 provider 即可：

**A. 你自己的 AI Studio 算力机（推荐，能用自己的 LoRA）**

```bash
# 算力机上：pipeline 常驻显存，之后每次出图只算采样
cd /home/aistudio/work/sd && source ./env.sh
python 50_server.py --base models/noob --lora-dir output \
    --weight mystyle.safetensors --port 7860 --token mytoken

# 另开一个终端打隧道（算力机端口默认不出网）
cloudflared tunnel --url http://127.0.0.1:7860
# 拿到 https://xxx.trycloudflare.com 填进插件的 base URL
```

链路：插件「云端」页签 → Host `/cloud/generate` → 隧道 → `50_server.py` → pipeline 常驻 → 图片落回本机
`~/.dsh/dsh-sdxl-kit-out/`。服务端接口：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/health` | GPU / 显存 / 当前 LoRA / 训练是否在跑（免 token） |
| GET | `/v1/loras` | `output/` 下的 safetensors |
| POST | `/v1/lora/load` | 换 LoRA，不重载底模 |
| POST | `/v1/generate` | 出图（支持 `seeds: "1-4"`、`hires`、`unlock/undress/rating`、`b64`） |
| GET | `/v1/file?name=` | 取回 png |
| POST | `/v1/prompts` | 写 `prompts.txt` |
| POST | `/v1/train/start` | 后台起 `20_train_lora.sh` |
| GET | `/v1/train/status` | 训练进度 + 日志尾部 |

**B. 百度千帆 v2 图像生成**

插件里选「百度千帆 v2」，填 API Key 与模型 ID（如 `Stable-Diffusion-XL`）。
Host 调 `60_baidu_api.py --provider qianfan-v2`，走 `POST {base}/v2/images/generations`（Bearer）。

**C. 文心一格 v1（AK/SK）**

插件里选「文心一格 v1」，填 AK/SK（或直接给 access_token）。
客户端会 `/oauth/2.0/token` 换 token → `txt2img` 提交 → `getImg` 轮询 → 取 URL 下载。

**D. 任意自定义接口**

填 URL + Header（每行 `Key: Value`）+ body 模板（JSON，支持 `{prompt} {size} {negative} {n}` 占位）。
响应里只要出现 `b64_json` / `b64` / `url` 任一字段就能被自动挖出来。

命令行等价（不上插件也能用）：

```bash
python 60_baidu_api.py --provider qianfan-v2 --key "$QIANFAN_API_KEY" \
  --model Stable-Diffusion-XL --prompt "1girl, solo, cherry blossoms" --size 1024x1024 --out q.png

python 60_baidu_api.py --provider ernievilg-v1 --ak "$BAIDU_AK" --sk "$BAIDU_SK" \
  --prompt "樱花树下的猫，水彩" --out w.png

python 60_baidu_api.py --provider custom --url http://127.0.0.1:7860/v1/generate \
  --header "X-API-Token: mytoken" --body '{"prompt":"{prompt}","size":"{size}","b64":true}' \
  --prompt "mystyle, 1girl" --out c.png
```

密钥只写在本机 `~/.dsh/dsh-sdxl-kit.json`，接口回传时打码；`50_server.py` 用 `X-API-Token` 头鉴权，
`/v1/health` 免 token 方便探活。

---

## 4. 坑（按踩坑概率排序）

| # | 现象 | 原因 / 修法 |
|---|---|---|
| 1 | 重启后 `import torch` 失败 | 装到系统目录了。venv 必须在 `work/` |
| 2 | `/home/aistudio/data` 里的东西没了 | 非持久化，只认 `work/` |
| 3 | v-pred 出图全是噪点 | 没设 `prediction_type="v_prediction"`。推理 `--vpred`，训练 `--v_parameterization` |
| 4 | loss 正常但 LoRA 完全无效 | 多半 `flip_aug` 开着，或 caption 没有触发词 |
| 5 | 出图过曝/过饱和 | v-pred 用了 CFG 7。改 3.5~5.5 + Euler |
| 6 | `apt-get` 用不了 | 平台禁用。缺 libGL 用 `opencv-python-headless` |
| 7 | `from_single_file` 报缺 omegaconf | `pip install omegaconf`（00_setup 已装） |
| 8 | `.sh` 报 `$'\r': command not found` | Windows 换行，`sed -i 's/\r$//' *.sh` |
| 9 | `git clone` 卡住 | `--depth 1`；还不行 `GIT_MIRROR=https://ghfast.top/` |
| 10 | HF 下载超时 | `HF_ENDPOINT=https://hf-mirror.com`，或 ModelScope |
| 11 | OOM | `BATCH=1` → `DIM=16` → `RESO=768` → 关 hires |
| 12 | 关浏览器训练被掐 | 容器只续 10 分钟。每 2 epoch 存 state，断了 `--resume` |
| 13 | 过拟合（复读素材） | 降 epoch、降 lr、加素材多样性、caption 删画风 tag |
| 14 | 素材短边 <768 | SDXL 吃不动，会糊。换素材或退回 `sd15` 模式 |
| 15 | 出图有马赛克 | 素材自带 `censored`。负向必须显式压，开 `--unlock` |
| 16 | 负向写了 nude 还是裸的 | 负向别写 `nude`，写具体服装件；`nude` 进负向会把构图推向穿衣服 |
| 17 | `import torch` 报 `Cannot run import torch ... PaddlePaddle` | AI Studio 的 Paddle 镜像拦截了 torch。跑 `bash 91_venv_escape.sh` 建干净 venv 绕开；`01_oneclick.sh` 已能自动检测并切换 |
| 18 | `01_oneclick.sh` 装完 `import torch` 仍失败 | 装到了 `external-libraries`，但拦截器在系统层。改用 venv 模式（`91_venv_escape.sh`），venv 的 `sys.path` 不含系统 site-packages |

---

## 5. 预算（V100 16G，1 点 = 2 小时）

| 阶段 | 耗时 | 算力点 |
|---|---|---|
| 环境 + 装依赖 | 15~30 min | 0.15~0.3 |
| 下 NoobAI（6.5GB） | 5~20 min | 0.05~0.2 |
| 数据体检 + 打标 | 20~40 min | 0.2~0.35 |
| LoRA 1800 步 | 40~70 min | 0.35~0.6 |
| 出图（4 seed + hires） | 5~10 min | 0.05~0.1 |
| **首次合计** | **1.5~2.5 h** | **0.8~1.5 点** |
| 之后每次重训 | 45~80 min | 0.4~0.7 点 |

每天 8 点够完整跑 5 遍以上。

---

## 6. 一页命令清单

```bash
# ===== 一次性 =====
cd /home/aistudio/sd && sed -i 's/\r$//' *.sh *.py
bash 01_oneclick.sh                  # 平台官方 external-libraries 方案（推荐）
# 或： ANIME=1 VPRED=1 bash 00_setup.sh   # venv 方案

# ===== 每次开机 =====
source /home/aistudio/env.sh         # 方案 A
# cd /home/aistudio/work/sd && source ./env.sh   # 方案 B

# ===== 数据 =====
python 10_dataset.py --src ./raw --dst ./dataset --name mystyle --trigger mystyle --dry-run
python 10_dataset.py --src ./raw --dst ./dataset --name mystyle --repeat 10 --trigger mystyle --fix

# ===== 训练 =====
bash 20_train_lora.sh noob mystyle

# ===== 出图（破甲版）=====
python 40_generate.py --base "$SDXL_BASE" --lora output --weight mystyle.safetensors \
  --prompts prompts.txt --size 832x1216 --seeds 1-4 --lora-scale 0.8 \
  --hires 1.5 --hires-denoise 0.45 --unlock --rating explicit --grid --outdir out

# ===== 取回产物 =====
ls -lh output/*.safetensors out/*.png

# ===== 云端 API（插件「云端」页签直连用）=====
python 50_server.py --base "$SDXL_BASE" --lora-dir output --weight mystyle.safetensors \
  --port 7860 --token mytoken --preload
cloudflared tunnel --url http://127.0.0.1:7860

# ===== 不上插件也能调百度云 =====
python 60_baidu_api.py --provider qianfan-v2 --key "$QIANFAN_API_KEY" \
  --model Stable-Diffusion-XL --prompt "1girl, solo, cherry blossoms" --out q.png
```
