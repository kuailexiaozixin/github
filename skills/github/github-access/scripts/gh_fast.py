#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gh_fast.py — 本机 GitHub 提速工具：延迟择优选路 + 分段并行下载 + 减量克隆。

设计依据（本机实测 + 官方/社区多源调研，详见 docs/references/access.md §6）：
  1) 连通性≠速度：多源 DoH 返回的候选 IP，实测 TLS 握手延迟可差数倍，
     「按实测延迟择优」比「收敛度」或「系统默认解析」更能提速 —— 核心算法。
  2) 跨境链路抖动大：任何单次 GET 都可能在 TLS 成功后超时，故所有网络操作
     都带重试 + 超时换 IP + 降级，不假设"连上就一定下得动"。
  3) 下载慢多在单连接被限速：支持 HTTP Range 分段并行下载（服务器需 Accept-Ranges），
     拼接后按 size / 可选 sha256 校验，失败不影响源站。
  4) 克隆慢多在数据卷：按场景选 blobless/shallow/sparse 减量 + 并行 checkout。

判据用"会实际使用的客户端/域名"测；顶 IP 只绕 DNS，不绕代理（系统有代理时优先走代理）。
纯标准库、跨平台、零第三方依赖。所有 IP 运行时发现、不写死、不跨会话缓存。

用法：
  python gh_fast.py probe --host github.com                # 选路：列出候选IP按TLS延迟排序
  python gh_fast.py download <url> [-o out.zip] [-j 4]      # 分段并行下载（自动处理release重定向域）
  python gh_fast.py clone <owner/repo> [--mode blobless]    # 减量克隆（顶最快IP+并行参数）
  python gh_fast.py --json ...                               # 机器可读输出
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import socket
import ssl
import statistics
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

# ── 常量 ──────────────────────────────────────────────────────────────────
DOH_ENDPOINTS = (
    "https://dns.alidns.com/resolve",
    "https://1.12.12.12/dns-query",
    "https://doh.pub/dns-query",
    "https://223.5.5.5/resolve",
)
UA = "Mozilla/5.0 (compatible; gh-fast/1.0)"
DOH_HEADERS = {"User-Agent": UA, "accept": "application/dns-json"}
# release 资产重定向到的域，系统 DNS 常污染但未进常规 hosts —— 择路时同样用 DoH 发现
RELEASE_ASSET_HOSTS = ("release-assets.githubusercontent.com", "objects.githubusercontent.com")


def log(msg: str) -> None:
    print(msg, flush=True)


# ── 算法层 1：延迟择优选路 ─────────────────────────────────────────────────

# ── 凭证层：token 兜底（私有仓库 HEAD/GET 会 403） ──────────────────────────
_TOKEN_CACHE: str | None = None   # ""=探测过无 token；有值=有；None=未探测


def _token() -> str | None:
    """GH_TOKEN / GITHUB_TOKEN 环境变量 → `gh auth token` 兜底。
    探测一次缓存；拿不到返回 None（匿名，API 60 次/小时）。"""
    global _TOKEN_CACHE
    if _TOKEN_CACHE is None:
        tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not tok:
            try:
                out = subprocess.run(["gh", "auth", "token"], capture_output=True,
                                     text=True, timeout=10, check=False)
                if out.returncode == 0 and out.stdout.strip():
                    tok = out.stdout.strip()
            except Exception:  # noqa: BLE001 - 没装 gh / 未登录 → 匿名降级
                tok = ""
        _TOKEN_CACHE = tok or ""
    return _TOKEN_CACHE or None


def _api_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    """探测类请求头：UA + 有 token 时带 Bearer（私有仓库必需，
    API 限额 60/小时 → 5000/小时）。下载段数据不带 token。"""
    h = {"User-Agent": UA}
    if _token():
        h["Authorization"] = f"Bearer {_token()}"
    if extra:
        h.update(extra)
    return h


def doh_ips(host: str, rounds: int = 3) -> list[str]:
    """多源 DoH 多次查询，汇总去重候选 A 记录。运行时发现，不写死。"""
    ips: set[str] = set()
    for _ in range(rounds):
        for ep in DOH_ENDPOINTS:
            try:
                req = urllib.request.Request(f"{ep}?name={host}&type=A", headers=DOH_HEADERS)
                data = json.loads(urllib.request.urlopen(req, timeout=6).read())
                for ans in data.get("Answer", []):
                    if ans.get("type") == 1:
                        ip = ans.get("data", "")
                        if ip:
                            ips.add(ip)
            except Exception:
                pass
    return sorted(ips)


