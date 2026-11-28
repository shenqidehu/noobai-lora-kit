#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
93_parallel_download.py —— 多线程分段下载（纯标准库，算力机和本地都能跑）

为什么需要它：HF / hf-mirror 的单连接经常被限速到 1~3 MB/s，6.5GB 要下两小时。
这个脚本把文件切成 N 段并发拉，通常能跑满带宽；支持断点续传，断了重跑接着下。

  # 算力机上直接下（推荐先试这个，不用本地中转）
  python 93_parallel_download.py \
    --url "https://hf-mirror.com/Laxhar/noobai-XL-1.1/resolve/main/noobaiXLNAIXL_epsilonPred11Version.safetensors" \
    --out /home/aistudio/models/noob/noobai-xl-1.1.safetensors \
    --threads 16

  # 不知道文件名？先列目录
  python 93_parallel_download.py --list "https://hf-mirror.com/api/models/Laxhar/noobai-XL-1.1"

  # 本地（Windows）下好，再用数据集上传
  python 93_parallel_download.py --url "..." --out D:\\models\\noobai.safetensors

特性：
  - 16 段并发，每段独立 .part 文件，断点续传（重跑自动跳过已完成段）
  - 每秒刷新进度、速度、剩余时间
  - 下完自动校验总大小，可选 --sha256
  - --insecure 跳过证书校验（某些镜像环境需要）
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

UA = "Mozilla/5.0 (dsh-sdxl-kit parallel downloader)"
CHUNK = 1 << 20


def log(msg: str) -> None:
    print(msg, flush=True)


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def build_opener(insecure: bool):
    if not insecure:
        return urllib.request.build_opener()
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))


def list_files(api_url: str, opener, insecure: bool) -> int:
    url = api_url.rstrip("/")
    if not url.endswith("/tree/main"):
        url += "/tree/main"
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        log(f"列目录失败：{exc}")
        return 1
    items = data if isinstance(data, list) else data.get("siblings", [])
    for it in items:
        name = it.get("path") or it.get("rfilename") or it.get("name")
        size = it.get("size")
        if name:
            log(f"  {human(size) if size else '?':>10}  {name}")
    return 0


def probe(url: str, opener) -> tuple[int, bool, str]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
    with opener.open(req, timeout=60) as r:
        size = int(r.headers.get("Content-Length") or 0)
        ranges = (r.headers.get("Accept-Ranges") or "none").lower()
        return size, ranges != "none", r.geturl()


class Progress:
    def __init__(self, total: int):
        self.total = total
        self.done = 0
        self.lock = threading.Lock()
        self.t0 = time.time()
        self.last = self.t0
        self.last_done = 0

    def add(self, n: int) -> None:
        with self.lock:
            self.done += n

    def render(self) -> None:
        now = time.time()
        with self.lock:
            done = self.done
        if now - self.last < 1.0:
            return
        speed = (done - self.last_done) / (now - self.last)
        self.last, self.last_done = now, done
        pct = done / self.total * 100 if self.total else 0
        eta = (self.total - done) / speed if speed > 1 else 0
        bar_len = 24
        filled = int(bar_len * pct / 100)
        bar = "#" * filled + "-" * (bar_len - filled)
        print(
            f"\r  [{bar}] {pct:5.1f}%  {human(done)}/{human(self.total)}  "
            f"{human(speed)}/s  ETA {int(eta // 60)}m{int(eta % 60):02d}s   ",
            end="", flush=True,
        )


