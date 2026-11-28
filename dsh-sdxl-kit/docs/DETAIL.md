# dsh-sdxl-kit 详情

把 `noobai-lora-kit`（00_setup / 10_dataset / 20_train_lora / 30_infer / 40_generate）
的参数面整理成一个面板：改数值 → 生成可直接粘贴的命令 → 在 AI Studio 里跑。

## 四个页签

| 页签 | 作用 |
|---|---|
| 出图 | prompt 列表 + 采样参数 + 破甲开关 → `40_generate.py` 命令 / `30_infer.py` 单张命令 |
| 训练 | mode / epoch / repeat / dim / flip → `20_train_lora.sh` 命令，同时给出步数、耗时、算力点估算 |
| 云端 | 选 provider、填地址与密钥、测试连接、**直接调云端出图**、云端训练启停与日志 |
| 环境 | 探测本机 python / torch / CUDA / 脚本目录，给出 `00_setup.sh` 与每次开机的恢复命令 |

## 云端 provider

| provider | 走什么 | 需要的字段 |
|---|---|---|
| `aistudio` | 转发到算力机上的 `50_server.py`（`/v1/generate`、`/v1/train/*`） | base URL（隧道地址）、API Token |
| `qianfan` | `60_baidu_api.py --provider qianfan-v2` → `{base}/v2/images/generations` | API Key、模型 ID |
| `ernievilg` | `60_baidu_api.py --provider ernievilg-v1`（AK/SK 换 token + 轮询） | AK、SK、（可选）风格 |
| `custom` | `60_baidu_api.py --provider custom`，URL + Header + body 模板 | URL、Header 行、body JSON |

返回的图片统一落盘到 `~/.dsh/dsh-sdxl-kit-out/`，前端用同源 `/sdxl-kit/cloud/image?name=` 预览，
不把 base64 塞进页面。

## 破甲相关开关

- **去审查痕迹**：负向追加 `censored, mosaic censoring, bar censor, pixelated`，命令加 `--unlock`
- **压服装**：负向追加服装 tag 组，命令加 `--undress`（要配合正向 `nude` 类 tag，单开会让构图变怪）
- **rating**：给每条 prompt 前面加 `rating: explicit`（NoobAI 认这个前缀）
- **水印**：默认不带 `--watermark`，即 `add_watermarker=False`
- **训练侧**：`FLIP=0`（翻转会让解剖错位）、`SHUFFLE=1` + `keep_tokens 1`（保触发词）、`MIN_SNR=5`、`NOISE=0.03`

## Host 路由

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/sdxl-kit/state` | 脚本目录、脚本存在性、python/torch/CUDA 探测结果、已存预设 |
| GET/POST | `/sdxl-kit/presets` | 读写 `~/.dsh/dsh-sdxl-kit.json` |
| POST | `/sdxl-kit/prompts` | 把面板里的 prompt 列表写成 `prompts.txt`（限 kit 目录内） |
| POST | `/sdxl-kit/run` | 白名单执行 `30_infer.py` / `40_generate.py`（本机有 CUDA 才有意义） |
| GET | `/sdxl-kit/run?id=` | 读那次运行的日志尾部 |
| GET/POST | `/sdxl-kit/cloud/config` | 云端 provider / 地址 / 密钥（回传打码） |
| POST | `/sdxl-kit/cloud/ping` | 探活 |
| POST | `/sdxl-kit/cloud/generate` | 直连出图（aistudio 转发 / 百度云走 60_baidu_api.py） |
| GET | `/sdxl-kit/cloud/image?name=` | 取回落盘的 png |
| GET | `/sdxl-kit/cloud/files` | 本地已取回的图片 |
| GET/POST | `/sdxl-kit/cloud/train` | 云端训练状态与启动 |
| POST | `/sdxl-kit/open` | Windows 下用资源管理器打开 kit 目录 |

路由不注册鉴权：Web 只监听 `127.0.0.1`，且 `/run` 只接受白名单脚本名。

## 槽位

- `sidebar.panellist` + `main`（id 都是 `dsh-sdxl-kit`）
- `plugin-hub.usage` / `plugin-hub.settings`（装了插件中心时自动出现）