def tls_ms(ip: str, host: str, rounds: int = 3, timeout: float = 5.0) -> float | None:
    """对 候选IP:SNI=host 做 TCP+TLS 握手计时，多次取中位数（抗抖动）。"""
    samples: list[float] = []
    for _ in range(rounds):
        t0 = time.perf_counter()
        try:
            raw = socket.create_connection((ip, 443), timeout=timeout)
            ssl.create_default_context().wrap_socket(raw, server_hostname=host).close()
            samples.append((time.perf_counter() - t0) * 1000)
        except Exception:
            pass
    return statistics.median(samples) if samples else None


def rank_ips(host: str, rounds: int = 3, workers: int = 8) -> list[dict[str, Any]]:
    """核心选路算法：DoH 候选 → 并发 TLS 计时 → 中位数升序。失败/未测沉底。"""
    ips = doh_ips(host, rounds=rounds)
    if not ips:
        return []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        fut = {ex.submit(tls_ms, ip, host, rounds): ip for ip in ips}
        out: list[dict[str, Any]] = []
        for f in as_completed(fut):
            ip = fut[f]
            try:
                ms = f.result()
            except Exception:
                ms = None
            out.append({"ip": ip, "tls_ms": round(ms, 1) if ms is not None else None})
    out.sort(key=lambda r: (r["tls_ms"] is None, r["tls_ms"] or 1e12))
    return out


def best_ip(host: str, rounds: int = 3) -> str | None:
    ranked = rank_ips(host, rounds=rounds)
    return ranked[0]["ip"] if ranked and ranked[0]["tls_ms"] is not None else None


# ── 网络层：顶 IP 的 HTTP 连接与请求 ───────────────────────────────────────

def _conn(ip: str | None, host: str, timeout: float) -> http.client.HTTPSConnection:
    ctx = ssl.create_default_context()
    # 正常构造 HTTPSConnection（保证内部状态完整），顶层顶 IP 时替换其 socket。
    # 顶 IP：跳过 DNS 直连该 IP；顶层(None)：走系统解析。SNI 始终是真实域名。
    h = http.client.HTTPSConnection(ip or host, port=443, timeout=timeout, context=ctx)
    if ip:
        raw = socket.create_connection((ip, 443), timeout=timeout)
        h.sock = ctx.wrap_socket(raw, server_hostname=host)
    return h


def _request(ip: str | None, host: str, path: str, headers: dict[str, str] | None,
             timeout: float) -> tuple[http.client.HTTPResponse, http.client.HTTPSConnection]:
    h = _conn(ip, host, timeout)
    hdr = {"Host": host, "User-Agent": UA, "Connection": "close", **(headers or {})}
    h.request("GET", path, headers=hdr)
    return h.getresponse(), h


def _try_hosts(host: str, rounds: int = 2) -> list[str | None]:
    """返回尝试顺序：最快顶IP、次快顶IP、...、None(系统解析兜底)。"""
    ranked = rank_ips(host, rounds=rounds)
    ips = [r["ip"] for r in ranked if r["tls_ms"] is not None]
    return ips[:3] + [None]


# ── 算法层 2：分段并行下载 ─────────────────────────────────────────────────

def resolve_asset(url: str) -> tuple[str, str, int, bool]:
    """跟随重定向拿真实下载 URL，返回 (host, path, size, accept_ranges)。

    release 资产（如 github.com/.../releases/download/...）会 302 到
    objects.githubusercontent.com —— HEAD 必须跟进重定向，否则 size=0、
    Accept-Ranges 未知，分段并行退化成单连接。HEAD 失败时回退 GET 探测
    （只读首字节 + Content-Range 拿总大小），仍失败则 size=0 由下载层兜底。
    探测带 token（私有仓库 HEAD 匿名会 403）；段数据下载不带 token。
    """
    def _probe(method: str) -> tuple[str, int, bool]:
        req = urllib.request.Request(url, method=method, headers=_api_headers())
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                final = r.geturl()
                cl = r.headers.get("Content-Length")
                if cl:
                    size = int(cl)
                else:
                    cr = r.headers.get("Content-Range") or ""
                    m = re.search(r"/(\d+)", cr)
                    size = int(m.group(1)) if m else 0
                ranges = "bytes" in r.headers.get("Accept-Ranges", "").lower()
                return final, size, ranges
        except Exception:
            return url, 0, False

    final, size, ranges = _probe("HEAD")
    if not size:  # HEAD 没拿到大小（部分 CDN 不给 Content-Length）→ GET 探测
        final, size, ranges = _probe("GET")
    u = urlsplit(final)
    return u.hostname or "", u.path + ("?" + u.query if u.query else ""), size, ranges


