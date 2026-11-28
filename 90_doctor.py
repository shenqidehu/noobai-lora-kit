#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
90_doctor.py —— GPU / 环境体检。出问题先跑它，它会告诉你是哪一层断了。

  python 90_doctor.py
  python 90_doctor.py --json          # 给插件或脚本用

五层逐级判断，断在哪层就修哪层：

  第 0 层  kernel 连没连上        → 连不上：菜单「重启内核」
  第 1 层  容器里有没有 GPU 设备   → 没有：启动环境时选错成 CPU 版了
  第 2 层  nvidia-smi 在不在      → 不在：镜像问题，用 torch 判断
  第 3 层  torch 能不能用 CUDA    → 不能：驱动/torch 版本不匹配
  第 4 层  显存够不够             → 不够：换 32G 或降参数
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

OK = "✅"
NO = "❌"
WARN = "⚠️"

SMI_PATHS = [
    "/usr/bin/nvidia-smi",
    "/usr/local/bin/nvidia-smi",
    "/usr/local/nvidia/bin/nvidia-smi",
    "/opt/nvidia/bin/nvidia-smi",
]


def sh(cmd: list[str], timeout: int = 15) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()
    except Exception as exc:  # noqa: BLE001
        return -1, f"{type(exc).__name__}: {exc}"


