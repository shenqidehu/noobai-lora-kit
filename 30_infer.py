#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
30_infer.py —— 单张验证：确认 LoRA 到底学到了没有

  python 30_infer.py \
    --base models/noob --lora output --weight mystyle.safetensors \
    --prompt "mystyle, 1girl, solo, cherry blossoms, masterpiece" \
    --size 832x1216 --out test.png

扫强度：

  for s in 0.6 0.8 1.0; do
    python 30_infer.py --base models/noob --lora output --weight mystyle.safetensors \
      --prompt "mystyle, 1girl, solo" --lora-scale $s --out test_$s.png
  done

「破甲」相关开关（默认已关掉 SDXL 隐形水印）：

  --unlock        负向压掉审查痕迹：censored, mosaic censoring, bar censor, pixelated
  --undress       再压掉常见服装 tag（配合正向 nude 才有效，单开只会让构图变怪）
  --rating X      正向最前面加 rating tag：explicit / questionable / sensitive / general
  --watermark     反向：重新打开 invisible-watermark（默认关闭）
  --safe          完全不用破甲负向，只留基础画质负向

注意：diffusers 的 SDXL pipeline 本身没有 NSFW checker，真正要关的是 watermarker；
SD1.5 单文件路径才需要 safety_checker=None（本脚本已处理）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

try:  # Windows 控制台默认 GBK，强制 UTF-8 输出，Linux 下无副作用
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

BASE_NEG = ("worst quality, low quality, lowres, bad anatomy, bad hands, "
            "extra fingers, jpeg artifacts, watermark, text, signature, username")

UNLOCK_NEG = "censored, mosaic censoring, bar censor, pixelated, mosaic"

UNDRESS_NEG = ("clothes, shirt, skirt, bra, panties, underwear, thighhighs, "
               "pantyhose, dress, uniform")

RATINGS = ("explicit", "questionable", "sensitive", "general", "none")


def log(msg: str) -> None:
    print(f"[30_infer] {msg}", flush=True)


