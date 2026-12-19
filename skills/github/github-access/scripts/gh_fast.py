#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gh_fast.py — 本机 GitHub 提速工具：延迟择优选路 + 分段并行下载 + 减量克隆。

设计依据（本机实测 + 官方/社区多源调研，详见 references/access.md §6）：
  1) 连通性≠速度：多源 DoH 返回的候选 IP，实测 TLS 握手延迟可差数倍，
     「按实测延迟择优」比「收敛度」或「系统默认解析」更能提速 —— 核心算法。
  2) 跨境链路抖动大：任何单次 GET 都可能在 TLS 成功后超时，故所有网络操作
     都带重试 + 超时换 IP + 降级，不假设"连上就一定下得动"。
  3) 下载慢多在单连接被限速：HTTP Range 分段并行，分片落盘 append、断点不丢，
     读循环内测速，慢通路主动断连换线，故障线路拉黑；可选多镜像线路池与实测测速排序。
     拼接后按 size / 可选 sha256 校验，失败不影响源站。
  4) 克隆慢多在数据卷：按场景选 blobless/shallow/sparse 减量 + 并行 checkout。

判据用"会实际使用的客户端/域名"测；顶 IP 只绕 DNS，不绕代理（系统有代理时优先走代理）。
纯标准库、跨平台、零第三方依赖。所有 IP 运行时发现、不写死、不跨会话缓存。

用法：
  python gh_fast.py probe --host github.com                # 选路：候选 IP 按 TLS 延迟排序
  python gh_fast.py download <url> [-o out.zip] [-j 4]      # 分段并行下载（断点续传+换线）
  python gh_fast.py download <url> --mirror <前缀> ...      # 多镜像线路池（慢的换、故障的拉黑）
  python gh_fast.py download <url> --speed-rank             # 先实测各线路吞吐再排序
  python gh_fast.py clone <owner/repo> [--mode blobless]    # 减量克隆（顶最快 IP + 并行参数）
  python gh_fast.py --json ...                              # 机器可读输出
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
RELEASE_ASSET_HOSTS = ("release-assets.githubusercontent.com", "objects.githubusercontent.com")

# 线路级失败：这条通路自身不可用（限流/故障/鉴权），换下一条并拉黑，不在死线路上重试
DEAD_CODES = {403, 404, 408, 410, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524}
# 读循环测速阈值：连续低速视为该通路被限速，主动断连、从断点换线（保守值，避免误杀）
SLOW_RATE_FLOOR = 60_000      # B/s
SLOW_CHECK_AFTER = 2.0        # 秒


def log(msg: str) -> None:
    print(msg, flush=True)


# ── 凭证层 ────────────────────────────────────────────────────────────────
_TOKEN_CACHE: str | None = None


def _token() -> str | None:
    global _TOKEN_CACHE
    if _TOKEN_CACHE is None:
        tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not tok:
            try:
                out = subprocess.run(["gh", "auth", "token"], capture_output=True,
                                     text=True, timeout=10, check=False)
                if out.returncode == 0 and out.stdout.strip():
                    tok = out.stdout.strip()
            except Exception:
                tok = ""
        _TOKEN_CACHE = tok or ""
    return _TOKEN_CACHE or None


def _api_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    h = {"User-Agent": UA}
    if _token():
        h["Authorization"] = f"Bearer {_token()}"
    if extra:
        h.update(extra)
    return h


# ── 算法层 1：延迟择优选路 ────────────────────────────────────────────────
def doh_ips(host: str, rounds: int = 3) -> list[str]:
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


def _try_hosts(host: str, rounds: int = 2) -> list[str | None]:
    ranked = rank_ips(host, rounds=rounds)
    ips = [r["ip"] for r in ranked if r["tls_ms"] is not None]
    return ips[:3] + [None]


# ── 网络层：连接构造（顶 IP 保 SNI；http 镜像前缀站直连）─────────────────
def _url_parts(url: str) -> tuple[str, str, int, str]:
    u = urlsplit(url)
    scheme = u.scheme
    host = u.hostname or ""
    port = u.port or (443 if scheme == "https" else 80)
    path = u.path + ("?" + u.query if u.query else "")
    return scheme, host, port, path


