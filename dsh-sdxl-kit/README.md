# dsh-sdxl-kit

SDXL / NoobAI LoRA 工坊 —— DeepSeek Harness 插件。

把 `noobai-lora-kit` 的 5 个脚本参数收进一个面板：改数值 → 复制命令 → 粘到 AI Studio 跑。

## 功能

| 页签 | 做什么 |
|---|---|
| 出图 | 底模 / 权重 / lora-scale / 采样参数 / 破甲开关 / prompt 列表 → `40_generate.py`、`30_infer.py` 命令 |
| 训练 | mode / epoch / repeat / dim / lr / 翻转开关 → `20_train_lora.sh` 命令，实时估算步数、耗时、算力点 |
| 云端 | provider（AI Studio 自建 / 千帆 v2 / 文心一格 / 自定义）、密钥、测试连接、直接出图、云端训练 |
| 环境 | 探测本机 python / torch / CUDA / 脚本清单；`00_setup.sh` 与开机恢复命令；打包上传命令 |

## 云端直连

不用复制命令：填好地址和 token，点「调用云端生成」，图片直接落到 `~/.dsh/dsh-sdxl-kit-out/` 并在这里预览。

- **AI Studio 自建服务**：算力机上 `python 50_server.py --base models/noob --lora-dir output --weight xxx.safetensors --port 7860 --token TOKEN`，再 `cloudflared tunnel --url http://127.0.0.1:7860` 拿公网地址
- **千帆 v2**：API Key + 模型 ID
- **文心一格 v1**：AK / SK
- **自定义**：URL + Header 行 + body 模板（`{prompt} {size} {negative} {n}`）

## 安装

```powershell
node install.mjs --dry-run     # 先看会改什么
node install.mjs               # 写入 cordis.patch.yml + node_modules junction
# 重启 DSH
```

卸载：`node uninstall.mjs`。预设文件 `~/.dsh/dsh-sdxl-kit.json` 不会被删。

## 依赖

- DSH 0.2.x（desktop / web profile 均可，手机端 DSH Go 同样可用）
- 插件本体零运行时依赖，只 `require('react')`
- 面板的「探测 / 写文件 / 本地执行」需要 Host 的 `webServer`；没有时自动降级为「只能生成命令」

## 破甲开关对照

| 面板开关 | 命令参数 | 效果 |
|---|---|---|
| 去审查痕迹 | `--unlock` | 负向压 `censored, mosaic censoring, bar censor, pixelated` |
| 压服装 tag | `--undress` | 负向压服装组（要正向配 `nude` 类 tag） |
| rating 前缀 | `--rating explicit` | 正向最前加 `rating: explicit` |
| 打水印 | `--watermark` | 默认**不带**，即 `add_watermarker=False` |
| 纯画质负向 | `--safe` | 不用破甲负向组 |
| flip_aug | `FLIP=1` | 默认**关**：翻转会让解剖错位 |
| shuffle + keep_tokens | `SHUFFLE=1` | 打乱 tag 但保住第一个触发词 |

## 路由

见 `docs/DETAIL.md`。前缀 `/sdxl-kit`，只监听 127.0.0.1。

## 结构

```
index.js           Host：/state /presets /prompts /run /open
client.js          浏览器：sidebar.panellist + main + plugin-hub.usage/settings
cordis.patch.yml  bundle patch（install.mjs 会改 name 为 file:// 绝对路径）
install.mjs       安装（幂等，带备份）
uninstall.mjs     卸载
```
