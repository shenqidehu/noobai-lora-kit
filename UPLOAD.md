# 把文件传到 AI Studio：五种方式

先决定用哪种，别一股脑往网页上传面板里塞 6.5GB。

## 0. 分流表

| 内容 | 大小 | 用哪种 |
|---|---|---|
| 9 个脚本 + 3 个 md（本项目） | < 300KB | 方式 1 / 2 / 4 |
| 素材 zip（20~40 张图） | 20~200MB | 方式 2 / 3 |
| 素材 > 500MB | 大 | 方式 3（数据集）或 5（直链） |
| 底模 NoobAI 6.5GB | 6.5GB | **不要上传**，算力机上 `snapshot_download` |
| LoRA 产物 / 成品图 | 几十 MB | 反向：方式 6 |

一句话：**能在线拉的就别上传**。底模、依赖包、sd-scripts 全都有源，上传纯浪费算力点。

---

## 方式 1 · 网页文件面板（小文件最直接）

1. 打开项目 → 左侧竖排图标最下面那个「文件」图标
2. 确认路径是 `/home/aistudio`（不是 `/home/aistudio/data`）
3. 点「上传文件」，可多选；也可以直接把文件从资源管理器拖进面板
4. 上传完点刷新，右侧文件树会更新

```bash
# 算力机终端里确认
ls -lh /home/aistudio
```

**坑**：传进 `/home/aistudio/data` 重启会还原；单文件超过几百 MB 容易断，别拿它传素材包。

---

## 方式 2 · Notebook 单元格上传（可批量、有进度）

在 Notebook 新建一个单元格：

```python
import os, ipywidgets as widgets
from IPython.display import display

DEST = '/home/aistudio/sd'
os.makedirs(DEST, exist_ok=True)

up = widgets.FileUpload(multiple=True, description='选择文件')
display(up)

def _save(_change=None):
    val = up.value
    # ipywidgets v8 是 tuple[dict]，v7 是 dict[str, dict]
    items = val if isinstance(val, (list, tuple)) else list(val.values())
    for info in items:
        name = info['name']
        data = info['content']
        path = os.path.join(DEST, name)
        with open(path, 'wb') as f:
            f.write(data)
        print(f'saved {path}  {len(data)} bytes')

up.observe(_save, names='value')
```

选完文件立刻落盘到 `/home/aistudio/sd`。适合传脚本、`prompts.txt`、几 MB 的素材。

---

## 方式 3 · 数据集挂载（大文件唯一正解）

1. 顶部导航「数据集」→ 新建数据集
2. 上传你的 zip（几百 MB 到几 GB 都能放）
3. 回到项目 → 左侧「数据集」→ 挂载刚建的数据集
4. 挂载后出现在 `/home/aistudio/data/dataXXXXX/`

```bash
ls /home/aistudio/data                      # 看到 data123456 这样的目录
ls /home/aistudio/data/data123456           # 里面是你上传的 zip

# 解压到持久目录（不要在 /data 里干活）
unzip -o /home/aistudio/data/data123456/raw.zip -d /home/aistudio/sd/raw
ls /home/aistudio/sd/raw | head
```

**坑**：`/data` 只读且重启还原，只能当"投递箱"用，解压目标必须在 `/home/aistudio` 其它目录。

---

## 方式 4 · Git clone（脚本类最优，还能一键更新）

### 4.1 仓库已经建好了

```
https://github.com/shenqidehu/noobai-lora-kit
```

公开仓库，29 个文件全在里面（含打好的 `noobai-lora-kit.zip`）。
以后你改本地脚本，我这边重新 push 一次，算力机上 `git pull` 就同步。

### 4.2 算力机上一条命令

```bash
cd /home/aistudio
git clone --depth 1 https://github.com/shenqidehu/noobai-lora-kit.git sd
cd sd && ls
```

GitHub 在算力机上偶尔很慢，加镜像前缀：

```bash
cd /home/aistudio
git clone --depth 1 https://ghfast.top/https://github.com/shenqidehu/noobai-lora-kit.git sd
```

国内更稳的备选（AtomGit / Gitee 同名仓库，代码一样）：

```bash
git clone --depth 1 https://gitee.com/<你的账号>/noobai-lora-kit.git sd
```

### 4.3 以后更新

```bash
cd /home/aistudio/sd && git pull
```