def _open_conn(scheme: str, host: str, port: int, ip: str | None, timeout: float):
    """ip=None 走系统解析；https 顶 IP 用独立 socket + SNI=真实域名（保证书校验）。"""
    if scheme == "https":
        ctx = ssl.create_default_context()
        if ip:
            h = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
            raw = socket.create_connection((ip, port), timeout=timeout)
            h.sock = ctx.wrap_socket(raw, server_hostname=host)
            return h
        return http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
    # http 镜像前缀站：顶 IP 时用 ip 建连、Host 头保留真实域名
    c = http.client.HTTPConnection(ip or host, port, timeout=timeout)
    return c


# ── 探测：size / Accept-Ranges（用会实际用的客户端）──────────────────────
def resolve_asset(url: str) -> tuple[str, str, int, bool]:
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
    if not size:
        final, size, ranges = _probe("GET")
    u = urlsplit(final)
    return u.hostname or "", u.path + ("?" + u.query if u.query else ""), size, ranges


# ── 线路池 ────────────────────────────────────────────────────────────────
Route = tuple[str, str, int, str, str | None]   # scheme, host, port, path, ip


def _build_routes(url: str, mirrors: list[str], rounds: int) -> list[Route]:
    routes: list[Route] = []
    for u in [url, *mirrors]:
        scheme, host, port, path = _url_parts(u)
        if not scheme or not host:
            continue
        if scheme == "https" and host.endswith("github.com"):
            for ip in _try_hosts(host, rounds=rounds):   # github 域名：展开为多个顶 IP 通路
                routes.append((scheme, host, port, path, ip))
        else:
            routes.append((scheme, host, port, path, None))   # 镜像前缀站：直连该域名
    # 去重（同 host+path+ip 只留一条）
    seen, uniq = set(), []
    for r in routes:
        key = (r[0], r[1], r[2], r[3], r[4])
        if key not in seen:
            seen.add(key)
            uniq.append(r)
    return uniq


def _rank_routes(routes: list[Route], probe_bytes: int = 65536, timeout: float = 8.0) -> list[Route]:
    """实测每条线路拉一小段的吞吐，只把真拉到数据的排前面（测速择路，非静态优先级）。"""
    def rate(rt: Route) -> float:
        scheme, host, port, path, ip = rt
        t0 = time.perf_counter()
        conn = None
        try:
            conn = _open_conn(scheme, host, port, ip, timeout)
            conn.request("GET", path, headers={"Range": f"bytes=0-{probe_bytes}", "Connection": "close"})
            resp = conn.getresponse()
            got = len(resp.read())
            dt = time.perf_counter() - t0
            return got / dt if got and dt > 0 else 0.0
        except Exception:
            return 0.0
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    scored = [(rate(rt), rt) for rt in routes]
    scored.sort(key=lambda x: x[0], reverse=True)   # 真拉到数据的按吞吐降序，慢的沉底
    return [rt for sc, rt in scored if sc > 0] + [rt for sc, rt in scored if sc == 0]


class _SlowRoute(Exception):
    pass


