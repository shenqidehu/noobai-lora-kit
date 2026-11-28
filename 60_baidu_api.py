#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
60_baidu_api.py —— 百度云端文生图 API 客户端（纯标准库）

三种 provider：

  qianfan-v2    千帆 v2 图像生成（OpenAI 兼容，Bearer API Key）
                POST {base}/v2/images/generations
                body {"model","prompt","n","size","response_format":"b64_json"}

  ernievilg-v1  文心一格老接口（AK/SK 换 access_token）
                /oauth/2.0/token → /rpc/2.0/ernievilg/v1/txt2img → getImg 轮询

  custom        任意兼容接口：自己给 URL、Header、body 模板（用 {prompt} {size} 占位）

CLI：

  # 千帆
  python 60_baidu_api.py --provider qianfan-v2 \
      --key "$QIANFAN_API_KEY" --model "Stable-Diffusion-XL" \
      --prompt "1girl, solo, cherry blossoms, masterpiece" --size 1024x1024 --out q.png

  # 文心一格
  python 60_baidu_api.py --provider ernievilg-v1 \
      --ak "$BAIDU_AK" --sk "$BAIDU_SK" \
      --prompt "一只在樱花树下的猫，水彩" --out w.png

  # 自定义（比如你自己在 AI Studio 起的 50_server.py）
  python 60_baidu_api.py --provider custom \
      --url http://127.0.0.1:7860/v1/generate \
      --header "X-API-Token: mytoken" \
      --body '{"prompt":"{prompt}","size":"{size}","seeds":"1","b64":true}' \
      --prompt "mystyle, 1girl" --out c.png

被 50_server.py / DSH 插件复用时的入口：
  from importlib import import_module
  mod = import_module("60_baidu_api")  # 需先把目录加进 sys.path 或用 importlib 按文件加载
  mod.generate(provider=..., prompt=..., ...) -> {"ok":True,"images":[{"b64":...}]}
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

DEFAULTS = {
    "qianfan-v2": "https://qianfan.baidubce.com",
    "ernievilg-v1": "https://aip.baidubce.com",
}
UA = "dsh-sdxl-kit/0.1 (+python-urllib)"


class ApiError(RuntimeError):
    pass


def log(msg: str) -> None:
    print(f"[60_baidu_api] {msg}", flush=True)


def http_json(url: str, method: str = "GET", body=None, headers=None, timeout: int = 120):
    data = None
    hdrs = {"User-Agent": UA, "Accept": "application/json"}
    hdrs.update(headers or {})
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                return {"_raw": raw.decode("utf-8", "ignore")}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:800]
        raise ApiError(f"HTTP {exc.code} {url}\n{detail}") from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"网络错误 {url}: {exc.reason}") from exc


def http_bytes(url: str, headers=None, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _find_images(payload) -> list[dict]:
    """从各种形状的响应里挖出 b64 / url。"""
    found: list[dict] = []

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                lk = k.lower()
                if lk in ("b64_json", "b64", "image_base64", "imagebase64") and isinstance(v, str) and len(v) > 200:
                    found.append({"b64": v})
                elif lk in ("url", "image_url", "imgurl", "img_url") and isinstance(v, str) and v.startswith("http"):
                    found.append({"url": v})
                else:
                    walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    # 去重
    seen, out = set(), []
    for item in found:
        key = item.get("b64", "")[:64] or item.get("url", "")
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _save(items: list[dict], out: Path, timeout: int = 120) -> list[dict]:
    out.parent.mkdir(parents=True, exist_ok=True)
    saved = []
    for i, item in enumerate(items):
        data = None
        if item.get("b64"):
            data = base64.b64decode(item["b64"])
        elif item.get("url"):
            data = http_bytes(item["url"], timeout=timeout)
        if not data:
            continue
        target = out if len(items) == 1 else out.with_name(f"{out.stem}_{i}{out.suffix or '.png'}")
        target.write_bytes(data)
        saved.append({"file": str(target), "bytes": len(data), "b64": item.get("b64", "")})
    return saved


# -----------------------------------------------------------------------------
# provider 实现
# -----------------------------------------------------------------------------
def gen_qianfan_v2(prompt: str, *, base: str, key: str, model: str, size: str,
                   n: int = 1, negative: str = "", timeout: int = 180) -> dict:
    if not key:
        raise ApiError("缺 API Key（千帆控制台 → 应用接入 → API Key）")
    url = (base or DEFAULTS["qianfan-v2"]).rstrip("/") + "/v2/images/generations"
    w, h = (size.lower().replace("*", "x").split("x") + ["1024", "1024"])[:2]
    body = {
        "model": model or "Stable-Diffusion-XL",
        "prompt": prompt,
        "n": int(n),
        "size": f"{int(w)}x{int(h)}",
        "response_format": "b64_json",
    }
    if negative:
        body["negative_prompt"] = negative
    payload = http_json(url, "POST", body, {"Authorization": f"Bearer {key}"}, timeout)
    items = _find_images(payload)
    if not items:
        raise ApiError("响应里没找到图片：" + json.dumps(payload, ensure_ascii=False)[:600])
    return {"ok": True, "provider": "qianfan-v2", "images": items, "raw_keys": list(payload)[:8]}


def baidu_access_token(ak: str, sk: str, timeout: int = 30) -> str:
    qs = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": ak,
        "client_secret": sk,
    })
    payload = http_json(f"https://aip.baidubce.com/oauth/2.0/token?{qs}", timeout=timeout)
    token = payload.get("access_token")
    if not token:
        raise ApiError("换 access_token 失败：" + json.dumps(payload, ensure_ascii=False)[:400])
    return token


