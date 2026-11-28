#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
40_generate.py —— 批量出成品图（txt2img → hires fix → 可选 Lanczos → 网格 → PNG 元数据）

  python 40_generate.py \
    --base models/noob --lora output --weight mystyle.safetensors \
    --prompts prompts.txt \
    --size 832x1216 --steps 32 --cfg 5.0 \
    --seeds 1-4 --lora-scale 0.8 \
    --hires 1.5 --hires-denoise 0.45 \
    --grid --outdir out

「破甲」默认行为：
  - 不加载 SDXL invisible-watermark（--watermark 可打开）
  - 负向默认只含画质组；--unlock 追加去审查痕迹组，--undress 追加服装组
  - --rating explicit 给每条 prompt 前面加 rating tag

产物：
  out/00_<slug>_s1.png ...        单图（带 PNG 文本元数据，可回查参数）
  out/grid_00_<slug>.png          同一 prompt 的多 seed 对比网格
  out/_manifest.json              本次全部参数与文件清单
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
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
    print(f"[40_generate] {msg}", flush=True)


def parse_size(text: str) -> tuple[int, int]:
    try:
        w, h = text.lower().replace("*", "x").split("x")
        return (int(w) // 8) * 8, (int(h) // 8) * 8
    except Exception:
        raise SystemExit(f"--size 格式应为 832x1216，收到 {text!r}")


def parse_seeds(text: str) -> list[int]:
    out: list[int] = []
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start, end = int(a), int(b)
            step = 1 if end >= start else -1
            out.extend(range(start, end + step, step))
        else:
            out.append(int(part))
    if not out:
        out = [-1]
    return out


def pick_ckpt(base: Path) -> Path:
    if base.is_file():
        return base
    if not base.is_dir():
        raise SystemExit(f"--base 不存在：{base}")
    cands = [p for p in list(base.glob("*.safetensors")) + list(base.glob("*.ckpt"))
             if p.stat().st_size > 100 * 1024 * 1024]
    if not cands:
        raise SystemExit(f"{base} 下没有大于 100MB 的模型文件")
    return max(cands, key=lambda p: p.stat().st_size)


def guess_arch(ckpt: Path, base_dir: Path, explicit: str) -> str:
    if explicit != "auto":
        return explicit
    hay = (ckpt.name + " " + str(base_dir)).lower()
    if any(k in hay for k in ("noob", "illustrious", "animagine", "pony")):
        return "sdxl"
    if any(k in hay for k in ("sd15", "sd-v1-5", "anything", "counterfeit")):
        return "sd15"
    return "sdxl" if ckpt.stat().st_size / 1024 ** 3 > 4.0 else "sd15"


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
    cls, extra = table[name]
    cfg = dict(pipe.scheduler.config)
    cfg.update(extra)
    if vpred:
        cfg["prediction_type"] = "v_prediction"
        cfg["timestep_spacing"] = "trailing"
    return cls.from_config(cfg)


def load_pipeline(ckpt: Path, arch: str, device: str, dtype, watermark: bool, lowvram: bool):
    from diffusers import StableDiffusionPipeline, StableDiffusionXLPipeline

    common = dict(torch_dtype=dtype, use_safetensors=ckpt.suffix == ".safetensors")
    if arch == "sdxl":
        pipe = StableDiffusionXLPipeline.from_single_file(
            str(ckpt), add_watermarker=watermark, **common)
    else:
        pipe = StableDiffusionPipeline.from_single_file(
            str(ckpt), safety_checker=None, feature_extractor=None,
            requires_safety_checker=False, **common)
        pipe.safety_checker = None
        pipe.feature_extractor = None

    for attr in ("safety_checker", "watermarker"):
        if hasattr(pipe, attr):
            try:
                setattr(pipe, attr, None)
            except Exception:
                pass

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


def attach_lora(pipe, lora_arg: str | None, weight: str | None, scale: float):
    if not lora_arg and not weight:
        return None
    if weight:
        w = Path(weight)
        if w.is_file():
            target, weight_name = w, None
        else:
            lora_dir = Path(lora_arg or "output")
            cand = lora_dir / weight
            if not cand.is_file():
                raise SystemExit(f"找不到 LoRA 权重：{weight}")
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
        raise SystemExit(f"LoRA 加载失败：{exc}") from exc
    return str(target)


def slugify(text: str, limit: int = 28) -> str:
    s = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "-", text).strip("-")
    return (s[:limit] or "prompt").lower()