def _range_get(ip: str | None, host: str, path: str, start: int, end: int,
               timeout: float, retries: int = 2) -> bytes:
    """下载一个字节区间，失败重试并换 IP。"""
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r, h = _request(ip, host, path, {"Range": f"bytes={start}-{end}"}, timeout)
            data = r.read()
            status = r.status
            h.close()
            if status == 206 or (status == 200 and start == 0):
                return data
            last = RuntimeError(f"HTTP {status}")
        except Exception as e:
            last = e
    raise last or RuntimeError("range 下载失败")


def download(url: str, out: Path | None, jobs: int, min_segment: int,
             timeout: float, sha256: str | None) -> dict[str, Any]:
    host, path, size, ranges = resolve_asset(url)
    if not host:
        return {"ok": False, "error": "无法解析下载 URL"}
    out = out or Path(urlsplit(url).path.rsplit("/", 1)[-1] or "download.bin")
    log(f"[gh-fast] 目标 host={host} size={size or '未知'} Accept-Ranges={ranges}")

    hosts_try = _try_hosts(host)
    log(f"[gh-fast] 择路尝试顺序: {hosts_try}")

    def fetch_seg(seg_ip: str | None, s: int, e: int) -> bytes:
        last = None
        for cand in hosts_try:  # 失败逐级换 IP / 系统兜底
            try:
                return _range_get(cand, host, path, s, e, timeout)
            except Exception as ex:
                last = ex
        raise last or RuntimeError("全部通路失败")

    # 决定分段数：仅在支持 ranges 且文件够大时并行
    seg_size = max(min_segment, (size or 0) // max(jobs, 1))
    n = max(1, min(jobs, (size // min_segment) if size else 1))
    t0 = time.perf_counter()
    if n <= 1:
        data = fetch_seg(hosts_try[0] if hosts_try else None, 0, max((size or 1) - 1, 0))
        strategy = "单连接"
    else:
        bounds = []
        for i in range(n):
            s = i * seg_size
            e = min((i + 1) * seg_size - 1, (size or seg_size) - 1)
            if i == n - 1:
                e = (size or seg_size) - 1
            bounds.append((s, e))
        parts: list[bytes | None] = [None] * n
        errors: list[str] = []
        with ThreadPoolExecutor(max_workers=n) as ex:
            fut = {ex.submit(fetch_seg, hosts_try[i % len(hosts_try)], s, e): i
                   for i, (s, e) in enumerate(bounds)}
            for f in as_completed(fut):
                i = fut[f]
                try:
                    parts[i] = f.result()
                except Exception as ex2:
                    errors.append(str(ex2))
        if errors and any(p is None for p in parts):
            return {"ok": False, "error": f"分段下载失败: {errors[0]}", "strategy": f"{n}段并行"}
        data = b"".join(p for p in parts if p)  # type: ignore[arg-type]
        strategy = f"{n}段并行"
    elapsed = time.perf_counter() - t0

    # 校验：size + 可选 sha256（按用户提供的官方值核对，失败不落盘）
    if size and len(data) != size:
        return {"ok": False, "error": f"字节数不符 {len(data)} != {size}", "strategy": strategy}
    if sha256:
        got = hashlib.sha256(data).hexdigest()
        if got.lower() != sha256.lower():
            return {"ok": False, "error": f"sha256 不符 {got}", "strategy": strategy}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    speed = len(data) / 1048576 / elapsed if elapsed > 0 else 0
    result = {"ok": True, "file": str(out), "bytes": len(data), "seconds": round(elapsed, 2),
              "speed_mbps": round(speed, 2), "strategy": strategy, "ip_used": hosts_try[:3],
              "sha256": hashlib.sha256(data).hexdigest()}
    log(f"[gh-fast] ✅ {strategy} {len(data)/1048576:.2f}MB in {elapsed:.1f}s = {speed:.2f} MB/s -> {out}")
    return result


# ── 算法层 3：减量克隆 ─────────────────────────────────────────────────────

CLONE_MODES = {
    "blobless": ["--filter=blob:none"],                    # 开发首选：历史全、blob 按需
    "shallow": ["--depth", "1"],                           # CI/部署：只要最新，后续 fetch 更贵
    "treeless": ["--filter=tree:0"],                       # 只要历史、CI 一次性
    "sparse": ["--filter=blob:none", "--sparse"],          # 只看部分目录
    "full": [],                                            # 全量（小仓/多目录改动才用）
}


def clone(repo: str, mode: str, out: Path | None, extra: list[str], dry_run: bool) -> dict[str, Any]:
    if mode not in CLONE_MODES:
        return {"ok": False, "error": f"未知模式 {mode}，可选 {list(CLONE_MODES)}"}
    host = "github.com"
    ip = best_ip(host)
    url = f"https://github.com/{repo}.git"
    # 并行化 + 减量：checkout.workers 用 0（自动用逻辑核数），fetch.parallel 同理
    cmd = ["git",
           "-c", "http.proxy=",                    # 顶 IP 时清代理残留；有系统代理场景用户自行去掉
           "-c", "fetch.parallel=0",
           "-c", "checkout.workers=0",
           "clone", *CLONE_MODES[mode], *extra, url]
    if out:
        cmd.append(str(out))
    if ip:
        # 顶 IP 必须用 curloptResolve（保持 URL 主机名=github.com，SNI/证书才正确），
        # 不能用 insteadOf 把 URL 换成 IP——那样 SNI=IP 会 SEC_E_WRONG_PRINCIPAL。
        cmd[1:1] = ["-c", f"http.curloptResolve=github.com:443:{ip}"]
    if dry_run:
        log(f"[gh-fast] DRY-RUN 模式={mode} 顶IP={ip or '系统解析'}")
        log(f"[gh-fast] 命令: {' '.join(cmd)}")
        return {"ok": True, "dry_run": True, "cmd": cmd, "chosen_ip": ip, "mode": mode}
    log(f"[gh-fast] 克隆 {repo} 模式={mode} 顶IP={ip or '系统解析'}")
    log(f"[gh-fast] 命令: {' '.join(cmd)}")
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        elapsed = time.perf_counter() - t0
        if p.returncode != 0:
            return {"ok": False, "error": (p.stderr or "")[-500:], "chosen_ip": ip,
                    "cmd": cmd, "seconds": round(elapsed, 1)}
        return {"ok": True, "chosen_ip": ip, "mode": mode, "seconds": round(elapsed, 1),
                "cmd": cmd}
    except Exception as e:
        return {"ok": False, "error": str(e), "chosen_ip": ip, "cmd": cmd}


# ── CLI ────────────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="GitHub 本机提速工具（延迟择优/分段下载/减量克隆）")
    ap.add_argument("--json", action="store_true", help="机器可读 JSON 输出")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_probe = sub.add_parser("probe", help="列出候选IP按TLS延迟排序")
    p_probe.add_argument("--host", default="github.com")
    p_probe.add_argument("--rounds", type=int, default=3)

    p_dl = sub.add_parser("download", help="分段并行下载")
    p_dl.add_argument("url")
    p_dl.add_argument("-o", "--out", type=Path, default=None)
    p_dl.add_argument("-j", "--jobs", type=int, default=4, help="最大分段数")
    p_dl.add_argument("--min-segment", type=int, default=262144, help="每段最小字节")
    p_dl.add_argument("--timeout", type=float, default=40.0)
    p_dl.add_argument("--sha256", default=None, help="官方 sha256，提供则校验")

    p_cl = sub.add_parser("clone", help="减量克隆（顶最快IP+并行参数）")
    p_cl.add_argument("repo", help="owner/repo")
    p_cl.add_argument("--mode", default="blobless", choices=list(CLONE_MODES))
    p_cl.add_argument("-o", "--out", type=Path, default=None)
    p_cl.add_argument("--dry-run", action="store_true", help="只打印计划命令，不执行")
    p_cl.add_argument("--git-arg", action="append", default=[], dest="extra",
                      help="透传一个 git clone 参数，可重复（如 --git-arg=--depth --git-arg=1）")

    args = ap.parse_args(argv)
    if args.cmd == "probe":
        result: Any = {"host": args.host, "ranked": rank_ips(args.host, rounds=args.rounds)}
        if not args.json:
            log(f"[gh-fast] {args.host} 候选按 TLS 延迟（中位数）排序:")
            for r in result["ranked"]:
                ms = r["tls_ms"]
                log(f"  {r['ip']:<18} {f'{ms:.0f}ms' if ms is not None else '失败/未测'}")
    elif args.cmd == "download":
        result = download(args.url, args.out, args.jobs, args.min_segment, args.timeout, args.sha256)
    else:
        result = clone(args.repo, args.mode, args.out, args.extra, args.dry_run)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
