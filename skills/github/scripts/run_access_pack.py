#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_access_pack.py — 本地一键跑「访问资料包」完整流程，与云端 workflow 同构。

云端 update-hosts.yml 做两件事：Generate（generate_hosts.py）→ Validate（validate_output.py）。
本脚本在本地按同样顺序、同样默认参数串起来，让「本地端执行」= 「云端 Action 执行」，
用于双端一致性验证；产出的确定性文件（由 meta 决定）应与云端逐字一致。

与云端的唯一差异（如实标注）：本机网络与 runner 不同，DoH 返回的 anycast IP 可能不同，
故 hosts/hosts_single 的 IP 与时间戳属易变项，不参与逐字对比；known_hosts、官方 IP/域名
清单、commit key 由 meta 决定，是双端一致性判据。

用法：
    python run_access_pack.py                       # 网络现拉，写技能 output，跑完 Validate
    python run_access_pack.py --out-dir <dir>       # 自定义产出目录
    python run_access_pack.py --meta-file <json>    # 离线用固定 meta（仅验证，不等价云端）
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GEN = HERE / "generate_hosts.py"
VAL = HERE / "validate_output.py"


def run(cmd: list[str]) -> int:
    print(f"[run] {' '.join(str(c) for c in cmd)}", flush=True)
    return subprocess.run([sys.executable, *cmd], cwd=str(HERE.parent)).returncode


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="本地一键生成并校验访问资料包（云端 Action 同构）")
    ap.add_argument("--out-dir", type=Path, default=HERE.parent / "output")
    ap.add_argument("--max-ips", type=int, default=3)
    ap.add_argument("--meta-file", type=Path, default=None, help="离线meta(仅验证用)")
    ap.add_argument("--no-overseas", action="store_true", help="只用国内 DoH 源")
    args = ap.parse_args(argv)

    gen = [str(GEN), "--out-dir", str(args.out_dir), "--max-ips", str(args.max_ips),
           "--cache", str(HERE / ".meta_cache.json")]
    if args.no_overseas:
        gen.append("--no-overseas")
    if args.meta_file:
        gen += ["--meta-file", str(args.meta_file)]

    rc = run(gen)
    if rc != 0:
        print(f"[fatal] Generate 失败（exit {rc}）", file=sys.stderr)
        return rc
    rc = run([str(VAL), "--out-dir", str(args.out_dir), "--domains", str(HERE / "domains.json")])
    if rc != 0:
        print(f"[fatal] Validate 失败（exit {rc}）", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