def make_grid(images: list, cols: int | None = None):
    from PIL import Image

    n = len(images)
    cols = cols or max(1, int(math.ceil(math.sqrt(n))))
    rows = int(math.ceil(n / cols))
    w, h = images[0].size
    canvas = Image.new("RGB", (w * cols, h * rows), (18, 18, 20))
    for i, im in enumerate(images):
        r, c = divmod(i, cols)
        canvas.paste(im.convert("RGB"), (c * w, r * h))
    return canvas


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="批量出成品图")
    ap.add_argument("--base", default=os.environ.get("SDXL_BASE")
                    or os.path.join(os.environ.get("MODEL_ROOT", "models"), "noob"),
                    help="底模文件或目录（默认取 $SDXL_BASE，或 $MODEL_ROOT/noob）")
    ap.add_argument("--arch", default="auto", choices=["auto", "sdxl", "sd15"])
    ap.add_argument("--lora", default="output")
    ap.add_argument("--weight", default=None)
    ap.add_argument("--lora-scale", type=float, default=0.8)
    ap.add_argument("--prompts", default=None, help="每行一个 prompt 的 txt")
    ap.add_argument("--prompt", action="append", default=None,
                    help="直接给一条 prompt（可重复），与 --prompts 二选一")
    ap.add_argument("--negative", default=None)
    ap.add_argument("--rating", default="none", choices=RATINGS)
    ap.add_argument("--size", default="832x1216")
    ap.add_argument("--steps", type=int, default=32)
    ap.add_argument("--cfg", type=float, default=None)
    ap.add_argument("--sampler", default="auto")
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--vpred", "--v-pred", dest="vpred", action="store_true")
    ap.add_argument("--hires", type=float, default=0.0)
    ap.add_argument("--hires-denoise", type=float, default=0.4)
    ap.add_argument("--lanczos", type=float, default=0.0, help="hires 之后再用 Lanczos 放大多少倍")
    ap.add_argument("--grid", action="store_true", help="同 prompt 多 seed 拼对比图")
    ap.add_argument("--outdir", default="out")
    ap.add_argument("--max-pixels", type=float, default=4_500_000,
                    help="单图像素上限，超了自动收小（默认 450 万）")
    ap.add_argument("--unlock", action="store_true")
    ap.add_argument("--undress", action="store_true")
    ap.add_argument("--safe", action="store_true")
    ap.add_argument("--watermark", action="store_true")
    ap.add_argument("--lowvram", action="store_true")
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不加载模型")
    args = ap.parse_args(argv)

    # ---- prompt 来源 ----
    prompts: list[str] = []
    if args.prompts:
        p = Path(args.prompts)
        if not p.is_file():
            raise SystemExit(f"--prompts 不存在：{p}")
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                prompts.append(line)
    for extra in (args.prompt or []):
        if extra.strip():
            prompts.append(extra.strip())
    if not prompts:
        raise SystemExit("没有 prompt：给 --prompts 文件或 --prompt \"...\"")

    width, height = parse_size(args.size)
    seeds = parse_seeds(args.seeds)
    cfg = args.cfg if args.cfg is not None else (4.5 if args.vpred else 6.0)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    # ---- 尺寸规划 + max-pixels 保护 ----
    hires = args.hires if args.hires > 1.0 else 0.0
    lanczos = args.lanczos if args.lanczos > 1.0 else 0.0
    final_w, final_h = width, height
    if hires:
        final_w, final_h = int(width * hires) // 8 * 8, int(height * hires) // 8 * 8
    if lanczos:
        final_w, final_h = int(final_w * lanczos) // 8 * 8, int(final_h * lanczos) // 8 * 8
    while final_w * final_h > args.max_pixels and (hires > 1.0 or lanczos > 1.0):
        if lanczos > 1.0:
            lanczos = round(lanczos - 0.1, 2)
        elif hires > 1.0:
            hires = round(hires - 0.1, 2)
        else:
            break
        final_w, final_h = width, height
        if hires > 1.0:
            final_w, final_h = int(width * hires) // 8 * 8, int(height * hires) // 8 * 8
        if lanczos > 1.0:
            final_w, final_h = int(final_w * lanczos) // 8 * 8, int(final_h * lanczos) // 8 * 8
    if final_w * final_h > args.max_pixels:
        log(f"[WARN] 最终 {final_w}x{final_h} 仍超 --max-pixels {int(args.max_pixels)}，"
            f"建议改小 --size 或把超分放到本地做")
    else:
        log(f"最终尺寸 {final_w}x{final_h}  (hires={hires or 'off'} lanczos={lanczos or 'off'})")

    # ---- 负向 ----
    if args.negative is not None:
        negative = args.negative
    else:
        parts = [BASE_NEG]
        if not args.safe:
            if args.unlock:
                parts.append(UNLOCK_NEG)
            if args.undress:
                parts.append(UNDRESS_NEG)
        negative = ", ".join(parts)

    total = len(prompts) * len(seeds)
    plan = {
        "base": args.base, "lora": args.weight or args.lora, "lora_scale": args.lora_scale,
        "size": f"{width}x{height}", "final": f"{final_w}x{final_h}",
        "steps": args.steps, "cfg": cfg, "sampler": args.sampler, "vpred": args.vpred,
        "hires": hires, "hires_denoise": args.hires_denoise, "lanczos": lanczos,
        "seeds": seeds, "prompts": len(prompts), "images": total,
        "unlock": args.unlock, "undress": args.undress, "rating": args.rating,
        "watermark": args.watermark, "negative": negative,
    }
    log(f"计划：{len(prompts)} prompt × {len(seeds)} seed = {total} 张")
    if args.dry_run:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0

    # ---- 加载 ----
    import torch

    device = "cpu" if args.cpu else ("cuda" if torch.cuda.is_available() else "cpu")
    dtype = torch.float16 if device == "cuda" else torch.float32
    base = Path(args.base).expanduser().resolve()
    ckpt = pick_ckpt(base)
    arch = guess_arch(ckpt, base, args.arch)
    log(f"底模 {ckpt.name} arch={arch} device={device}")

    t0 = time.time()
    pipe = load_pipeline(ckpt, arch, device, dtype, args.watermark, args.lowvram)
    pipe.scheduler = build_scheduler(pipe, args.sampler, args.vpred)
    log(f"pipeline 就绪 {time.time() - t0:.1f}s  scheduler={type(pipe.scheduler).__name__}")
    attach_lora(pipe, args.lora, args.weight, args.lora_scale)

    i2i = None
    if hires > 1.0:
        from diffusers import AutoPipelineForImage2Image
        i2i = AutoPipelineForImage2Image.from_pipe(pipe)
        i2i.scheduler = pipe.scheduler

    from PIL import Image, PngImagePlugin

    manifest = {"plan": plan, "files": [], "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    done = 0
    t_all = time.time()

    for pi, raw_prompt in enumerate(prompts):
        prompt = raw_prompt
        if args.rating != "none":
            prompt = f"rating: {args.rating}, " + prompt
        slug = slugify(raw_prompt)
        batch_images = []

        for si, seed in enumerate(seeds):
            real_seed = seed if seed >= 0 else int(torch.randint(0, 2 ** 31 - 1, (1,)).item())
            gen = torch.Generator(device="cpu").manual_seed(real_seed)
            t1 = time.time()
            image = pipe(
                prompt=prompt,
                negative_prompt=negative,
                width=width,
                height=height,
                num_inference_steps=args.steps,
                guidance_scale=cfg,
                generator=gen,
            ).images[0]

            if i2i is not None:
                w2, h2 = int(width * hires) // 8 * 8, int(height * hires) // 8 * 8
                up = image.resize((w2, h2), resample=Image.BICUBIC)
                gen2 = torch.Generator(device="cpu").manual_seed(real_seed + 1)
                image = i2i(
                    prompt=prompt,
                    negative_prompt=negative,
                    image=up,
                    strength=args.hires_denoise,
                    num_inference_steps=args.steps,
                    guidance_scale=cfg,
                    generator=gen2,
                ).images[0]

            if lanczos > 1.0:
                w3, h3 = int(image.width * lanczos) // 8 * 8, int(image.height * lanczos) // 8 * 8
                image = image.resize((w3, h3), resample=Image.LANCZOS)

            meta = {
                "prompt": prompt, "negative": negative, "seed": real_seed,
                "steps": args.steps, "cfg": cfg, "size": f"{image.width}x{image.height}",
                "sampler": type(pipe.scheduler).__name__, "vpred": args.vpred,
                "lora": args.weight or "", "lora_scale": args.lora_scale,
                "base": ckpt.name, "hires": hires, "hires_denoise": args.hires_denoise,
                "lanczos": lanczos, "unlock": args.unlock, "undress": args.undress,
                "rating": args.rating,
            }
            info = PngImagePlugin.PngInfo()
            for k, v in meta.items():
                info.add_text(k, str(v))

            fname = f"{pi:02d}_{slug}_s{real_seed}.png"
            image.save(outdir / fname, pnginfo=info)
            batch_images.append(image)
            done += 1
            manifest["files"].append({"file": fname, **meta})
            log(f"[{done}/{total}] {fname}  {image.width}x{image.height}  "
                f"{time.time() - t1:.1f}s")

        if args.grid and len(batch_images) > 1:
            grid = make_grid(batch_images)
            gname = f"grid_{pi:02d}_{slug}.png"
            grid.save(outdir / gname)
            log(f"网格 {gname}  {grid.width}x{grid.height}")

    manifest["elapsed_s"] = round(time.time() - t_all, 1)
    manifest["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (outdir / "_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    log(f"完成 {done} 张，用时 {manifest['elapsed_s']}s -> {outdir.resolve()}")
    if device == "cuda":
        log(f"显存峰值 {torch.cuda.max_memory_allocated() / 1024 ** 3:.2f} GB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