def download_part(url: str, start: int, end: int, path: Path, opener, progress: Progress,
                  stop: threading.Event) -> None:
    if path.exists() and path.stat().st_size == end - start + 1:
        progress.add(end - start + 1)
        return
    headers = {"User-Agent": UA, "Range": f"bytes={start}-{end}"}
    attempt = 0
    while attempt < 5 and not stop.is_set():
        attempt += 1
        try:
            req = urllib.request.Request(url, headers=headers)
            with opener.open(req, timeout=120) as r, open(path, "wb") as f:
                while not stop.is_set():
                    chunk = r.read(CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    progress.add(len(chunk))
            if path.stat().st_size == end - start + 1:
                return
            # 大小不对，删掉重来
            path.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001
            if attempt >= 5:
                stop.set()
                log(f"\n  分片 {path.name} 失败：{exc}")
                return
            time.sleep(min(2 ** attempt, 15))


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(8 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="多线程分段下载")
    ap.add_argument("--url", default="", help="直链（HF resolve / hf-mirror / 任意 HTTP）")
    ap.add_argument("--out", default="", help="保存路径")
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--list", default="", help="只列仓库文件，例：https://hf-mirror.com/api/models/Laxhar/noobai-XL-1.1")
    ap.add_argument("--sha256", default="", help="下载后校验")
    ap.add_argument("--insecure", action="store_true")
    ap.add_argument("--keep-parts", action="store_true")
    args = ap.parse_args(argv)

    opener = build_opener(args.insecure)

    if args.list:
        return list_files(args.list, opener, args.insecure)

    if not args.url or not args.out:
        ap.error("需要 --url 和 --out（或用 --list 看文件列表）")

    out = Path(args.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)

    log(f"目标 {out}")
    try:
        size, ranges, final_url = probe(args.url, opener)
    except Exception as exc:  # noqa: BLE001
        log(f"HEAD 失败：{exc}")
        log("提示：加 --insecure 试试；或者直接用 hf-mirror.com 替换 huggingface.co")
        return 2

    if size <= 0:
        log("服务器没返回 Content-Length，无法分段。改用单线程 stream 下载。")
        ranges = False
    log(f"大小 {human(size)}   支持 Range: {ranges}   实际地址 {final_url[:90]}")

    if out.exists() and out.stat().st_size == size:
        log("文件已存在且大小一致，跳过（要重下先删掉它）")
        return 0

    # 已经下完的部分（.partN）放同目录
    threads = max(1, min(args.threads, 32))
    if not ranges:
        threads = 1

    part_size = size // threads if size else 0
    parts = []
    for i in range(threads):
        start = i * part_size
        end = size - 1 if i == threads - 1 else (start + part_size - 1)
        parts.append((start, end, out.with_name(out.name + f".part{i:02d}")))

    progress = Progress(size)
    stop = threading.Event()
    workers = []
    t_start = time.time()
    for start, end, path in parts:
        t = threading.Thread(target=download_part,
                             args=(final_url, start, end, path, opener, progress, stop),
                             daemon=True)
        t.start()
        workers.append(t)

    while any(t.is_alive() for t in workers):
        progress.render()
        time.sleep(0.2)
        if stop.is_set():
            for t in workers:
                t.join(timeout=1)
            log("\n中断了。已下载的分片保留，重跑本命令会接着下。")
            return 3

    progress.render()
    print()

    # 合并
    log("合并分片")
    with open(out, "wb") as w:
        for _s, _e, path in parts:
            if not path.exists():
                log(f"缺分片 {path.name}，重跑本命令补齐")
                return 4
            with open(path, "rb") as r:
                shutil.copyfileobj(r, w, CHUNK)
    actual = out.stat().st_size
    if size and actual != size:
        log(f"大小不对：期望 {size}，实际 {actual}")
        return 5

    if not args.keep_parts:
        for _s, _e, path in parts:
            path.unlink(missing_ok=True)

    elapsed = time.time() - t_start
    log(f"完成 {out}  {human(actual)}  用时 {elapsed / 60:.1f} 分钟  平均 {human(actual / max(elapsed, 1))}/s")

    if args.sha256:
        log("校验 SHA256 ...")
        got = sha256_of(out)
        if got.lower() == args.sha256.lower():
            log(f"  ✅ 一致 {got}")
        else:
            log(f"  ❌ 不一致\n     期望 {args.sha256}\n     实际 {got}")
            return 6
    else:
        log(f"  SHA256 {sha256_of(out)}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
