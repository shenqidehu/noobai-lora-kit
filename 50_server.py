#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
50_server.py —— 跑在 AI Studio 算力机上的常驻 HTTP API（纯标准库，零额外依赖）

为什么要有它：40_generate.py 每次都从磁盘加载 6.5GB 底模，一次 40~90 秒。
这个服务把 pipeline 常驻在显存里，出图只算采样那几秒，DSH 插件直接打 HTTP。

启动（在 AI Studio 终端里）：

  cd /home/aistudio/work/sd && source ./env.sh

  # 真跑
  python 50_server.py --base models/noob --lora-dir output \
      --weight mystyle.safetensors --port 7860 --token mytoken

  # 不加载模型、只验证链路（本机也能跑）
  python 50_server.py --mock --port 7860 --token mytoken

接口（除 /v1/health 外都要带 X-API-Token 或 ?token=）：

  GET  /v1/health                      GPU / 模型 / 当前 LoRA
  GET  /v1/loras                       output/ 下的 safetensors
  POST /v1/lora/load       {name}      切换 LoRA（不重载底模）
  POST /v1/generate        {...}       出图，返回 base64 或直接落盘
  GET  /v1/files                       已落盘的 png 列表
  GET  /v1/file?name=      取回 png
  POST /v1/prompts         {text}      写 prompts.txt
  POST /v1/train/start     {...}       后台起 20_train_lora.sh
  GET  /v1/train/status                训练进度 + 日志尾部

公网访问：AI Studio 的算力机端口默认不出网，用 cloudflared / ngrok 打隧道，
把生成的 https 地址填进 DSH 插件的「云端」页签：

  cloudflared tunnel --url http://127.0.0.1:7860