def main(argv=None) -> int:
    as_json = "--json" in (argv or sys.argv[1:])
    report: dict = {"layers": {}, "verdict": "", "fix": []}

    def say(text: str = "") -> None:
        if not as_json:
            print(text)

    say("=" * 66)
    say(" 环境体检 · 五层逐级判断")
    say("=" * 66)

    # ---------------- 第 0 层 ----------------
    say()
    say("第 0 层 · kernel 连上了吗")
    py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    say(f"  {OK} python {py}  ({sys.executable})")
    say(f"  {OK} 工作目录 {os.getcwd()}")
    if platform.system() == "Linux" and hasattr(os, "uname"):
        say(f"  {OK} 主机 {os.uname().nodename}")
    say("  → 能打出这几行，说明 kernel 是活的。连不上就看不到任何输出。")
    report["layers"]["kernel"] = {"python": py, "cwd": os.getcwd(), "ok": True}

    # ---------------- 第 1 层 ----------------
    say()
    say("第 1 层 · 容器里有没有 GPU 设备")
    devs = []
    try:
        devs = sorted(d for d in os.listdir("/dev") if d.startswith("nvidia"))
    except Exception:
        pass
    proc_ver = ""
    try:
        with open("/proc/driver/nvidia/version", encoding="utf-8", errors="ignore") as f:
            proc_ver = f.read().strip().splitlines()[0]
    except Exception:
        pass

    if devs:
        say(f"  {OK} /dev/nvidia*: {', '.join(devs[:8])}{' ...' if len(devs) > 8 else ''}")
    else:
        say(f"  {NO} /dev 下没有 nvidia 设备 —— 这个容器根本没分配 GPU")
    if proc_ver:
        say(f"  {OK} 驱动: {proc_ver}")
    else:
        say(f"  {WARN} 读不到 /proc/driver/nvidia/version（容器里常见，不一定有问题）")
    report["layers"]["device"] = {"devs": devs, "driver": proc_ver, "ok": bool(devs)}

    # ---------------- 第 2 层 ----------------
    say()
    say("第 2 层 · nvidia-smi")
    smi = shutil.which("nvidia-smi")
    if smi:
        say(f"  {OK} which nvidia-smi → {smi}")
    else:
        found = [p for p in SMI_PATHS if os.path.exists(p)]
        if found:
            smi = found[0]
            say(f"  {WARN} PATH 里没有，但文件在 {smi}")
        else:
            say(f"  {NO} 找不到 nvidia-smi（PATH 和常见路径都没有）")

    smi_out = ""
    if smi:
        rc, smi_out = sh([smi, "-L"])
        if rc == 0 and smi_out:
            for line in smi_out.splitlines()[:4]:
                say(f"    {line}")
        else:
            say(f"  {NO} nvidia-smi 执行失败：{smi_out[:300]}")
    report["layers"]["smi"] = {"path": smi or "", "output": smi_out[:800], "ok": bool(smi and smi_out)}

    # ---------------- 第 3 层 ----------------
    say()
    say("第 3 层 · torch 能不能用 CUDA")
    torch_ok = False
    torch_info = {}
    paddle_blocked = False
    try:
        import torch
        torch_ok = bool(torch.cuda.is_available())
        torch_info = {
            "version": torch.__version__,
            "built_cuda": torch.version.cuda,
            "cuda_available": torch_ok,
            "device_count": torch.cuda.device_count(),
        }
        say(f"  {OK} torch {torch.__version__}  (编译时 CUDA {torch.version.cuda})")
        if torch_ok:
            say(f"  {OK} cuda.is_available() = True，设备数 {torch.cuda.device_count()}")
            try:
                say(f"     GPU: {torch.cuda.get_device_name(0)}")
            except Exception:
                pass
        else:
            say(f"  {NO} cuda.is_available() = False")
            if torch.version.cuda is None:
                say("     这个 torch 是 CPU 版（编译时没带 CUDA）")
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if "PaddlePaddle" in msg or "system compatibility" in msg:
            paddle_blocked = True
            say(f"  {NO} 被平台拦截：{msg[:200]}")
            say("     这是 AI Studio Paddle 镜像的 import 拦截，跟显卡无关")
            say("     解法：建干净 venv 绕开（bash 91_venv_escape.sh）")
            torch_info = {"blocked_by_paddle": True, "message": msg[:300]}
        else:
            say(f"  {NO} import torch 失败：{type(exc).__name__}: {exc}")
            torch_info = {"error": msg[:300]}
    report["layers"]["torch"] = torch_info

    # ---------------- 第 4 层 ----------------
    say()
    say("第 4 层 · 显存")
    vram_gb = None
    if torch_ok:
        try:
            import torch
            props = torch.cuda.get_device_properties(0)
            vram_gb = round(props.total_memory / 1024 ** 3, 1)
            say(f"  {OK} {props.name}  总显存 {vram_gb} GB")
            say(f"     已占用 {round(torch.cuda.memory_allocated() / 1024 ** 3, 2)} GB")
            if vram_gb < 12:
                say(f"  {WARN} 显存偏小，训练请用 BATCH=1 DIM=16 RESO=768")
        except Exception as exc:  # noqa: BLE001
            say(f"  {WARN} 读不到显存：{exc}")
    else:
        say(f"  {NO} 没有可用 GPU，跳过")
    report["layers"]["vram"] = {"gb": vram_gb}

    # ---------------- 结论 ----------------
    say()
    say("=" * 66)
    say(" 结论")
    say("=" * 66)

    if torch_ok:
        report["verdict"] = "GPU 可用"
        say(f"  {OK} 环境正常：GPU 可用，{vram_gb} GB 显存")
        say("     如果你在 Notebook 里看到「没检测到 GPU」，是那条命令写法的问题，")
        say("     直接用： python -c \"import torch; print(torch.cuda.is_available())\"")
        say("")
        say("     下一步： bash 01_oneclick.sh")
        code = 0
    elif paddle_blocked:
        report["verdict"] = "Paddle 镜像拦截 import torch"
        say(f"  {NO} 平台不让 import torch（报的是 PaddlePaddle 兼容提示）")
        say("     这不是显卡问题，也不是没装 torch。解法是建干净 venv：")
        say("")
        say("       bash 91_venv_escape.sh")
        say("       source /home/aistudio/env.sh")
        say("")
        say("     venv 的 sys.path 里没有系统 site-packages，拦截器加载不到就失效。")
        report["fix"] = ["bash 91_venv_escape.sh", "source /home/aistudio/env.sh"]
        code = 4
    elif devs or smi_out:
        report["verdict"] = "有 GPU 设备但 torch 看不到"
        say(f"  {WARN} 容器里有 GPU，但 torch 用不了")
        say("     常见原因：")
        say("       1) 装的是 CPU 版 torch  → pip install --target $LIBS torch --index-url .../cu121")
        say("       2) 装了 torch 但 kernel 是旧的 → 菜单「重启内核」再跑")
        say("       3) LD_LIBRARY_PATH 缺 torch/lib → source /home/aistudio/env.sh")
        report["fix"] = ["重启内核", "重装 cu121 版 torch", "source env.sh"]
        code = 2
    elif devs == [] and platform.system() == "Linux":
        report["verdict"] = "容器没有 GPU"
        say(f"  {NO} 这个容器没分配 GPU")
        say("     九成是启动环境时选错了规格：")
        say("       项目页 →「停止」→「启动环境」→ 选 V100 16G / 32G / A100")
        say("       不要选「CPU 版」「基础版」")
        say("     如果是刚点的启动，等 1~3 分钟资源分配完再看。")
        report["fix"] = ["停止环境", "重新启动并选 GPU 规格", "等 1~3 分钟"]
        code = 3
    else:
        report["verdict"] = "非 Linux 环境"
        say(f"  {WARN} 当前平台 {platform.system()}，这个脚本是给 AI Studio 用的")
        code = 0

    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
