#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""generate_hosts.py — 在 GitHub Actions 云端生成「国内视角」GitHub 访问资料包。

═══ 运行环境：GitHub Actions 官方 runner（海外 Ubuntu），不依赖任何本机环境 ═══

设计灵魂（详见 references/access-pack.md）：
  runner 在海外，从海外测的延迟/存活不代表国内家庭宽带。因此本脚本的判据全是
  「与 runner 物理位置无关」的信号：
    1) 国内递归 DoH（阿里/腾讯/1.12.12.12）——递归出口在国内，返回国内 GSLB
       针对国内调度的 A 记录；云端可正常访问这些端点（已实测）。
    2) api.github.com/meta 官方段白名单——动态拉取，杜绝污染 IP 与过期静态段。
    3) 多源 DoH 收敛度排序——不按海外延迟。
  海外存活验证默认关闭（--verify-overseas 可选）：海外链路的 301/超时会误杀
  国内可达的 IP，只可作参考，不作判据。要真正国内实测，把本 Action 放到国内
  self-hosted runner 并加 --rank-by-latency --verify-overseas，逻辑无需改动。

═══ 产能（meta 一次拉取，零额外网络成本，全部一并产出）═══
  hosts / hosts_single   hosts 列表（多 IP / 单 IP）
  known_hosts            SSH 主机公钥（防中间人）
  ssh-fingerprints.txt   SSH 指纹校验清单
  official-ips.txt       分类官方 IP 段（防火墙/分流白名单）
  official-domains.txt   官方域名清单（分流/代理规则）
  meta_snapshot.json     meta 原始快照（可追溯）
  report.json            本次生成的完整证据

零第三方依赖：仅 Python 标准库。
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import socket
import ssl
import sys
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# 公共网络原语：与 probe_github_net.py / repair_github_net.py 共用同一份实现，
# 避免 DoH / meta 三处重复。sys.path 加入本目录以便脚本直跑与云端 import 一致。
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import _net_common as net

# 端点常量来自公共模块（值逐字保留，行为不变）
DOMESTIC_DOH = list(net.DOMESTIC_DOH_QUERY_ENDPOINTS)
OVERSEAS_DOH = list(net.OVERSEAS_DOH_QUERY_ENDPOINTS)
META_URL = net.META_URL
UA = "Mozilla/5.0 (compatible; github-hosts-action/2.0)"
BLOCK_BEGIN = "# >>> github-hosts-begin (auto generated) >>>"
BLOCK_END = "# <<< github-hosts-end <<<"


def log(msg: str) -> None:
    print(msg, flush=True)


# ── 网络原语（委托公共模块，保留本脚本签名以不改变调用处）────────────────

def http_get(url: str, headers: dict[str, str] | None = None, timeout: int = 20) -> str:
    return net.http_get(url, headers, timeout, ua=UA)


# ── 1. meta：唯一权威数据源 ──────────────────────────────────────────────