"""

from __future__ import annotations

import argparse
import base64
import importlib.util
import io
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
STATE = {
    "pipe": None,
    "i2i": None,
    "ckpt": None,
    "arch": None,
    "lora": None,
    "lora_scale": 0.8,
    "lock": threading.Lock(),
    "train": {"proc": None, "log": "", "name": "", "mode": "", "started": 0.0},
    "config": {},
}


# -----------------------------------------------------------------------------
# 复用 40_generate.py 里的加载逻辑（文件名数字开头，只能用 importlib）
# -----------------------------------------------------------------------------
def load_gen_module():
    path = HERE / "40_generate.py"
    if not path.is_file():
        raise RuntimeError(f"缺少 {path}")
    spec = importlib.util.spec_from_file_location("gen40", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


GEN = None


def gen_mod():
    global GEN
    if GEN is None:
        GEN = load_gen_module()
    return GEN


def log(msg: str) -> None:
    print(f"[50_server {time.strftime('%H:%M:%S')}] {msg}", flush=True)


# -----------------------------------------------------------------------------
# pipeline 管理
# -----------------------------------------------------------------------------
def ensure_pipe(cfg) -> None:
    if STATE["pipe"] is not None:
        return
    import torch
    g = gen_mod()
    base = Path(cfg["base"]).expanduser()
    ckpt = g.pick_ckpt(base) if base.exists() else Path(cfg["base"])
    arch = g.guess_arch(ckpt, base, "auto")
    device = "cpu" if cfg["cpu"] else ("cuda" if torch.cuda.is_available() else "cpu")
    dtype = torch.float16 if device == "cuda" else torch.float32
    log(f"加载底模 {ckpt.name} arch={arch} device={device}")
    t0 = time.time()
    pipe = g.load_pipeline(ckpt, arch, device, dtype, cfg["watermark"], cfg["lowvram"])
    pipe.scheduler = g.build_scheduler(pipe, cfg["sampler"], cfg["vpred"])
    STATE["pipe"] = pipe
    STATE["ckpt"] = ckpt
    STATE["arch"] = arch
    STATE["device"] = device
    log(f"就绪 {time.time() - t0:.1f}s  scheduler={type(pipe.scheduler).__name__}")
    if cfg.get("weight"):
        load_lora(cfg["lora_dir"], cfg["weight"], cfg.get("lora_scale", 0.8))


def load_lora(lora_dir: str, name: str, scale: float) -> str:
    pipe = STATE["pipe"]
    if pipe is None:
        raise RuntimeError("pipeline 还没加载")
    g = gen_mod()
    target = Path(lora_dir) / name
    if not target.is_file():
        raise FileNotFoundError(f"{target} 不存在")
    try:
        pipe.unload_lora_weights()
    except Exception:
        pass
    pipe.load_lora_weights(str(Path(lora_dir)), weight_name=name, adapter_name="lora")
    pipe.set_adapters(["lora"], adapter_weights=[scale])
    STATE["lora"] = name
    STATE["lora_scale"] = scale
    log(f"LoRA {name} scale={scale}")
    return name


def negative_for(payload) -> str:
    g = gen_mod()
    if payload.get("negative") is not None:
        return str(payload["negative"])
    parts = [g.BASE_NEG]
    if not payload.get("safe"):
        if payload.get("unlock"):
            parts.append(g.UNLOCK_NEG)
        if payload.get("undress"):
            parts.append(g.UNDRESS_NEG)
    return ", ".join(parts)


def parse_seeds(value) -> list[int]:
    if isinstance(value, list):
        return [int(v) for v in value] or [1]
    out = []
    for part in str(value or "1").split(","):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(-?\d+)\s*-\s*(-?\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            step = 1 if b >= a else -1
            out.extend(range(a, b + step, step))
        else:
            out.append(int(part))
    return out or [1]


def mock_image(prompt: str, w: int, h: int, seed: int):
    """--mock 用：不加载模型也能验证整条链路。"""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (w, h), (18, 20, 28))
    d = ImageDraw.Draw(img)
    for y in range(h):
        k = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=(int(20 + 90 * k), int(24 + 60 * k), int(60 + 140 * (1 - k))))
    text = f"MOCK  seed={seed}  {w}x{h}\n\n{prompt[:120]}"
    d.multiline_text((24, 40), text, fill=(240, 244, 255), spacing=8)
    return img


# -----------------------------------------------------------------------------
# HTTP
# -----------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "sdxl-kit/0.1"
    protocol_version = "HTTP/1.1"

    # ---- 基础 ----
    def log_message(self, fmt, *args):  # 安静一点
        if os.environ.get("SDXL_VERBOSE"):
            log("%s - %s" % (self.address_string(), fmt % args))

    def _send(self, code: int, body: bytes, ctype: str, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, code: int, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def fail(self, code: int, msg: str, detail: str = ""):
        self.json(code, {"ok": False, "error": msg, "detail": detail})

    def body_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def authed(self) -> bool:
        cfg = STATE["config"]
        token = cfg.get("token") or ""
        if not token:
            return True
        got = self.headers.get("X-API-Token") or ""
        if not got:
            qs = parse_qs(urlparse(self.path).query)
            got = (qs.get("token") or [""])[0]
        return secrets.compare_digest(str(got), str(token))

    # ---- 路由 ----
    def do_OPTIONS(self):
        self._send(204, b"", "text/plain")

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"
        if path == "/v1/health":
            self.handle_health()
            return
        if not self.authed():
            self.fail(401, "token 不对")
            return
        try:
            if path == "/v1/loras":
                self.handle_loras()
            elif path == "/v1/files":
                self.handle_files()
            elif path == "/v1/file":
                self.handle_file(url)
            elif path == "/v1/train/status":
                self.handle_train_status()
            elif path == "/":
                self.json(200, {"ok": True, "service": "sdxl-kit", "endpoints": [
                    "/v1/health", "/v1/loras", "/v1/lora/load", "/v1/generate",
                    "/v1/files", "/v1/file", "/v1/prompts", "/v1/train/start", "/v1/train/status"]})
            else:
                self.fail(404, f"没有 {path}")
        except Exception as exc:  # noqa: BLE001
            self.fail(500, str(exc), traceback.format_exc()[-1200:])

    def do_POST(self):
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"
        if not self.authed():
            self.fail(401, "token 不对")
            return
        try:
            if path == "/v1/generate":
                self.handle_generate()
            elif path == "/v1/lora/load":
                self.handle_lora_load()
            elif path == "/v1/prompts":
                self.handle_prompts()
            elif path == "/v1/train/start":
                self.handle_train_start()
            else:
                self.fail(404, f"没有 {path}")
        except Exception as exc:  # noqa: BLE001
            self.fail(500, str(exc), traceback.format_exc()[-1200:])

    # ---- 具体接口 ----
    def handle_health(self):
        cfg = STATE["config"]
        info = {
            "ok": True,
            "mock": bool(cfg.get("mock")),
            "loaded": STATE["pipe"] is not None,
            "model": str(STATE["ckpt"]) if STATE["ckpt"] else cfg.get("base"),
            "arch": STATE["arch"],
            "lora": STATE["lora"],
            "lora_scale": STATE["lora_scale"],
            "device": STATE.get("device"),
            "train_running": bool(STATE["train"]["proc"] and STATE["train"]["proc"].poll() is None),
            "uptime_s": round(time.time() - cfg.get("started", time.time()), 1),
        }
        if not cfg.get("mock"):
            try:
                import torch
                info["cuda"] = torch.cuda.is_available()
                if info["cuda"]:
                    info["gpu"] = torch.cuda.get_device_name(0)
                    info["vram_gb"] = round(torch.cuda.get_device_properties(0).total_memory / 1024 ** 3, 1)
                    info["vram_used_gb"] = round(torch.cuda.memory_allocated() / 1024 ** 3, 2)
            except Exception as exc:  # noqa: BLE001
                info["torch_error"] = str(exc)[:200]
        self.json(200, info)

    def handle_loras(self):
        cfg = STATE["config"]
        d = Path(cfg.get("lora_dir") or "output")
        items = []
        if d.is_dir():
            for p in sorted(d.glob("*.safetensors")):
                items.append({"name": p.name, "size": p.stat().st_size,
                              "mtime": int(p.stat().st_mtime)})
        self.json(200, {"ok": True, "dir": str(d), "current": STATE["lora"], "items": items})

    def handle_lora_load(self):
        body = self.body_json()
        name = str(body.get("name") or "")
        scale = float(body.get("scale") or STATE["lora_scale"])
        if not name:
            self.fail(400, "缺 name")
            return
        cfg = STATE["config"]
        if STATE["pipe"] is None and not cfg.get("mock"):
            ensure_pipe(cfg)
        if cfg.get("mock"):
            STATE["lora"] = name
            STATE["lora_scale"] = scale
            self.json(200, {"ok": True, "mock": True, "lora": name, "scale": scale})
            return
        load_lora(cfg["lora_dir"], name, scale)
        self.json(200, {"ok": True, "lora": name, "scale": scale})

    def handle_generate(self):
        cfg = STATE["config"]
        body = self.body_json()
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            self.fail(400, "缺 prompt")
            return
        rating = str(body.get("rating") or "none")
        if rating != "none":
            prompt = f"rating: {rating}, " + prompt

        size = str(body.get("size") or "832x1216")
        try:
            w, h = [int(v) // 8 * 8 for v in size.lower().replace("*", "x").split("x")]
        except Exception:
            self.fail(400, f"size 格式不对：{size}")
            return

        steps = int(body.get("steps") or 32)
        cfg_scale = float(body.get("cfg") or (4.5 if cfg.get("vpred") else 6.0))
        seeds = parse_seeds(body.get("seeds"))
        hires = float(body.get("hires") or 0)
        hires_denoise = float(body.get("hires_denoise") or 0.4)
        scale = float(body.get("lora_scale") or STATE["lora_scale"])
        want_b64 = bool(body.get("b64"))
        negative = negative_for(body)

        if cfg.get("mock"):
            images = []
            for seed in seeds:
                im = mock_image(prompt, w, h, seed)
                images.append(self._finish_image(im, seed, prompt, negative, cfg_scale,
                                                 steps, scale, want_b64))
            self.json(200, {"ok": True, "mock": True, "images": images,
                            "negative": negative})
            return

        with STATE["lock"]:
            ensure_pipe(cfg)
            pipe = STATE["pipe"]
            if body.get("weight") and body["weight"] != STATE["lora"]:
                load_lora(cfg["lora_dir"], str(body["weight"]), scale)
            elif scale != STATE["lora_scale"] and STATE["lora"]:
                pipe.set_adapters(["lora"], adapter_weights=[scale])
                STATE["lora_scale"] = scale

            import torch
            i2i = None
            if hires > 1.0:
                from diffusers import AutoPipelineForImage2Image
                i2i = AutoPipelineForImage2Image.from_pipe(pipe)
                i2i.scheduler = pipe.scheduler

            t0 = time.time()
            out = []
            for seed in seeds:
                real = seed if seed >= 0 else int(torch.randint(0, 2 ** 31 - 1, (1,)).item())
                gen = torch.Generator(device="cpu").manual_seed(real)
                image = pipe(prompt=prompt, negative_prompt=negative, width=w, height=h,
                             num_inference_steps=steps, guidance_scale=cfg_scale,
                             generator=gen).images[0]
                if i2i is not None:
                    w2, h2 = int(w * hires) // 8 * 8, int(h * hires) // 8 * 8
                    up = image.resize((w2, h2), resample=3)
                    g2 = torch.Generator(device="cpu").manual_seed(real + 1)
                    image = i2i(prompt=prompt, negative_prompt=negative, image=up,
                                strength=hires_denoise, num_inference_steps=steps,
                                guidance_scale=cfg_scale, generator=g2).images[0]
                out.append(self._finish_image(image, real, prompt, negative, cfg_scale,
                                              steps, scale, want_b64))
            self.json(200, {
                "ok": True, "images": out, "negative": negative,
                "elapsed_s": round(time.time() - t0, 1),
                "scheduler": type(pipe.scheduler).__name__,
            })

    def _finish_image(self, image, seed, prompt, negative, cfg_scale, steps, scale, want_b64):
        cfg = STATE["config"]
        outdir = Path(cfg.get("outdir") or "out")
        outdir.mkdir(parents=True, exist_ok=True)
        name = f"api_{int(time.time())}_{seed}.png"
        path = outdir / name
        try:
            from PIL import PngImagePlugin
            info = PngImagePlugin.PngInfo()
            for k, v in {
                "prompt": prompt, "negative": negative, "seed": seed, "steps": steps,
                "cfg": cfg_scale, "lora": STATE["lora"] or "", "lora_scale": scale,
                "size": f"{image.width}x{image.height}",
            }.items():
                info.add_text(k, str(v))
            image.save(path, pnginfo=info)
        except Exception:
            image.save(path)
        item = {
            "seed": seed, "w": image.width, "h": image.height,
            "file": str(path), "name": name,
            "url": f"/v1/file?name={name}",
        }
        if want_b64:
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            item["b64"] = base64.b64encode(buf.getvalue()).decode("ascii")
        return item

    def handle_files(self):
        cfg = STATE["config"]
        outdir = Path(cfg.get("outdir") or "out")
        items = []
        if outdir.is_dir():
            for p in sorted(outdir.glob("*.png"), key=lambda x: -x.stat().st_mtime)[:200]:
                items.append({"name": p.name, "size": p.stat().st_size,
                              "mtime": int(p.stat().st_mtime)})
        self.json(200, {"ok": True, "dir": str(outdir), "items": items})

    def handle_file(self, url):
        cfg = STATE["config"]
        qs = parse_qs(url.query)
        name = (qs.get("name") or [""])[0]
        if not name or "/" in name or "\\" in name or ".." in name:
            self.fail(400, "name 不合法")
            return
        path = Path(cfg.get("outdir") or "out") / name
        if not path.is_file():
            self.fail(404, f"{name} 不存在")
            return
        self._send(200, path.read_bytes(), "image/png")

    def handle_prompts(self):
        body = self.body_json()
        text = str(body.get("text") or "")
        if not text.strip():
            self.fail(400, "text 为空")
            return
        path = HERE / str(body.get("relPath") or "prompts.txt")
        path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        self.json(200, {"ok": True, "file": str(path),
                        "lines": len([l for l in text.splitlines() if l.strip()])})

    def handle_train_start(self):
        body = self.body_json()
        t = STATE["train"]
        if t["proc"] and t["proc"].poll() is None:
            self.fail(409, "已有训练在跑", t["log"][-800:])
            return
        mode = str(body.get("mode") or "noob")
        name = str(body.get("name") or "mystyle")
        env = dict(os.environ)
        for k, v in {
            "EPOCHS": body.get("epochs"), "REPEAT": body.get("repeat"),
            "DIM": body.get("dim"), "ALPHA": body.get("alpha"),
            "BATCH": body.get("batch"), "RESO": body.get("reso"),
            "FLIP": 1 if body.get("flip") else 0,
            "SHUFFLE": 1 if body.get("shuffle", True) else 0,
            "TE": 1 if body.get("train_te") else 0,
            "MIN_SNR": body.get("min_snr"), "NOISE": body.get("noise"),
            "MAX_STEPS": body.get("max_steps"),
        }.items():
            if v is not None:
                env[str(k)] = str(v)
        cmd = ["bash", str(HERE / "20_train_lora.sh"), mode, name]
        t["log"] = ""
        t["name"] = name
        t["mode"] = mode
        t["started"] = time.time()
        proc = subprocess.Popen(cmd, cwd=str(HERE), env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1)
        t["proc"] = proc

        def pump():
            for line in proc.stdout:
                t["log"] += line
                if len(t["log"]) > 400_000:
                    t["log"] = t["log"][-400_000:]
            proc.wait()
            t["log"] += f"\n[exit {proc.returncode}]\n"

        threading.Thread(target=pump, daemon=True).start()
        self.json(202, {"ok": True, "mode": mode, "name": name,
                        "pid": proc.pid, "cmd": " ".join(cmd)})

    def handle_train_status(self):
        t = STATE["train"]
        running = bool(t["proc"] and t["proc"].poll() is None)
        self.json(200, {
            "ok": True, "running": running, "name": t["name"], "mode": t["mode"],
            "started": t["started"], "elapsed_s": round(time.time() - t["started"], 1) if t["started"] else 0,
            "code": None if running else (t["proc"].poll() if t["proc"] else None),
            "log": t["log"][-8000:],
        })


# -----------------------------------------------------------------------------
# main
# -----------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AI Studio 端 SDXL LoRA HTTP API")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--token", default=os.environ.get("API_TOKEN", ""),
                    help="空则自动生成并打印")
    ap.add_argument("--base", default=os.environ.get("SDXL_BASE")
                    or os.path.join(os.environ.get("MODEL_ROOT", "models"), "noob"))
    ap.add_argument("--lora-dir", default="output")
    ap.add_argument("--weight", default="")
    ap.add_argument("--lora-scale", type=float, default=0.8)
    ap.add_argument("--outdir", default="out")
    ap.add_argument("--sampler", default="auto")
    ap.add_argument("--vpred", action="store_true")
    ap.add_argument("--lowvram", action="store_true")
    ap.add_argument("--watermark", action="store_true")
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--mock", action="store_true", help="不加载模型，返回占位图（验证链路用）")
    ap.add_argument("--preload", action="store_true", help="启动即加载底模，第一张图更快")
    args = ap.parse_args(argv)

    token = args.token or secrets.token_urlsafe(12)
    STATE["config"] = {
        "base": args.base, "lora_dir": args.lora_dir, "weight": args.weight,
        "lora_scale": args.lora_scale, "outdir": args.outdir, "sampler": args.sampler,
        "vpred": args.vpred, "lowvram": args.lowvram, "watermark": args.watermark,
        "cpu": args.cpu, "mock": args.mock, "token": token, "started": time.time(),
    }
    STATE["lora_scale"] = args.lora_scale

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    srv.daemon_threads = True
    print("=" * 62)
    print(f" SDXL LoRA API  http://{args.host}:{args.port}")
    print(f" token          {token}")
    print(f" mock           {'yes（不加载模型）' if args.mock else 'no'}")
    print(f" base           {args.base}")
    print(f" lora-dir       {args.lora_dir}")
    print("=" * 62)
    print(" 公网访问： cloudflared tunnel --url http://127.0.0.1:%d" % args.port)
    print(" 健康检查： curl -H 'X-API-Token: %s' http://127.0.0.1:%d/v1/health" % (token, args.port))
    print()

    if args.preload and not args.mock:
        try:
            ensure_pipe(STATE["config"])
        except Exception as exc:  # noqa: BLE001
            log(f"预加载失败（首次请求会重试）：{exc}")

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log("收到 Ctrl-C，退出")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