def gen_ernievilg_v1(prompt: str, *, ak: str, sk: str, token: str = "",
                     base: str = "", size: str = "1024x1024", n: int = 1,
                     style: str = "", timeout: int = 300, poll: float = 3.0) -> dict:
    base = (base or DEFAULTS["ernievilg-v1"]).rstrip("/")
    if not token:
        if not (ak and sk):
            raise ApiError("缺 AK/SK（百度智能云 → 访问控制 → 应用 → API Key/Secret Key）")
        token = baidu_access_token(ak, sk)
    w, h = (size.lower().replace("*", "x").split("x") + ["1024", "1024"])[:2]
    submit = {
        "text": prompt,
        "width": int(w),
        "height": int(h),
        "image_num": int(n),
        "resolution": f"{int(w)}*{int(h)}",
    }
    if style:
        submit["style"] = style
    r = http_json(f"{base}/rpc/2.0/ernievilg/v1/txt2img?access_token={token}",
                  "POST", submit, timeout=60)
    task_id = None
    for key in ("taskId", "task_id", "id"):
        node = r.get("data") if isinstance(r.get("data"), dict) else r
        if isinstance(node, dict) and node.get(key):
            task_id = node[key]
            break
    if not task_id:
        raise ApiError("提交任务没拿到 taskId：" + json.dumps(r, ensure_ascii=False)[:600])

    log(f"任务 {task_id} 已提交，开始轮询")
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        time.sleep(poll)
        q = http_json(f"{base}/rpc/2.0/ernievilg/v1/getImg?access_token={token}",
                      "POST", {"taskId": task_id}, timeout=60)
        node = q.get("data") if isinstance(q.get("data"), dict) else q
        status = str(node.get("status", "")) if isinstance(node, dict) else ""
        last = q
        if status in ("1", "2", "success", "SUCCESS", "finished"):
            items = _find_images(node)
            if items:
                return {"ok": True, "provider": "ernievilg-v1", "task_id": task_id, "images": items}
        if status in ("3", "4", "failed", "FAILED", "error"):
            raise ApiError("任务失败：" + json.dumps(q, ensure_ascii=False)[:600])
    raise ApiError("轮询超时：" + json.dumps(last or {}, ensure_ascii=False)[:400])


def gen_custom(prompt: str, *, url: str, headers: dict | None = None, body_tpl: str = "",
               size: str = "1024x1024", n: int = 1, negative: str = "",
               timeout: int = 300, token: str = "") -> dict:
    if not url:
        raise ApiError("缺 url")
    hdrs = dict(headers or {})
    if token and not any(k.lower() == "authorization" for k in hdrs):
        hdrs["X-API-Token"] = token
    if body_tpl:
        rendered = (body_tpl.replace("{prompt}", json.dumps(prompt, ensure_ascii=False)[1:-1])
                            .replace("{size}", size)
                            .replace("{negative}", json.dumps(negative, ensure_ascii=False)[1:-1])
                            .replace("{n}", str(n)))
        try:
            body = json.loads(rendered)
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"body 模板不是合法 JSON：{exc}\n{rendered[:400]}") from exc
    else:
        body = {"prompt": prompt, "size": size, "n": int(n), "b64": True}
        if negative:
            body["negative"] = negative
    payload = http_json(url, "POST", body, hdrs, timeout)
    items = _find_images(payload)
    if not items:
        raise ApiError("响应里没找到图片：" + json.dumps(payload, ensure_ascii=False)[:600])
    return {"ok": True, "provider": "custom", "images": items}