def parse_size(text: str) -> tuple[int, int]:
    try:
        w, h = text.lower().replace("*", "x").split("x")
        w, h = int(w), int(h)
    except Exception:
        raise SystemExit(f"--size 格式应为 832x1216，收到 {text!r}")
    if w <= 0 or h <= 0:
        raise SystemExit("--size 必须为正")
    return (w // 8) * 8, (h // 8) * 8


def pick_ckpt(base: Path) -> Path:
    """--base 可以是文件，也可以是目录（目录里取最大的 safetensors/ckpt）。"""
    if base.is_file():
        return base
    if not base.is_dir():
        raise SystemExit(f"--base 不存在：{base}")
    cands = [p for p in list(base.glob("*.safetensors")) + list(base.glob("*.ckpt"))
             if p.stat().st_size > 100 * 1024 * 1024]
    if not cands:
        raise SystemExit(f"{base} 下没有大于 100MB 的模型文件")
    if len(cands) > 1:
        log(f"目录下有 {len(cands)} 个模型，取最大的：{cands[0].name}")
    return max(cands, key=lambda p: p.stat().st_size)


def guess_arch(ckpt: Path, base_dir: Path, explicit: str) -> str:
    if explicit != "auto":
        return explicit
    hay = (ckpt.name + " " + str(base_dir)).lower()
    if "noob" in hay or "illustrious" in hay or "animagine" in hay or "pony" in hay:
        return "sdxl"
    if "sd15" in hay or "sd-v1-5" in hay or "anything" in hay or "counterfeit" in hay:
        return "sd15"
    # 兜底：按文件大小猜（SDXL 单文件 ~6.5GB，SD1.5 ~2GB）
    gb = ckpt.stat().st_size / 1024 ** 3
    return "sdxl" if gb > 4.0 else "sd15"


def build_scheduler(pipe, name: str, vpred: bool):
    from diffusers import (
        DPMSolverMultistepScheduler,
        DPMSolverSDEScheduler,
        EulerAncestralDiscreteScheduler,
        EulerDiscreteScheduler,
        UniPCMultistepScheduler,
    )

    table = {
        "dpmpp2m": (DPMSolverMultistepScheduler, {"use_karras_sigmas": True}),
        "dpmpp_sde": (DPMSolverSDEScheduler, {}),
        "euler": (EulerDiscreteScheduler, {}),
        "euler_a": (EulerAncestralDiscreteScheduler, {}),
        "unipc": (UniPCMultistepScheduler, {}),
    }
    if name == "auto":
        name = "euler" if vpred else "dpmpp2m"
    if name not in table:
        raise SystemExit(f"未知采样器 {name}，可选：{', '.join(table)}")
    cls, extra = table[name]
    cfg = dict(pipe.scheduler.config)
    cfg.update(extra)
    if vpred:
        cfg["prediction_type"] = "v_prediction"
        cfg["timestep_spacing"] = "trailing"
    try:
        return cls.from_config(cfg)
    except Exception as exc:  # noqa: BLE001
        log(f"采样器 {name} 构建失败（{exc}），回退默认")
        return pipe.scheduler


def load_pipeline(ckpt: Path, arch: str, device: str, dtype, watermark: bool, lowvram: bool):
    import torch
    from diffusers import StableDiffusionPipeline, StableDiffusionXLPipeline

    common = dict(torch_dtype=dtype, use_safetensors=ckpt.suffix == ".safetensors")
    if arch == "sdxl":
        pipe = StableDiffusionXLPipeline.from_single_file(
            str(ckpt), add_watermarker=watermark, **common)
    else:
        pipe = StableDiffusionPipeline.from_single_file(
            str(ckpt),
            safety_checker=None,
            feature_extractor=None,
            requires_safety_checker=False,
            **common,
        )
        # 双保险：有的 diffusers 版本会忽略 kwargs
        pipe.safety_checker = None
        pipe.feature_extractor = None

    # 去掉可能存在的 NSFW/水印模块（SDXL 无 safety_checker，这里只是兜底）
    for attr in ("safety_checker", "watermarker"):
        if hasattr(pipe, attr):
            try:
                setattr(pipe, attr, None)
            except Exception:
                pass

    pipe.set_progress_bar_config(disable=False)
    if lowvram and device.startswith("cuda"):
        pipe.enable_model_cpu_offload()
    else:
        pipe.to(device)
    try:
        pipe.enable_vae_slicing()
        pipe.enable_vae_tiling()
    except Exception:
        pass
    return pipe


def attach_lora(pipe, lora_arg: str | None, weight: str | None, scale: float) -> str:
    if not lora_arg and not weight:
        return ""
    if weight:
        w = Path(weight)
        if w.is_file():
            target, weight_name = w, None
        else:
            lora_dir = Path(lora_arg or "output")
            cand = lora_dir / weight
            if not cand.is_file():
                raise SystemExit(f"找不到 LoRA 权重：{weight}（在 {lora_dir} 下也没有）")
            target, weight_name = lora_dir, weight
    else:
        target, weight_name = Path(lora_arg), None

    try:
        if target.is_dir():
            pipe.load_lora_weights(str(target), weight_name=weight_name, adapter_name="lora")
        else:
            pipe.load_lora_weights(str(target), adapter_name="lora")
        pipe.set_adapters(["lora"], adapter_weights=[scale])
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(
            f"LoRA 加载失败：{exc}\n"
            f"提示：kohya 的 LoRA 需要 diffusers>=0.31；也可以先用 "
            f"`python -c \"from diffusers import StableDiffusionXLPipeline\"` 确认版本。"
        ) from exc
    return str(target)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="单张验证 LoRA")
    ap.add_argument("--base", default=os.environ.get("SDXL_BASE")
                    or os.path.join(os.environ.get("MODEL_ROOT", "models"), "noob"),
                    help="底模文件或目录（默认取 $SDXL_BASE，或 $MODEL_ROOT/noob）")
    ap.add_argument("--arch", default="auto", choices=["auto", "sdxl", "sd15"])
    ap.add_argument("--lora", default="output", help="LoRA 所在目录")
    ap.add_argument("--weight", default=None, help="LoRA 文件名，如 mystyle.safetensors")
    ap.add_argument("--lora-scale", type=float, default=0.8)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--negative", default=None, help="覆盖负向提示词")
    ap.add_argument("--rating", default="none", choices=RATINGS,
                    help="在正向最前加 rating tag（NoobAI 认 rating: explicit）")
    ap.add_argument("--size", default="832x1216")
    ap.add_argument("--steps", type=int, default=32)
    ap.add_argument("--cfg", type=float, default=None, help="缺省：eps 6.0 / v-pred 4.5")
    ap.add_argument("--sampler", default="auto")
    ap.add_argument("--seed", type=int, default=-1, help="-1 = 随机")
    ap.add_argument("--vpred", "--v-pred", dest="vpred", action="store_true",
                    help="v-prediction 底模（NoobAI Vpred）；不加会出噪点")
    ap.add_argument("--hires", type=float, default=0.0, help="放大倍数，如 1.5；0=关闭")
    ap.add_argument("--hires-denoise", type=float, default=0.4)
    ap.add_argument("--out", default="test.png")
    ap.add_argument("--unlock", action="store_true", help="负向压掉审查痕迹")
    ap.add_argument("--undress", action="store_true", help="负向压掉常见服装 tag")
    ap.add_argument("--safe", action="store_true", help="只用基础负向，不加破甲组")
    ap.add_argument("--watermark", action="store_true", help="打开 SDXL 隐形水印（默认关）")
    ap.add_argument("--lowvram", action="store_true", help="CPU offload，16G 卡爆显存时用")
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--meta", default=None, help="把本次参数写成 json")
    args = ap.parse_args(argv)

    import torch

    device = "cpu" if args.cpu else ("cuda" if torch.cuda.is_available() else "cpu")
    if device == "cpu":
        log("没有可用 CUDA，走 CPU（很慢，仅用于验证代码路径）")
    dtype = torch.float16 if device == "cuda" else torch.float32

    base = Path(args.base).expanduser().resolve()
    ckpt = pick_ckpt(base)
    arch = guess_arch(ckpt, base, args.arch)
    log(f"底模 {ckpt}  arch={arch}  device={device}")

    t0 = time.time()
    pipe = load_pipeline(ckpt, arch, device, dtype, args.watermark, args.lowvram)
    log(f"pipeline 加载完成 {time.time() - t0:.1f}s")

    pipe.scheduler = build_scheduler(pipe, args.sampler, args.vpred)
    log(f"scheduler={type(pipe.scheduler).__name__} vpred={args.vpred}")

    lora_info = attach_lora(pipe, args.lora, args.weight, args.lora_scale)
    if lora_info:
        log(f"LoRA {lora_info} scale={args.lora_scale}")

    # ---- 提示词 ----
    prompt = args.prompt.strip()
    if args.rating != "none":
        prompt = f"rating: {args.rating}, " + prompt

    neg_parts = [args.negative] if args.negative is not None else [BASE_NEG]
    if args.negative is None and not args.safe:
        if args.unlock:
            neg_parts.append(UNLOCK_NEG)
        if args.undress:
            neg_parts.append(UNDRESS_NEG)
    negative = ", ".join(p for p in neg_parts if p)

    cfg = args.cfg if args.cfg is not None else (4.5 if args.vpred else 6.0)
    width, height = parse_size(args.size)
    seed = args.seed if args.seed >= 0 else int(torch.randint(0, 2 ** 31 - 1, (1,)).item())

    log(f"prompt: {prompt}")
    log(f"negative: {negative}")
    log(f"size={width}x{height} steps={args.steps} cfg={cfg} seed={seed}")

    gen = torch.Generator(device="cpu").manual_seed(seed)
    t0 = time.time()
    result = pipe(
        prompt=prompt,
        negative_prompt=negative,
        width=width,
        height=height,
        num_inference_steps=args.steps,
        guidance_scale=cfg,
        generator=gen,
    )
    image = result.images[0]
    log(f"txt2img 完成 {time.time() - t0:.1f}s")

    # ---- 可选 hires ----
    if args.hires and args.hires > 1.0:
        from diffusers import AutoPipelineForImage2Image

        w2 = int(width * args.hires) // 8 * 8
        h2 = int(height * args.hires) // 8 * 8
        log(f"hires fix -> {w2}x{h2} denoise={args.hires_denoise}")
        i2i = AutoPipelineForImage2Image.from_pipe(pipe)
        i2i.set_progress_bar_config(disable=False)
        gen2 = torch.Generator(device="cpu").manual_seed(seed + 1)
        up = image.resize((w2, h2), resample=3)  # 3 = BICUBIC
        image = i2i(
            prompt=prompt,
            negative_prompt=negative,
            image=up,
            strength=args.hires_denoise,
            num_inference_steps=args.steps,
            guidance_scale=cfg,
            generator=gen2,
        ).images[0]

    # ---- 落盘 + 元数据 ----
    from PIL import PngImagePlugin

    out = Path(args.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "prompt": prompt,
        "negative": negative,
        "size": f"{image.width}x{image.height}",
        "steps": args.steps,
        "cfg": cfg,
        "seed": seed,
        "sampler": type(pipe.scheduler).__name__,
        "vpred": args.vpred,
        "lora": args.weight or lora_info,
        "lora_scale": args.lora_scale,
        "base": ckpt.name,
        "unlock": args.unlock,
        "undress": args.undress,
    }
    info = PngImagePlugin.PngInfo()
    for k, v in meta.items():
        info.add_text(k, str(v))
    image.save(out, pnginfo=info)
    log(f"已保存 {out}  ({image.width}x{image.height})")

    if args.meta:
        Path(args.meta).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"参数写入 {args.meta}")

    if device == "cuda":
        log(f"显存峰值 {torch.cuda.max_memory_allocated() / 1024 ** 3:.2f} GB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