def load_meta(url: str = META_URL, cache: Path | None = None,
              meta_file: Path | None = None, retries: int = 3,
              max_cache_age_days: float = 7.0) -> dict[str, Any]:
    """拉 meta；云端默认走网络，失败用缓存。meta_file 仅供本机离线验证。

    max_cache_age_days：缓存兜底的最大年龄（天）。超时则拒绝兜底——过时的官方
    段白名单会误杀新 IP / 放行废段，比“跑不出来”更危险。0 表示禁用阈值。
    """
    if meta_file is not None:
        data = json.loads(meta_file.read_text(encoding="utf-8"))
        log(f"[meta] 从 --meta-file 读取（离线验证模式）：{meta_file}")
        return _check_meta(data)
    last = None
    for i in range(1, retries + 1):
        try:
            data = _check_meta(json.loads(http_get(url, timeout=25)))
            log(f"[meta] 拉取成功：web={len(data.get('web', []))} git={len(data.get('git', []))} "
                f"ssh_keys={len(data.get('ssh_keys', []))} domains组={len(data.get('domains', {}))}")
            if cache:
                cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return data
        except Exception as e:
            last = e
            log(f"[meta] 第 {i}/{retries} 次失败：{type(e).__name__}")
            time.sleep(1)
    if cache and cache.exists():
        age_h = (time.time() - cache.stat().st_mtime) / 3600
        made = datetime.fromtimestamp(cache.stat().st_mtime,
                                      timezone(timedelta(hours=8))).isoformat(timespec="seconds")
        if max_cache_age_days > 0 and age_h > max_cache_age_days * 24:
            raise RuntimeError(
                f"缓存 {cache} 生成于 {made}（约 {age_h/24:.1f} 天前），超过 "
                f"{max_cache_age_days} 天阈值，拒绝兜底：过时白名单不安全。请联网更新，"
                f"或用 --meta-file 指定最新 meta，或 --max-cache-age-days 0 显式放宽")
        log(f"[warn] 离线缓存仅应急：meta 网络拉取失败，改用 {cache}")
        log(f"[warn] 缓存生成于 {made}（约 {age_h:.1f} 小时前）；官方段会变动，结果可能过时")
        return _check_meta(json.loads(cache.read_text(encoding="utf-8")))
    raise RuntimeError(f"无法获取 meta 且无缓存：{last}") from last


def _check_meta(data: dict[str, Any]) -> dict[str, Any]:
    for key in ("web", "git", "api", "ssh_keys", "domains"):
        if key not in data:
            raise ValueError(f"meta 缺少 {key}，内容不可信")
    return data


def build_whitelist(meta: dict[str, Any], group: dict[str, Any]) -> list[ipaddress.IPv4Network]:
    nets: list[ipaddress.IPv4Network] = []
    for key in group.get("meta_keys", ["web"]):
        for cidr in meta.get(key, []):
            if ":" in cidr:
                continue
            try:
                nets.append(ipaddress.ip_network(cidr, strict=False))
            except ValueError:
                pass
    return nets


def ip_allowed(ip: str, nets: list[ipaddress.IPv4Network]) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a in n for n in nets)


# ── 2. DoH 解析 ───────────────────────────────────────────────────────────

def doh_resolve(endpoint: str, host: str, timeout: int = 12) -> list[str]:
    return net.doh_resolve_urllib(endpoint, host, timeout, ua=UA)


def resolve_host(host: str, endpoints: list[str], workers: int = 8) -> tuple[Counter, int]:
    counter: Counter = Counter()
    ok = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(doh_resolve, ep, host): ep for ep in endpoints}
        for f in as_completed(futs):
            try:
                counter.update(set(f.result()))
                ok += 1
            except Exception as e:
                log(f"  [doh] {futs[f]} 解析 {host} 失败：{type(e).__name__}")
    return counter, ok


# ── 3. 海外存活验证（默认关闭，仅参考，不参与排序/剔除）──────────────────

