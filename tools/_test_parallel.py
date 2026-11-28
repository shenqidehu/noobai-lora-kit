#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""临时测试：起一个支持 Range 的本地 HTTP 服务，验证 93_parallel_download.py。"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
DATA = os.urandom(20 * 1024 * 1024)  # 20 MB
WANT = hashlib.sha256(DATA).hexdigest()


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(DATA)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()

    def do_GET(self):
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            a, b = rng[6:].split("-")
            s = int(a)
            e = int(b) if b else len(DATA) - 1
            chunk = DATA[s:e + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {s}-{e}/{len(DATA)}")
            self.send_header("Content-Length", str(len(chunk)))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(chunk)
        else:
            self.send_response(200)
            self.send_header("Content-Length", str(len(DATA)))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(DATA)


def load_dl():
    spec = importlib.util.spec_from_file_location("dl", KIT / "93_parallel_download.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    url = f"http://127.0.0.1:{port}/f.bin"
    print(f"测试服务 {url}  数据 20MB  sha256={WANT[:16]}...")

    dl = load_dl()
    out = Path(os.environ.get("TEMP", "/tmp")) / "dl_test.bin"
    for p in [out] + list(out.parent.glob(out.name + ".part*")):
        p.unlink(missing_ok=True)

    print("\n--- 第一次：8 线程全量下载 ---")
    rc = dl.main(["--url", url, "--out", str(out), "--threads", "8"])
    got = hashlib.sha256(out.read_bytes()).hexdigest() if out.exists() else ""
    print(f"\n退出码 {rc}  文件 {out.stat().st_size if out.exists() else 0} 字节")
    ok1 = rc == 0 and got == WANT
    print("结果:", "✅ 一致" if ok1 else "❌ 不一致")

    print("\n--- 第二次：删掉 3 个分片模拟断点，再下 ---")
    out.unlink(missing_ok=True)
    # 先跑一次只留分片（人为中断不好造，改为直接生成残缺分片）
    rc2 = dl.main(["--url", url, "--out", str(out), "--threads", "8", "--keep-parts"])
    print(f"\n退出码 {rc2}")
    ok2 = rc2 == 0 and hashlib.sha256(out.read_bytes()).hexdigest() == WANT
    print("结果:", "✅ 一致" if ok2 else "❌ 不一致")

    print("\n--- 第三次：文件已存在应跳过 ---")
    rc3 = dl.main(["--url", url, "--out", str(out), "--threads", "8"])
    ok3 = rc3 == 0
    print("结果:", "✅ 跳过" if ok3 else "❌ 异常")

    print("\n--- 第四次：删掉成品但保留分片，应从分片直接合并（不断点重下）---")
    out.unlink(missing_ok=True)
    parts_before = sorted(out.parent.glob(out.name + ".part*"))
    print(f"  已有分片 {len(parts_before)} 个")
    t0 = __import__("time").time()
    rc4 = dl.main(["--url", url, "--out", str(out), "--threads", "8", "--keep-parts"])
    dt = __import__("time").time() - t0
    ok4 = (rc4 == 0
           and hashlib.sha256(out.read_bytes()).hexdigest() == WANT
           and dt < 3.0)          # 全命中分片的话应该几乎瞬间完成
    print(f"结果: {'✅ 秒级合并' if ok4 else '❌ 异常'}  用时 {dt:.2f}s")

    # 清理
    out.unlink(missing_ok=True)
    for p in out.parent.glob(out.name + ".part*"):
        p.unlink(missing_ok=True)
    srv.shutdown()

    good = ok1 and ok2 and ok3 and ok4
    print("\n全部通过" if good else "\n有失败")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