# -----------------------------------------------------------------------------
# 统一入口
# -----------------------------------------------------------------------------
def generate(*, provider: str, prompt: str, size: str = "1024x1024", n: int = 1,
             negative: str = "", out: str | None = None, **kw) -> dict:
    provider = (provider or "qianfan-v2").lower()
    if provider in ("qianfan", "qianfan-v2", "qianfan_v2"):
        res = gen_qianfan_v2(prompt, base=kw.get("base", ""), key=kw.get("key", ""),
                             model=kw.get("model", ""), size=size, n=n,
                             negative=negative, timeout=int(kw.get("timeout") or 180))
    elif provider in ("ernievilg", "ernievilg-v1", "wenxin", "yige"):
        res = gen_ernievilg_v1(prompt, ak=kw.get("ak", ""), sk=kw.get("sk", ""),
                               token=kw.get("token", ""), base=kw.get("base", ""),
                               size=size, n=n, style=kw.get("style", ""),
                               timeout=int(kw.get("timeout") or 300))
    elif provider in ("custom", "http"):
        headers = kw.get("headers") or {}
        if isinstance(headers, str):
            headers = dict(
                (line.split(":", 1)[0].strip(), line.split(":", 1)[1].strip())
                for line in headers.splitlines() if ":" in line
            )
        res = gen_custom(prompt, url=kw.get("url", ""), headers=headers,
                         body_tpl=kw.get("body") or "", size=size, n=n,
                         negative=negative, token=kw.get("token", ""),
                         timeout=int(kw.get("timeout") or 300))
    else:
        raise ApiError(f"未知 provider：{provider}（qianfan-v2 / ernievilg-v1 / custom）")

    if out:
        saved = _save(res["images"], Path(out))
        res["saved"] = saved
        for s in saved:
            s.pop("b64", None)  # CLI 输出别刷屏
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="百度云端文生图 API 客户端")
    ap.add_argument("--provider", default="qianfan-v2",
                    choices=["qianfan-v2", "ernievilg-v1", "custom"])
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--negative", default="")
    ap.add_argument("--size", default="1024x1024")
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--out", default="", help="保存路径；留空只打印 base64 长度")
    ap.add_argument("--base", default="", help="覆盖默认 base URL")
    ap.add_argument("--timeout", type=int, default=300)
    # 千帆
    ap.add_argument("--key", default=os.environ.get("QIANFAN_API_KEY", ""))
    ap.add_argument("--model", default=os.environ.get("QIANFAN_IMAGE_MODEL", "Stable-Diffusion-XL"))
    # 文心一格
    ap.add_argument("--ak", default=os.environ.get("BAIDU_AK", ""))
    ap.add_argument("--sk", default=os.environ.get("BAIDU_SK", ""))
    ap.add_argument("--token", default=os.environ.get("BAIDU_TOKEN", ""))
    ap.add_argument("--style", default="")
    # 自定义
    ap.add_argument("--url", default="")
    ap.add_argument("--header", action="append", default=[], help='可重复："X-API-Token: xxx"')
    ap.add_argument("--body", default="", help='body 模板 JSON，支持 {prompt} {size} {negative} {n}')
    ap.add_argument("--json", action="store_true", help="打印完整 JSON")
    args = ap.parse_args(argv)

    headers = {}
    for line in args.header:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip()] = v.strip()

    try:
        res = generate(
            provider=args.provider, prompt=args.prompt, size=args.size, n=args.n,
            negative=args.negative, out=args.out or None,
            base=args.base, key=args.key, model=args.model,
            ak=args.ak, sk=args.sk, token=args.token, style=args.style,
            url=args.url, headers=headers, body=args.body, timeout=args.timeout,
        )
    except ApiError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2

    if args.json:
        slim = dict(res)
        slim["images"] = [{"b64_len": len(i.get("b64", "")), "url": i.get("url", "")}
                          for i in res.get("images", [])]
        print(json.dumps(slim, ensure_ascii=False, indent=2))
    for s in res.get("saved", []) or []:
        print(f"已保存 {s['file']}  ({s['bytes']} 字节)")
    if not args.out:
        print(f"拿到 {len(res.get('images', []))} 张图（未保存，加 --out 落盘）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
