#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_output.py — 校验访问资料包产出，供云端 workflow 与本地一键脚本共用。

设计目的：Validate 逻辑只有这一份，避免 workflow 内联副本与本地复现漂移。
校验项与契约与 generate_hosts.py 一致（区块标记 / 官方段 / 派生产物 / 覆盖率 /
单IP版 exclude_from_single 契约）。用法：

    python validate_output.py --out-dir skills/github/output \
        --domains skills/github/scripts/domains.json

退出码：0 全部通过；1 校验失败（打印断言原因）。
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import sys
from pathlib import Path


def validate(out_dir: Path, domains_file: Path) -> bool:
    hosts = (out_dir / "hosts").read_text(encoding="utf-8")
    single = (out_dir / "hosts_single").read_text(encoding="utf-8")
    report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    meta = json.loads((out_dir / "meta_snapshot.json").read_text(encoding="utf-8"))

    def check(cond: bool, msg: str) -> None:
        if not cond:
            raise AssertionError(msg)

    # 1) 区块标记成对
    check(hosts.count("github-hosts-begin") == 1 and hosts.count("github-hosts-end") == 1,
          "hosts 区块标记不配对")

    # 2) 每条 host 记录：合法 IP + 落在 meta 官方段
    nets: list[ipaddress.IPv4Network] = []
    for key in ("web", "api", "git", "pages", "shared_ingress"):
        for cidr in meta.get(key, []):
            if ":" not in cidr:
                nets.append(ipaddress.ip_network(cidr, strict=False))
    rows = [line for line in hosts.splitlines() if line and not line.startswith("#")]
    check(bool(rows), "hosts 无数据行")
    for line in rows:
        ip, host = line.split()
        addr = ipaddress.ip_address(ip)
        check(any(addr in net for net in nets), f"{ip} 非官方段")

    # 3) SSH / 域名 / 验签等派生产物非空
    for name in ("known_hosts", "ssh-fingerprints.txt", "official-ips.txt",
                 "official-domains.txt", "commit-signing-key.asc", "meta_snapshot.json"):
        check((out_dir / name).stat().st_size > 0, f"{name} 为空")
    check("github.com ssh-ed25519" in (out_dir / "known_hosts").read_text(encoding="utf-8"),
          "known_hosts 缺 github.com ssh-ed25519")

    # 4) 覆盖率 >= 80%
    total = sum(len(v) for v in report["hosts"].values())
    covered = sum(1 for v in report["hosts"].values() for r in v if r["chosen"])
    rate = covered / total if total else 0
    print(f"覆盖率 {covered}/{total}={rate:.0%}")
    check(rate >= 0.8, f"覆盖率过低 {rate:.0%}")

    # 5) 单IP版行数 == 覆盖域名数 - exclude_from_single 契约
    srows = [line for line in single.splitlines() if line and not line.startswith("#")]
    cfg = json.loads(domains_file.read_text(encoding="utf-8"))
    excluded = set(cfg.get("exclude_from_single", []))
    covered_single = sum(1 for v in report["hosts"].values() for r in v
                         if r["chosen"] and r["host"] not in excluded)
    check(len(srows) == covered_single,
          f"单IP行数{len(srows)} != 排除后覆盖{covered_single}")

    # 5b) 被排除域名在单IP版无数据行、文件头有说明
    for host in excluded:
        check(all(host not in line for line in srows), f"{host} 不应出现在单IP版")
    check("排除" in single, "单IP版缺排除说明注释")

    print("Validate 通过")
    return True


def main(argv: list[str] | None = None) -> int:
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="校验访问资料包产出")
    ap.add_argument("--out-dir", type=Path, default=here.parent / "output",
                    help="产出目录（默认技能根 output）")
    ap.add_argument("--domains", type=Path, default=here / "domains.json",
                    help="domains.json 路径（默认脚本同目录）")
    args = ap.parse_args(argv)
    try:
        validate(args.out_dir.resolve(), args.domains.resolve())
        return 0
    except Exception as e:
        print(f"[fatal] {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