def probe_overseas(host: str, ip: str, path: str, timeout: float = 4.0) -> dict[str, Any]:
    r = {"ip": ip, "status": 0, "ms": -1.0, "reachable": False}
    t0 = time.perf_counter()
    s = ss = None
    try:
        s = socket.create_connection((ip, 443), timeout=timeout)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ss = ctx.wrap_socket(s, server_hostname=host)
        ss.settimeout(timeout)
        ss.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
                    "Connection: close\r\n\r\n").encode("ascii"))
        first = ss.recv(128).decode("latin1", "replace")
        parts = first.split()
        if first.startswith("HTTP/") and len(parts) >= 2 and parts[1].isdigit():
            r["status"] = int(parts[1])
        r["reachable"] = r["status"] > 0
    except Exception:
        pass
    finally:
        r["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        for c in (ss, s):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
    return r


# ── 4. 排序：收敛度优先，海外延迟不参与 ──────────────────────────────────

STABLE_PREFIXES = ("140.82.", "185.199.", "192.30.", "20.205.", "20.27.", "20.200.")


def score(ip: str, conv: int, total: int, nets: list[ipaddress.IPv4Network],
          rank_by_latency: bool, ms: float) -> tuple:
    """排序判据（实测表明收敛度≠链路速度，故不再以 conv 为第一主判据）。

    优先级：
      0) rank_by_latency 开启（国内 self-hosted runner）→ 实测延迟为第一判据；
         此时 ms<0（探测失败/未测）的 IP 沉底，避免不健康 IP 排前。
      1) meta 官方明确列出的 /32 活跃入口（exact）——比"多家 DoH 碰巧返回"权威；
         实测收敛度最高的 IP 反而可能 TLS 握手最慢，不能当主判据。
      2) 稳定前缀 → 收敛度 → 收敛占比。
    """
    try:
        a = ipaddress.ip_address(ip)
        exact = any(a in n and n.prefixlen == 32 for n in nets)
    except ValueError:
        exact = False
    # 延迟判据：只有开了 rank_by_latency 且测到有效 ms 才参与，且不健康的沉底
    latency = (-ms if (rank_by_latency and ms >= 0) else 0)
    latency_health = (1 if ms >= 0 else 0) if rank_by_latency else 0
    return (
        latency_health,                          # 开了延迟排序时，测到的优先于没测到的
        latency,                                 # 延迟越小越靠前（仅 rank_by_latency）
        1 if exact else 0,                       # 默认主判据：meta 官方 /32 活跃入口
        1 if ip.startswith(STABLE_PREFIXES) else 0,
        conv,                                    # 收敛度降为次级（仅作同档稳定性加权）
        conv / max(total, 1),
    )


# ── 5. 派生产出：meta 里 hosts/IP 之外、国内访问 GitHub 真正需要的东西 ──

def write_meta_derivatives(meta: dict[str, Any], out: Path) -> list[str]:
    produced: list[str] = []

    # known_hosts：SSH 访问 GitHub 防中间人（meta 官方ssh_keys可直接拼）
    hosts_lines = ["# GitHub SSH host keys · 来自 api.github.com/meta · github.com"]
    for key in meta.get("ssh_keys", []):
        hosts_lines.append(f"github.com {key}")
    (out / "known_hosts").write_text("\n".join(hosts_lines) + "\n", encoding="utf-8")
    produced.append("known_hosts")

    # SSH 指纹清单
    fp_lines = ["# GitHub SSH fingerprints · api.github.com/meta"]
    for algo, fp in meta.get("ssh_key_fingerprints", {}).items():
        fp_lines.append(f"{algo} {fp}")
    (out / "ssh-fingerprints.txt").write_text("\n".join(fp_lines) + "\n", encoding="utf-8")
    produced.append("ssh-fingerprints.txt")

    # 分类官方 IP 段：防火墙 / 分流 / 代理规则白名单（actions 段过大单独不计入主文件）
    ip_lines = ["# GitHub 官方 IP 段 · api.github.com/meta · 供防火墙/分流白名单"]
    for key in ("web", "api", "git", "pages", "packages", "hooks",
                "shared_ingress", "codespaces", "copilot", "importer",
                "github_enterprise_importer"):
        segs = meta.get(key, [])
        if not segs:
            continue
        ip_lines.append(f"\n# ---- {key} ({len(segs)} 段) ----")
        ip_lines += segs
    (out / "official-ips.txt").write_text("\n".join(ip_lines) + "\n", encoding="utf-8")
    produced.append("official-ips.txt")
    # actions 段（数千条）单独成文件，避免污染主清单
    if meta.get("actions"):
        (out / "official-ips-actions.txt").write_text(
            "\n".join(["# GitHub Actions runners · api.github.com/meta"] + meta["actions"]) + "\n",
            encoding="utf-8")
        produced.append("official-ips-actions.txt")

    # 官方域名清单：分流 / 代理规则的域名白名单
    dom_lines = ["# GitHub 官方域名 · api.github.com/meta · 供分流/代理规则"]
    for group_name, doms in meta.get("domains", {}).items():
        if isinstance(doms, dict):
            flat: list[str] = []
            for v in doms.values():
                if isinstance(v, list):
                    flat += [x for x in v if isinstance(x, str)]
            doms = flat
        if not doms:
            continue
        dom_lines.append(f"\n# ---- {group_name} ----")
        dom_lines += sorted(set(doms))
    (out / "official-domains.txt").write_text("\n".join(dom_lines) + "\n", encoding="utf-8")
    produced.append("official-domains.txt")

    # commit 验签公钥
    if meta.get("commit_signing_keys"):
        (out / "commit-signing-key.asc").write_text(
            "\n".join(meta["commit_signing_keys"]) + "\n", encoding="utf-8")
        produced.append("commit-signing-key.asc")

    # meta 原始快照（可追溯/可离线复现）
    (out / "meta_snapshot.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    produced.append("meta_snapshot.json")
    return produced


# ── 6. 编排 ───────────────────────────────────────────────────────────────

def generate(domains_file: Path, out_dir: Path, max_ips: int, no_overseas: bool,
             verify_overseas: bool, rank_by_latency: bool, cache: Path | None,
             meta_file: Path | None, max_cache_age_days: float = 7.0) -> dict[str, Any]:
    cfg = json.loads(domains_file.read_text(encoding="utf-8"))
    # 单IP版排除名单：这些域名有冗余/回退需求，单枚 IP 反而更脆弱（见 domains.json 注释）
    exclude_single = set(cfg.get("exclude_from_single", []))
    meta = load_meta(cache=cache, meta_file=meta_file,
                     max_cache_age_days=max_cache_age_days)
    endpoints = list(DOMESTIC_DOH) + ([] if no_overseas else list(OVERSEAS_DOH))
    now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")

    report: dict[str, Any] = {
        "generated_at": now,
        "runner_note": "候选由国内DoH+meta官方段生成，与runner位置无关；存活验证(若开)为海外视角仅供参考",
        "doh_endpoints": endpoints,
        "verify_overseas": verify_overseas,
        "rank_by_latency": rank_by_latency,
        "meta_counts": {k: len(meta.get(k, [])) for k in
                        ("web", "api", "git", "pages", "ssh_keys")},
        "hosts": {},
    }

    all_map: dict[str, list[str]] = {}
    single_map: dict[str, str] = {}
    for group in cfg["groups"]:
        nets = build_whitelist(meta, group)
        g_rows = []
        for host in group["hosts"]:
            counter, ok_src = resolve_host(host, endpoints)
            allowed = {ip: c for ip, c in counter.items() if ip_allowed(ip, nets)}
            dropped = {ip: c for ip, c in counter.items() if not ip_allowed(ip, nets)}
            probes: dict[str, Any] = {}
            dropped_by_http: dict[str, int] = {}
            if verify_overseas:
                # 仅在国内 self-hosted runner（显式开 verify_overseas）时，用 GET 探测
                # 结果 + 分组 allow_status 剔除「握手通但不供 HTTP」的 IP。
                # 云端默认关闭此路径，避免海外视角误杀国内可达 IP —— 核心哲学不变。
                with ThreadPoolExecutor(max_workers=min(16, max(len(allowed), 1))) as ex:
                    futs = {ex.submit(probe_overseas, host, ip, group["probe_path"]): ip
                            for ip in allowed}
                    for f in as_completed(futs):
                        r = f.result()
                        probes[r["ip"]] = r
                allow = set(group.get("allow_status") or [])
                if allow:
                    for ip in list(allowed):
                        st = probes.get(ip, {}).get("status", 0)
                        if st not in allow:
                            dropped_by_http[ip] = allowed.pop(ip)
            ranked = sorted(
                allowed,
                key=lambda ip: score(ip, allowed[ip], ok_src, nets, rank_by_latency,
                                     probes.get(ip, {}).get("ms", -1)),
                reverse=True,
            )
            chosen = ranked[:max_ips]
            reuse = ""
            # codeload 等：自身 DoH 结果被白名单全剔除时，复用已验证同源 host 的 IP
            # （codeload 与 github.com 共享前端，证书 *.github.com，实测可服务）
            if not chosen and group.get("reuse_ips_from"):
                src = group["reuse_ips_from"]
                chosen = list(all_map.get(src, []))[:max_ips]
                if chosen:
                    reuse = src
                    log(f"  [reuse] {host} 无白名单内 IP，复用 {src} 的 {len(chosen)} 枚")
            all_map[host] = chosen
            if chosen and host not in exclude_single:
                single_map[host] = chosen[0]
            g_rows.append({"host": host, "doh_sources_ok": ok_src,
                           "resolved": dict(counter), "dropped_by_whitelist": dropped,
                           "dropped_by_http": dropped_by_http,
                           "chosen": chosen, "reused_from": reuse, "overseas_probes": probes})
        report["hosts"][group["name"]] = g_rows

    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [BLOCK_BEGIN,
             f"# 国内视角 GitHub hosts · {now} (UTC+8)",
             "# 数据源：国内递归 DoH 多源 + api.github.com/meta 官方段白名单",
             "# 排序优先 meta 官方 /32 活跃入口，收敛度次之；实测收敛≠速度",
             "# 国内 self-hosted runner 可加 --rank-by-latency 改用实测延迟；订阅 hosts_single 为单IP版", ""]
    for group in cfg["groups"]:
        # 跳过空组：整组无任何 IP 时不输出空标题行，避免误导订阅者
        group_rows = [f"{ip:<28}{host}"
                      for host in group["hosts"]
                      for ip in all_map.get(host, [])]
        if not group_rows:
            continue
        lines.append(f"# ---- {group['name']} ----")
        lines.extend(group_rows)
        lines.append("")
    lines.append(BLOCK_END)
    (out_dir / "hosts").write_text("\n".join(lines) + "\n", encoding="utf-8")

    single = [BLOCK_BEGIN, f"# 单IP版 · {now} (UTC+8)",
              "# 每域名单枚 IP，无冗余；下列域名已排除，请用多IP版 hosts 或代理："
              + ("、".join(sorted(exclude_single)) if exclude_single else "无"), ""]
    for group in cfg["groups"]:
        for host in group["hosts"]:
            if host in single_map:
                single.append(f"{single_map[host]:<28}{host}")
    single += ["", BLOCK_END]
    (out_dir / "hosts_single").write_text("\n".join(single) + "\n", encoding="utf-8")

    report["meta_derivatives"] = write_meta_derivatives(meta, out_dir)
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    total = len(all_map)
    with_ip = sum(1 for v in all_map.values() if v)
    log(f"\n[done] 域名 {total}，产出 {with_ip}；派生文件 {len(report['meta_derivatives'])} 个；"
        f"输出 {out_dir}")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="云端生成国内视角 GitHub 访问资料包")
    ap.add_argument("--domains", type=Path, default=HERE / "domains.json")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "output")
    ap.add_argument("--max-ips", type=int, default=3)
    ap.add_argument("--no-overseas", action="store_true", help="只用国内 DoH 源")
    ap.add_argument("--verify-overseas", action="store_true",
                    help="做海外存活探测(仅供参考,默认关,海外视角会误杀)")
    ap.add_argument("--rank-by-latency", action="store_true",
                    help="让延迟参与排序(仅国内 self-hosted runner 有意义)")
    ap.add_argument("--cache", type=Path, default=HERE / ".meta_cache.json",
                    help="meta 缓存（默认技能自带 .meta_cache.json，网络失败自动兜底；传空字符串禁用）")
    ap.add_argument("--meta-file", type=Path, default=None, help="离线meta(仅本机验证用)")
    ap.add_argument("--max-cache-age-days", type=float, default=7.0,
                    help="缓存兜底最大年龄(天)，超时拒绝兜底；0 禁用阈值")
    args = ap.parse_args(argv)
    # 传空字符串时 Path('') == Path('.') 是目录，视为禁用缓存
    if args.cache is not None and str(args.cache) in ("", ".") :
        args.cache = None
    try:
        generate(args.domains, args.out_dir, args.max_ips, args.no_overseas,
                 args.verify_overseas, args.rank_by_latency, args.cache, args.meta_file,
                 args.max_cache_age_days)
        return 0
    except Exception as e:
        log(f"[fatal] {type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