**这是唯一能"改一次、处处同步"的方式**，脚本迭代频繁时用它。
注意 `git clone` 会把 zip 也拉下来（97KB，顺手能当备份）。

### 4.4 自己重新推（改了代码之后）

```powershell
cd C:\DSHA1\noobai-lora-kit
git add -A
git commit -m "update"
git push
```

或者直接让我用 `repo_publish` 再发一次。

---

## 方式 5 · 公网直链 + wget（网盘 / HF / 临时服务）

### 5.1 HuggingFace 中转（国内最稳，有镜像加速）

```bash
# 本地（一次）
pip install -U huggingface_hub
huggingface-cli login                                  # 填 write token
huggingface-cli upload <你的账号>/kit-dataset ./noobai-lora-kit.zip kit.zip --repo-type dataset
```

```bash
# 算力机
export HF_ENDPOINT=https://hf-mirror.com
huggingface-cli download <你的账号>/kit-dataset kit.zip --repo-type dataset --local-dir /home/aistudio
unzip -o /home/aistudio/kit.zip -d /home/aistudio/sd
```

优点：镜像走国内、可断点续传、几 GB 也没问题。

### 5.2 临时文件服务（几小时内有效，适合一次性）

```powershell
# Windows 本地
curl.exe -F "file=@noobai-lora-kit.zip" https://0x0.st
# 返回一个 https://0x0.st/xxxx.zip
```

```bash
# 算力机
wget -O kit.zip "https://0x0.st/xxxx.zip"
unzip -o kit.zip -d /home/aistudio/sd
```

### 5.3 百度网盘（不推荐，限速严重）

`bypy` 或 aria2 + 分享直链，非会员几十 KB/s，几百 MB 能等到天荒地老。只适合最后手段。

---

## 方式 6 · 反向：把产物拿回来

| 产物 | 怎么取 |
|---|---|
| 单张图 | 网页文件面板直接下载 |
| 一批图 | 打包 `zip -r out.zip out/` 再下载 |
| LoRA 权重 | `output/*.safetensors`，几十 MB，面板下载 |
| 训练日志 | `logs/*.log`，几 MB |
| 走 API | `50_server.py` 的 `GET /v1/file?name=`，或 DSH 插件「云端」页签直接预览 |

想批量拉：算力机上 `python -m http.server 8000` 再用 `cloudflared tunnel` 暴露，本地浏览器直接下。

---

## 底模怎么弄进来（6.5GB 的专门处理）

**别用网页文件面板传 6.5GB** —— 会断，而且上行带宽通常比算力机下行慢。

三条路，按「先试哪个」排序：

| 路 | 耗时 | 前提 | 适合谁 |
|---|---|---|---|
| A 算力机直连 + 多线程 | 10~40 分钟 | 算力机能连 hf-mirror | **先试这个**，多数情况够用 |
| B 本地下载 → 数据集上传 → 挂载 | 20~60 分钟 | 本地上行 ≥ 20Mbps | A 实在慢的时候 |
| C ModelScope / 网盘直链 | 看源 | 有账号 | 备选 |

### A · 算力机上多线程直下（推荐）

先开 HF 官方加速器：

```bash
pip install -U hf_transfer
export HF_HUB_ENABLE_HF_TRANSFER=1
export HF_ENDPOINT=https://hf-mirror.com
huggingface-cli download Laxhar/noobai-XL-1.1 \
  --local-dir /home/aistudio/models/noob --include "*.safetensors"
```

还是慢就上分段下载（16 线程，断点续传）：

```bash
cd /home/aistudio/sd

# 1) 先看仓库里到底叫什么文件名
python 93_parallel_download.py --list "https://hf-mirror.com/api/models/Laxhar/noobai-XL-1.1"

# 2) 按上一步打印的名字下（文件名以实际为准）
python 93_parallel_download.py \
  --url "https://hf-mirror.com/Laxhar/noobai-XL-1.1/resolve/main/noobaiXLNAIXL_epsilonPred11Version.safetensors" \
  --out /home/aistudio/models/noob/noobai-xl-1.1.safetensors \
  --threads 16
```

断了直接重跑，已完成的分片会跳过，只补没下完的。

### B · 本地下载 → 数据集 → 挂载 → 落位

**① 本地下载**（Windows，走镜像）