def _fetch_seg_stream(routes: list[Route], s: int, e: int, seg_file: Path,
                      dead: set[Route], timeout: float, start: int = 0) -> str:
    """下载一段：分片落盘 append（断点不丢）；读循环内测速，低速主动断连换线；
    故障线路拉黑。start 是该分片的起始线路偏移——多分片各从不同线路起跑，
    避免全压第一条、把多条线路的带宽叠加起来（失败/慢仍按轮转顺序换下一条）。
    返回 'ok' / 'no_range' / 'fail'。"""
    target = e - s + 1
    size_on_disk = seg_file.stat().st_size if seg_file.exists() else 0
    if size_on_disk > target:        # 版本变化/污染 → 作废重下
        seg_file.unlink()
        size_on_disk = 0
    done = size_on_disk
    if done >= target:
        return "ok"
    # 从 start 起轮转线路：第 i 个分片优先用第 i 条线路，天然摊开到多线路叠加带宽。
    order = routes[start % len(routes):] + routes[:start % len(routes)] if routes else routes
    for rt in order:
        if rt in dead:
            continue
        scheme, host, port, path, ip = rt
        conn = None
        try:
            conn = _open_conn(scheme, host, port, ip, timeout)
            conn.request("GET", path,
                         headers={"Range": f"bytes={s + done}-{e}", "Connection": "close"})
            resp = conn.getresponse()
            st = resp.status
            if st in DEAD_CODES:
                dead.add(rt)
                conn.close(); conn = None
                continue
            if st not in (200, 206):
                conn.close(); conn = None
                continue
            cr = resp.getheader("Content-Range") or ""
            if st == 200 and not cr and s != 0:
                conn.close(); conn = None
                return "no_range"        # 服务器不支持 Range：交给调用方回退单连接
            t0 = time.perf_counter()
            acc = 0
            with open(seg_file, "ab") as f:
                while done + acc < target:
                    d = resp.read(min(16384, target - done - acc))
                    if not d:
                        break
                    f.write(d)
                    acc += len(d)
                    el = time.perf_counter() - t0
                    if el >= SLOW_CHECK_AFTER and acc / el < SLOW_RATE_FLOOR:
                        raise _SlowRoute()   # 被限速：断连，从新断点换线路续
            conn.close(); conn = None
            if done + acc >= target:
                return "ok"
            done = seg_file.stat().st_size   # 连接提前结束：下一条线路继续
        except _SlowRoute:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
            done = seg_file.stat().st_size if seg_file.exists() else done
            continue
        except Exception:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
            continue
    return "ok" if (seg_file.exists() and seg_file.stat().st_size >= target) else "fail"


def _fetch_full(routes: list[Route], seg_file: Path, dead: set[Route], timeout: float) -> str:
    """未知总大小：整包读到 EOF；已有字节用 Range 从断点续；故障线路拉黑。"""
    done = seg_file.stat().st_size if seg_file.exists() else 0
    for rt in routes:
        if rt in dead:
            continue
        scheme, host, port, path, ip = rt
        conn = None
        try:
            conn = _open_conn(scheme, host, port, ip, timeout)
            hdr = {"Connection": "close"}
            if done:
                hdr["Range"] = f"bytes={done}-"
            conn.request("GET", path, headers=hdr)
            resp = conn.getresponse()
            st = resp.status
            if st in DEAD_CODES:
                dead.add(rt)
                conn.close(); conn = None
                continue
            if st not in (200, 206):
                conn.close(); conn = None
                continue
            with open(seg_file, "ab") as f:
                while True:
                    d = resp.read(16384)
                    if not d:
                        break
                    f.write(d)
            conn.close(); conn = None
            return "ok"
        except Exception:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    return "fail"


