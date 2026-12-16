#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_net_common.py — GitHub 网络探测公共原语。

抽取自 github-push/scripts/probe_github_net.py、github-access/scripts/repair_github_net.py、
scripts/generate_hosts.py 三处同构实现，消除重复。只放"纯网络原语"，不含任何系统配置
操作（注册表 / WinINET / 主机名解析策略留在原脚本），保证跨平台、无副作用、可 import。

提供的原语（保持各调用方原有签名与返回形态，改造后行为不变）：
  - 端点常量：DOMESTIC_DOH_ENDPOINTS（curl/resolve 形态）、
    DOMESTIC_DOH_QUERY_ENDPOINTS + OVERSEAS_DOH_QUERY_ENDPOINTS（urllib 收敛度形态）、META_URL
  - run_cmd(cmd, timeout)          subprocess 封装 → (ok, stdout, stderr)
  - curl_path()                    本机 curl 路径
  - doh_resolve(host,...)          curl 版 DoH → (ips, endpoint, err)  [probe / repair 用]
  - fetch_meta(api_ip)             curl 版 meta → (dict, err)          [probe 用]
  - http_get(url,...)              urllib 版 GET → str                 [generate 用]
  - doh_resolve_urllib(ep,host)    urllib 版 DoH → list[str]           [generate 用]

零第三方依赖，仅标准库。修改本文件后须同步实测三脚本输出与改造前一致。
"""
from __future__ import annotations

import ipaddress
import json
import shutil
import subprocess
import urllib.request
from typing import Any

# ── 端点常量（集中定义，各脚本按职责取用，值保持不变）────────────────────

# curl/resolve 形态：probe_github_net.py 与 repair_github_net.py 原用，逐字保留
DOMESTIC_DOH_ENDPOINTS: tuple[str, ...] = (
    "https://223.5.5.5/resolve",
    "https://1.12.12.12/resolve",
    "https://dns.alidns.com/resolve",
)

# urllib/dns-query 形态：generate_hosts.py 的多源收敛度用，逐字保留
DOMESTIC_DOH_QUERY_ENDPOINTS: tuple[str, ...] = (
    "https://dns.alidns.com/resolve",
    "https://1.12.12.12/dns-query",
    "https://doh.pub/dns-query",
)
OVERSEAS_DOH_QUERY_ENDPOINTS: tuple[str, ...] = (
    "https://cloudflare-dns.com/dns-query",
    "https://dns.google/resolve",
)

META_URL = "https://api.github.com/meta"
DEFAULT_UA = "Mozilla/5.0 (compatible; github-network-common/1.0)"


# ── 命令与 curl ──────────────────────────────────────────────────────────

def run_cmd(cmd: list[str], timeout: int | float) -> tuple[bool, str, str]:
    """跑一条命令，返回 (ok, stdout, stderr)。ok 只看退出码。
    与 probe/repair 原内联 _run 逐字一致。"""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        return p.returncode == 0, (p.stdout or ""), (p.stderr or "")
    except subprocess.TimeoutExpired:
        return False, "", "timeout after %ss" % timeout
    except FileNotFoundError as e:
        return False, "", "not found: %s" % e


def curl_path() -> str:
    return shutil.which("curl") or "curl"


# ── DoH / meta：curl 版（probe / repair，返回 (值, 端点, 错误)）─────────────

def doh_resolve(host: str, endpoints: tuple[str, ...] = DOMESTIC_DOH_ENDPOINTS,
                timeout: int = 8, err: str = "所有 DoH 端点都失败") -> tuple[list[str], str, str]:
    """用 curl 依次问 DoH 端点，取第一个返回 A 记录的。返回 (ips, used_endpoint, err)。
    与 probe/repair 原内联 doh_resolve 行为一致（err 文案经参数保持各脚本原样）。"""
    curl = curl_path()
    for ep in endpoints:
        ok, out, _ = run_cmd(
            [curl, "-s", "--connect-timeout", "4", "--max-time", str(timeout),
             "-H", "accept: application/dns-json",
             "%s?name=%s&type=A" % (ep, host)], timeout + 3)
        if not ok or not out.strip():
            continue
        try:
            d = json.loads(out)
            ips = [a["data"] for a in d.get("Answer", []) if a.get("type") == 1]
            if ips:
                return ips, ep, ""
        except Exception:
            continue
    return [], "", err


def fetch_meta(api_ip: str | None = None, url: str = META_URL) -> tuple[dict[str, Any], str]:
    """curl 取 api.github.com/meta，可顶 IP。返回 (dict, err)。
    与 probe 原内联 fetch_meta 逐字一致。"""
    curl = curl_path()
    cmd = [curl, "-s", "--connect-timeout", "5", "--max-time", "25"]
    if api_ip:
        cmd += ["--resolve", "api.github.com:443:%s" % api_ip]
    cmd.append(url)
    ok, out, err = run_cmd(cmd, 30)
    if not ok or not out.strip().startswith("{"):
        return {}, err or "empty"
    try:
        return json.loads(out), ""
    except Exception as e:
        return {}, str(e)


# ── DoH / meta：urllib 版（generate，单端点、收敛度计数用）────────────────

def http_get(url: str, headers: dict[str, str] | None = None, timeout: int = 20,
             ua: str = DEFAULT_UA) -> str:
    """urllib GET。与 generate 原内联 http_get 一致；ua 由调用方按需要覆盖。"""
    h = {"User-Agent": ua}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def doh_resolve_urllib(endpoint: str, host: str, timeout: int = 12,
                       ua: str = DEFAULT_UA) -> list[str]:
    """urllib 版单端点 DoH → list[str]，含 ipaddress 合法性校验。
    与 generate 原内联 doh_resolve 逐字一致（ua 由调用方覆盖以保持一致）。"""
    url = f"{endpoint}?name={host}&type=A"
    data = json.loads(http_get(url, {"accept": "application/dns-json"}, timeout, ua))
    ips: list[str] = []
    for ans in data.get("Answer", []):
        if ans.get("type") == 1:
            ip = ans.get("data", "")
            try:
                ipaddress.ip_address(ip)
                ips.append(ip)
            except ValueError:
                pass
    return ips