```powershell
$env:HF_ENDPOINT = "https://hf-mirror.com"
pip install -U huggingface_hub hf_transfer
$env:HF_HUB_ENABLE_HF_TRANSFER = "1"
huggingface-cli download Laxhar/noobai-XL-1.1 --local-dir D:\models\noob --include "*.safetensors"
```

慢的话用同一个多线程脚本（本地也能跑）：

```powershell
python 93_parallel_download.py --url "https://hf-mirror.com/.../resolve/main/xxx.safetensors" --out D:\models\noob\noobai.safetensors --threads 16
```

**② 上传到数据集**

AI Studio 顶部「数据集」→ 新建 → 上传那个 `.safetensors`（或打成 zip）。
单文件太大传不上就分卷：

```powershell
# 6.5GB 切成 2GB 一块
& "C:\Program Files\7-Zip\7z.exe" a -v2000m noob.7z D:\models\noob\*.safetensors
```

**③ 项目里挂载数据集**，文件出现在 `/home/aistudio/data/dataXXXXX/`。

**④ 落位 + 校验**

```bash
cd /home/aistudio/sd
bash 94_mount_model.sh                 # 自动扫描、校验 safetensors 头、软链到 models/
# 或
bash 94_mount_model.sh --copy          # 复制一份，不依赖数据集挂载
bash 94_mount_model.sh --dry-run       # 只看扫到什么
```

它会做三件事：找 >1GB 的模型文件 → 校验文件头（防止下了一半）→ 按文件名分到 `models/noob` 或 `models/noobv`。

**软链 vs 复制**：默认软链（省 6.5GB 空间，`/data` 重启后仍在）；如果你会「卸载数据集」，用 `--copy`。

### C · ModelScope / 网盘直链

```bash
pip install modelscope
modelscope download --model <ModelScope 上的同名仓库> --local_dir /home/aistudio/models/noob
```

百度网盘非会员限速几十 KB/s，6.5GB 基本不可行，只当最后手段。

### 校验下完的文件

```bash
python - <<'PY'
import json, struct, sys
p = "/home/aistudio/models/noob/xxx.safetensors"
with open(p, "rb") as f:
    n = struct.unpack("<Q", f.read(8))[0]
    meta = json.loads(f.read(n))
print(len([k for k in meta if k != "__metadata__"]), "个张量 — 能解析就是完整的")
PY
```

`94_mount_model.sh` 已经内置这个校验，坏文件会被标出来。

---

## 上传后必做（四条，漏一条就报错）

```bash
cd /home/aistudio/sd

# 1) 去 CRLF（Windows 上传的 .sh 必须做，否则 $'\r': command not found）
sed -i 's/\r$//' *.sh *.py

# 2) 补执行位（zip 打包常丢）
chmod +x *.sh

# 3) 装环境
bash 01_oneclick.sh

# 4) 验证持久化（第一次打基线 → 重启 kernel → 再跑一次）
bash 02_check_persist.sh
```

---

## 坑表

| 现象 | 原因 | 修法 |
|---|---|---|
| `$'\r': command not found` | Windows 换行 | `sed -i 's/\r$//' *.sh *.py` |
| 重启后文件没了 | 传进了 `/home/aistudio/data` | 移到 `/home/aistudio` 其它目录 |
| 上传完 `ls` 看不到 | 当前目录不对 | `pwd; ls -la /home/aistudio` |
| 解压后中文名乱码 | zip 用 GBK 存文件名 | `unzip -O CP936 x.zip`，或打包前改成 ASCII 名 |
| `Permission denied` | 没执行位 | 用 `bash xxx.sh`，别 `./xxx.sh` |
| 网页上传中途失败 | 文件太大 | 改方式 3 或 5 |
| 解压多出一层目录 | 打包时带了父目录 | `mv noobai-lora-kit/* . && rmdir noobai-lora-kit` |
| `unzip: command not found` | 精简镜像 | `python -c "import zipfile;zipfile.ZipFile('kit.zip').extractall('.')"` |

---

## 推荐组合

| 你的情况 | 建议 |
|---|---|
| 只传一次、文件不大 | 方式 1（网页面板） |
| 脚本要反复改 | 方式 4（Git） |
| 素材几十上百 MB | 方式 3（数据集） |
| 素材几百 MB 以上 | 方式 5.1（HF 中转） |
| 底模 | 一个都不用传，`01_oneclick.sh` 会下 |