# ── 算法层 2：分段并行下载 ────────────────────────────────────────────────
def download(url: str, out: Path | None, jobs: int, min_segment: int, timeout: float,
             sha256: str | None, mirrors: list[str] | None = None,
             speed_rank: bool = False, keep_parts: bool = False) -> dict[str, Any]:
    """分段并行下载：分片落盘可续传、慢线路自愈、故障拉黑、可选测速择路。"""
    _host, _path, size, ranges = resolve_asset(url)
    # 主线路探测失败（故障/504）时 size=0，逐条 mirror 兜底探测，别误判成"不支持 Range"
    if size == 0:
        for mu in (mirrors or []):
            h, p, sz, rg = resolve_asset(mu)
            if sz:
                _host, _path, size, ranges = h, p, sz, rg
                break
    if not _host:
        return {"ok": False, "error": "无法解析下载 URL"}
    out = out or Path(urlsplit(url).path.rsplit("/", 1)[-1] or "download.bin")
    out.parent.mkdir(parents=True, exist_ok=True)
    routes = _build_routes(url, mirrors or [], rounds=2)
    if speed_rank and len(routes) > 1:
        routes = _rank_routes(routes)
    log(f"[gh-fast] size={size or '未知'} Accept-Ranges={ranges} 线路数={len(routes)}")

    dead: set[Route] = set()
    seg_size = max(min_segment, (size or 0) // max(jobs, 1))
    n = max(1, min(jobs, (size // min_segment) if size else 1))
    t0 = time.perf_counter()
    parts: list[Path] = [out.with_name(f".{out.name}.part{i}") for i in range(n)]

    if size == 0:                    # 各线路都探不到大小：整包读到 EOF
        status = _fetch_full(routes, parts[0], dead, timeout)
        parts = parts[:1]
        strategy = "单连接（大小未知）"
    elif not ranges:                 # 服务端不支持 Range：单连接整包（仍断点续）
        status = _fetch_seg_stream(routes, 0, size - 1, parts[0], dead, timeout)
        parts = parts[:1]
        strategy = "单连接（服务端不支持 Range）"
    else:
        bounds = [(i * seg_size, min((i + 1) * seg_size - 1, size - 1) if i < n - 1 else size - 1)
                  for i in range(n)]
        statuses: list[str] = ["fail"] * n

        def work(i: int) -> None:
            s, e = bounds[i]
            # 起始线路按分片序号轮转：多线路并行时各占一条，带宽叠加；单线路时退化为同一条。
            statuses[i] = _fetch_seg_stream(routes, s, e, parts[i], dead, timeout,
                                            start=i % len(routes) if routes else 0)

        with ThreadPoolExecutor(max_workers=n) as ex:
            list(ex.map(work, range(n)))
        if "no_range" in statuses:   # 中途发现服务端不支持 Range → 退回单连接整包
            for p in parts:
                p.unlink(missing_ok=True)
            status = _fetch_seg_stream(routes, 0, size - 1, parts[0], dead, timeout)
            if status != "ok":
                return {"ok": False, "error": f"回退单连接失败: {status}"}
            strategy = "单连接（回退）"
            parts = parts[:1]
        elif any(st != "ok" for st in statuses):
            return {"ok": False, "error": f"分段下载失败: {statuses}",
                    "strategy": f"{n}段并行", "dead_routes": len(dead)}
        else:
            strategy = f"{n}段并行/{min(n, len(routes))}线路分摊" if len(routes) > 1 else f"{n}段并行"

    data = b"".join(p.read_bytes() for p in parts)
    if not data:
        return {"ok": False, "error": "下载结果为空", "strategy": strategy}
    if size and len(data) != size:
        return {"ok": False, "error": f"字节数不符 {len(data)} != {size}", "strategy": strategy}
    if sha256:
        got = hashlib.sha256(data).hexdigest()
        if got.lower() != sha256.lower():
            return {"ok": False, "error": f"sha256 不符 {got}", "strategy": strategy}
    tmp = out.with_name(out.name + ".tmp")   # 先写临时文件、整块写完再改名，中途退出不留半个目标文件
    tmp.write_bytes(data)
    os.replace(tmp, out)
    if not keep_parts:
        for p in parts:
            p.unlink(missing_ok=True)
    elapsed = time.perf_counter() - t0
    speed = len(data) / 1048576 / elapsed if elapsed > 0 else 0
    result = {"ok": True, "file": str(out), "bytes": len(data), "seconds": round(elapsed, 2),
              "speed_mbps": round(speed, 2), "strategy": strategy,
              "routes": len(routes), "dead_routes": len(dead),
              "sha256": hashlib.sha256(data).hexdigest()}
    log(f"[gh-fast] ✅ {strategy} {len(data)/1048576:.2f}MB in {elapsed:.1f}s "
        f"= {speed:.2f} MB/s -> {out}（拉黑线路 {len(dead)}）")
    return result


# ── 算法层 3：减量克隆 ─────────────────────────────────────────────────────
CLONE_MODES = {
    "blobless": ["--filter=blob:none"],
    "shallow": ["--depth", "1"],
    "treeless": ["--filter=tree:0"],
    "sparse": ["--filter=blob:none", "--sparse"],
    "full": [],
}


def clone(repo: str, mode: str, out: Path | None, extra: list[str], dry_run: bool) -> dict[str, Any]:
    if mode not in CLONE_MODES:
        return {"ok": False, "error": f"未知模式 {mode}，可选 {list(CLONE_MODES)}"}
    host = "github.com"
    ip = best_ip(host)
    url = f"https://github.com/{repo}.git"
    cmd = ["git", "-c", "http.proxy=", "-c", "fetch.parallel=0",
           "-c", "checkout.workers=0", "clone", *CLONE_MODES[mode], *extra, url]
    if out:
        cmd.append(str(out))
    if ip:
        cmd[1:1] = ["-c", f"http.curloptResolve=github.com:443:{ip}"]
    if dry_run:
        log(f"[gh-fast] DRY-RUN 模式={mode} 顶IP={ip or '系统解析'}")
        log(f"[gh-fast] 命令: {' '.join(cmd)}")
        return {"ok": True, "dry_run": True, "cmd": cmd, "chosen_ip": ip, "mode": mode}
    log(f"[gh-fast] 克隆 {repo} 模式={mode} 顶IP={ip or '系统解析'}")
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        elapsed = time.perf_counter() - t0
        if p.returncode != 0:
            return {"ok": False, "error": (p.stderr or "")[-500:], "chosen_ip": ip,
                    "cmd": cmd, "seconds": round(elapsed, 1)}
        return {"ok": True, "chosen_ip": ip, "mode": mode, "seconds": round(elapsed, 1), "cmd": cmd}
    except Exception as e:
        return {"ok": False, "error": str(e), "cmd": cmd}


# ── CLI ────────────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="GitHub 本机提速工具（延迟择优/分段下载/减量克隆）")
    ap.add_argument("--json", action="store_true", help="机器可读 JSON 输出")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_probe = sub.add_parser("probe", help="列出候选IP按TLS延迟排序")
    p_probe.add_argument("--host", default="github.com")
    p_probe.add_argument("--rounds", type=int, default=3)

    p_dl = sub.add_parser("download", help="分段并行下载（可续传/换线）")
    p_dl.add_argument("url")
    p_dl.add_argument("-o", "--out", type=Path, default=None)
    p_dl.add_argument("-j", "--jobs", type=int, default=4, help="最大分段数")
    p_dl.add_argument("--min-segment", type=int, default=262144, help="每段最小字节")
    p_dl.add_argument("--timeout", type=float, default=40.0)
    p_dl.add_argument("--sha256", default=None, help="官方 sha256，提供则校验")
    p_dl.add_argument("--mirror", action="append", default=[], dest="mirrors",
                      help="追加一条镜像线路前缀（可重复）；与主 URL 组成线路池")
    p_dl.add_argument("--speed-rank", action="store_true", help="先实测各线路吞吐再排序（慢线路沉底）")
    p_dl.add_argument("--keep-parts", action="store_true", help="保留 .partN 分片（便于跨会话续传）")

    p_cl = sub.add_parser("clone", help="减量克隆（顶最快IP+并行参数）")
    p_cl.add_argument("repo", help="owner/repo")
    p_cl.add_argument("--mode", default="blobless", choices=list(CLONE_MODES))
    p_cl.add_argument("-o", "--out", type=Path, default=None)
    p_cl.add_argument("--dry-run", action="store_true", help="只打印计划命令，不执行")
    p_cl.add_argument("--git-arg", action="append", default=[], dest="extra",
                      help="透传一个 git clone 参数，可重复")

    args = ap.parse_args(argv)
    if args.cmd == "probe":
        result: Any = {"host": args.host, "ranked": rank_ips(args.host, rounds=args.rounds)}
        if not args.json:
            log(f"[gh-fast] {args.host} 候选按 TLS 延迟（中位数）排序:")
            for r in result["ranked"]:
                ms = r["tls_ms"]
                log(f"  {r['ip']:<18} {f'{ms:.0f}ms' if ms is not None else '失败/未测'}")
    elif args.cmd == "download":
        result = download(args.url, args.out, args.jobs, args.min_segment, args.timeout,
                          args.sha256, args.mirrors, args.speed_rank, args.keep_parts)
    else:
        result = clone(args.repo, args.mode, args.out, args.extra, args.dry_run)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
