#!/usr/bin/env python3
"""probe_github_net.py — 判断「此刻这台机器怎么连 GitHub」，并给出可直接复制的命令前缀。

为什么需要它：GitHub 的可达性不是机器属性，是当场状态。同一个用户在一天之内可能遇到
直连通、只有代理通、DNS 被污染但顶 IP 通、以及全都不通。把这个判断写死成「固定端口 +
固定 IP 列表」在别人机器上必然失效，所以这里全部改成运行时探测。

探测的四层，按成本从低到高，任一命中即停：

    1. 直连          —— 系统 DNS 能不能解析、能不能连上
    2. 本机代理      —— 读系统配置（不是猜端口）；探到就试
    3. 公共 DNS      —— 系统 DNS 被污染时，用 DoH 换一个真地址；并取同 /24 段邻居
    4. GitHub 官方段 —— 从 api.github.com/meta 取当前有效的 web 地址段再采样

第 3、4 层产出的候选 IP **全部运行时发现、不写死、不跨会话缓存**：顺序只是
发现顺序、不是优先级；任何一枚 IP 只在当次探测有效，下次运行或隔几小时都须重探。

判据一律用「要用的那个客户端去探」：推代码就用 git ls-remote，取 API 就用 curl 打真端点。
curl 通不代表 git 通（两者的 DNS 与连接栈不同），这一条是本脚本存在的核心原因。

输出三种，机器可读：
    probe_github_net.py --json      # 完整结果
    probe_github_net.py             # 人读
退出码：0 至少一条通路可用；1 四层全不通。
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

# 公共网络原语：DoH/meta 与 repair/generate 共用一份，消除三处重复。
# 脚本位于 <root>/github-push/scripts/，公共模块在 <root>/scripts/。
_COMMON_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(_COMMON_DIR) not in sys.path:
    sys.path.insert(0, str(_COMMON_DIR))
import _net_common as net

# ── 常量 ──────────────────────────────────────────────────────────────────

# 代理端口的候选值。这些只是「常见客户端的默认值」，不是通用标准：
#   7890 Clash / Clash for Windows      7897 Clash Verge / Mihomo
#   1080 v2rayN(socks)                  1081 v2rayN(http = socks+1)
#   10808 v2rayNG / 早期 v2rayN          10809 对应 http
#   8080 8081 通用代理惯例
# 用户可以在客户端里改，所以扫端口只是兜底；主力是下面 read_system_proxy()。
PROXY_PORT_CANDIDATES = (7897, 7890, 7896, 1081, 1080, 10809, 10808, 8080, 8888)

# 公共 DoH 端点。用于「系统 DNS 被污染」这一层。（常量来自公共模块，值不变）
DOH_ENDPOINTS = net.DOMESTIC_DOH_ENDPOINTS

# 候选 IP 全部运行时发现，不写死任何地址、不跨会话缓存。
# 发现顺序：DoH(github.com) → 同 /24 段邻居 → api.github.com/meta 采样的 web CIDR。
# 任何一枚 IP 只在当次探测有效；下次运行、或隔几个小时都须重新发现。
SAME_SEGMENT_OFFSETS = (-3, -2, -1, 1, 2, 3, 4, 6, 9)   # 绕 DoH 结果取邻近几个，不扫整段

PROBE_TIMEOUT = 6      # 单枚地址的 curl 超时
GIT_TIMEOUT = 25       # git ls-remote 超时


# ── 基础工具 ──────────────────────────────────────────────────────────────

def _run(cmd, timeout):
    """跑一条命令，返回 (ok, stdout, stderr)。委托公共实现。"""
    return net.run_cmd(cmd, timeout)


def which(name):
    return shutil.which(name) or ""


def curl_base():
    """curl 的公共前缀。--insecure 不在这里加，按需由调用方决定。"""
    return [net.curl_path()]


# ── 第一层：直连 ──────────────────────────────────────────────────────────

def resolve_system(host):
    """系统 DNS 解析。返回 (ips, err)。"""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
        ips = sorted({i[4][0] for i in infos})
        return ips, ""
    except Exception as e:
        return [], "%s: %s" % (type(e).__name__, e)


def probe_git_direct(repo_url, proxy=None, resolve=None):
    """用 git 本身探。返回 (ok, detail)。

    proxy: 显式代理 URL 或空串。传空串表示**清掉** git 配置里的代理，
           这样才能量到「真直连」——本机 .gitconfig 里可能留着一条失效代理。
    resolve: "host:443:ip" 时用 http.curloptResolve 顶地址。
    """
    cmd = ["git", "-c", "http.proxy=%s" % (proxy or "")]
    if resolve:
        cmd += ["-c", "http.curloptResolve=%s" % resolve, "-c", "http.sslVerify=false"]
    cmd += ["ls-remote", repo_url, "HEAD"]
    ok, out, err = _run(cmd, GIT_TIMEOUT)
    detail = (out.strip().splitlines() or [""])[0][:12] if ok else (err.strip().splitlines() or [""])[0][:120]
    return ok, detail


def probe_https(host, ip=None, path="/", headers=None, timeout=PROBE_TIMEOUT):
    """curl 打一个真端点。返回 (status, seconds, body_head)。

    status 是字符串：三位码，或 "000"（连不上/超时）。
    400 的含义很重要：TCP+TLS 通了，但这台机器不服务该 Host —— 属「不可用」，
    与 000（连不上）是两件事，但都不算成功。
    """
    cmd = curl_base() + ["-s", "-o", "/dev/null", "-w", "%{http_code} %{time_total}",
                         "--connect-timeout", str(min(4, timeout)), "--max-time", str(timeout)]
    if ip:
        cmd += ["--resolve", "%s:443:%s" % (host, ip)]
    for h in (headers or []):
        cmd += ["-H", h]
    cmd.append("https://%s%s" % (host, path))
    ok, out, _ = _run(cmd, timeout + 3)
    parts = (out or "000 0").split()
    return parts[0] if parts else "000", (parts[1] if len(parts) > 1 else "0")


# ── 第二层：本机代理（读配置优先，扫端口兜底）────────────────────────────

def read_system_proxy():
    """读系统里登记的代理配置。返回 dict，各键可能为空。

    Windows 上三个层次要分开看，混起来会误判：
      - WinHTTP（netsh winhttp）：服务/计划任务走这条
      - WinINET（注册表 Internet Settings）：浏览器与多数图形客户端
        注意 ProxyEnable=0 时 ProxyServer 仍可能留着旧值，**必须两个一起看**
      - 环境变量：命令行工具（git/gh/curl）走这条
    """
    out = {"winhttp": "", "wininet": "", "env": "", "gitconfig": "", "socks_ports": []}

    if sys.platform == "win32":
        ok, so, _ = _run(["netsh", "winhttp", "show", "proxy"], 8)
        if ok:
            for line in so.splitlines():
                if ":" in line and any(ch.isdigit() for ch in line) and "直接访问" not in line:
                    s = line.split(":", 1)[1].strip()
                    if s and s != "直接访问(没有代理服务器)":
                        out["winhttp"] = s
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
            try:
                enabled = int(winreg.QueryValueEx(k, "ProxyEnable")[0])
            except FileNotFoundError:
                enabled = 0
            try:
                server = str(winreg.QueryValueEx(k, "ProxyServer")[0])
            except FileNotFoundError:
                server = ""
            if enabled and server:
                out["wininet"] = server
            elif server:
                out["wininet_stale"] = server   # 有值但没启用：不可用，仅留痕
        except Exception:
            pass

    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        v = os.environ.get(name, "")
        if v:
            out["env"] = v
            break

    ok, so, _ = _run(["git", "config", "--global", "--get", "http.proxy"], 8)
    if ok and so.strip():
        out["gitconfig"] = so.strip()

    return out


def scan_ports(candidates=PROXY_PORT_CANDIDATES, timeout=0.15):
    """快探候选端口。只认「本地监听」，不代表该端口是 HTTP 代理。"""
    alive = []
    for p in candidates:
        s = socket.socket()
        s.settimeout(timeout)
        try:
            if s.connect_ex(("127.0.0.1", p)) == 0:
                alive.append(p)
        finally:
            s.close()
    return alive


def proxy_url_of(cfg):
    """从系统配置里挑一个可用的代理 URL，并探它真能不能转发 HTTPS。

    返回 [(url, note)]，只保留「TCP 通 且 能代理到 github.com」的。
    """
    cands = []
    for key in ("winhttp", "wininet", "env"):
        v = cfg.get(key) or ""
        if not v:
            continue
        if "=" in v:                      # 形如 "http=127.0.0.1:7890;https=..."
            parts = dict(x.split("=", 1) for x in v.split(";") if "=" in x)
            v = parts.get("https") or parts.get("http") or ""
        if v and "://" not in v:
            v = "http://" + v
        if v:
            cands.append((v, key))
    for p in cfg.get("socks_ports") or []:
        cands.append(("socks5://127.0.0.1:%d" % p, "scan"))

    good = []
    for url, src in cands:
        cmd = curl_base() + ["-s", "-o", "/dev/null", "-w", "%{http_code}",
                             "--connect-timeout", "4", "--max-time", "10",
                             "-x", url, "https://github.com/"]
        ok, out, _ = _run(cmd, 14)
        if ok and out.strip() in ("200", "301", "302"):
            good.append((url, src))
    return good


# ── 第三层：公共 DNS（绕开被污染的系统 DNS）────────────────────────────────

def doh_resolve(host, endpoints=DOH_ENDPOINTS, timeout=8):
    """用 DoH 解析 A 记录。返回 (ips, used_endpoint, err)。委托公共实现。"""
    return net.doh_resolve(host, endpoints, timeout, err="all DoH endpoints failed")


# ── 第四层：GitHub 官方地址段 ─────────────────────────────────────────────

def fetch_meta(api_ip=None):
    """取 api.github.com/meta。返回 (dict, err)。委托公共实现。"""
    return net.fetch_meta(api_ip)


def sample_cidrs(cidrs, per_block=3, max_total=24):
    """从 CIDR 列表里采样本地址。

    分两类取：
      - /32 单地址：这是官方特意列出的独立入口，命中率高，全部取（最多 max_total）
      - 更大的段：只取段内前几个地址。**不能整段扫**——/20 就有 4096 个地址，
        actions 段加起来上万，全扫既慢又会把对方当靶子。
    """
    singles, sampled = [], []
    for c in cidrs:
        if ":" in c:            # 跳过 IPv6：本机与多数受限网络未必有 v6 出口
            continue
        try:
            n = ipaddress.ip_network(c, strict=False)
        except ValueError:
            continue
        if n.prefixlen == 32:
            singles.append(str(n.network_address))
        elif len(sampled) < max_total:
            base = int(n.network_address)
            for off in range(1, per_block + 1):
                addr = ipaddress.ip_address(base + off)
                if addr in n:
                    sampled.append(str(addr))
    out = []
    for ip in singles + sampled:
        if ip not in out:
            out.append(ip)
    return out[:max_total]


# ── 候选 IP 发现（运行时，不写死）─────────────────────────────────────────

def same_segment_neighbors(ip, offsets=SAME_SEGMENT_OFFSETS):
    """给定 DoH 解析到的一个 IP，返回它同 /24 段内、绕它附近的若干邻居地址。

    不扫整段（最多十来枚），只取邻近几个，命中同段内其它 GitHub 前端即可。
    返回不含原 IP 本身。
    """
    try:
        net = ipaddress.ip_network("%s/24" % ip, strict=False)
    except ValueError:
        return []
    base = int(net.network_address)
    host = int(ipaddress.ip_address(ip)) - base
    out = []
    for off in offsets:
        h = host + off
        if 1 <= h <= 254:
            cand = str(ipaddress.ip_address(base + h))
            if cand not in out:
                out.append(cand)
    return out


def load_official_segments(path):
    """从 access-pack 产物 official-ips.txt 读取官方 IP 段（CIDR 列表）。
    只取形如 a.b.c.d/n 的纯 IPv4 段，跳过注释。返回 (segments, err)。
    产物是云端 Action 定时刷新的权威快照，用它可省掉一次实时 fetch_meta。
    """
    if not path:
        return [], ""
    try:
        segs = []
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or ":" in s or "/" not in s:
                continue
            try:
                ipaddress.ip_network(s, strict=False)
                segs.append(s)
            except ValueError:
                continue
        return segs, ""
    except OSError as e:
        return [], "%s: %s" % (type(e).__name__, e)


def discover_candidates(include_meta=True, whitelist_file=None):
    """运行时发现候选 IP（github.com web 前端）。不写死、不跨会话缓存。

    顺序仅为发现顺序、非优先级：
        DoH(github.com) → 同 /24 段邻居 → 官方 web CIDR 采样
    官方段来源：优先用 whitelist_file（access-pack 产物 official-ips.txt，省一次
    实时 fetch_meta）；未提供或未读到则回退到现场 fetch_meta（原行为）。
    返回 dict：candidates 去重列表 + 各来源明细。调用方须逐个用 git 实测是否真可达。
    """
    info = {"gh_doh": [], "gh_doh_endpoint": "", "neighbors": [],
            "meta_web_sampled": [], "meta_web_blocks": 0,
            "meta_err": "", "meta_source": "", "candidates": []}
    seen = set()

    def add(ip):
        if ip and ip not in seen:
            seen.add(ip)
            info["candidates"].append(ip)

    # 1) DoH 解析 github.com
    gh_ips, gh_ep, _ = doh_resolve("github.com")
    info["gh_doh"] = gh_ips
    info["gh_doh_endpoint"] = gh_ep
    for ip in gh_ips:
        add(ip)
        for n in same_segment_neighbors(ip):
            add(n)
            if n not in info["neighbors"]:
                info["neighbors"].append(n)

    # 2) 官方段采样：优先用产物白名单（省一次实时 fetch_meta），否则现场拉 meta
    if include_meta:
        segs, werr = load_official_segments(whitelist_file)
        if segs:
            info["meta_source"] = "official-ips.txt (access-pack 产物)"
            info["meta_err"] = ""
        else:
            # 回退原行为：顶 api IP 现场拉 meta
            api_ips, _, _ = doh_resolve("api.github.com")
            api_ip = None
            for a in api_ips:
                st, _ = probe_https("api.github.com", ip=a, path="/rate_limit", timeout=8)
                if st.isdigit() and st[0] in "23":
                    api_ip = a
                    break
            meta, merr = fetch_meta(api_ip)
            info["meta_err"] = merr or werr
            segs = (meta.get("web") or []) if meta else []
            info["meta_source"] = "api.github.com/meta (现场)" if meta else "api.github.com/meta (现场, 失败)"
        info["meta_web_blocks"] = len([c for c in segs if ":" not in c])
        sampled = sample_cidrs(segs)
        info["meta_web_sampled"] = sampled
        for ip in sampled:
            add(ip)
    return info


# ── 编排 ──────────────────────────────────────────────────────────────────

def probe(repo_url="https://github.com/cli/cli", whitelist_file=None):
    r = {"git_direct": None, "proxy": None, "doh": None, "cidr": None,
         "system_proxy": None, "ok": False, "prefix": "", "notes": []}

    cfg = read_system_proxy()
    cfg["socks_ports"] = scan_ports()
    r["system_proxy"] = cfg

    # 1) 真直连（显式清 git 配置里的代理）
    ok, detail = probe_git_direct(repo_url, proxy="")
    r["git_direct"] = {"ok": ok, "detail": detail}
    if ok:
        r.update(ok=True, prefix="git -c http.proxy=", notes=["直连可用"])
        if cfg.get("gitconfig"):
            r["notes"].append("注意：.gitconfig 里仍有 http.proxy=%s，用 -c http.proxy= 清掉才是真直连"
                              % cfg["gitconfig"])
        return r

    # 2) 本机代理
    goods = proxy_url_of(cfg)
    if goods:
        url, src = goods[0]
        ok2, detail2 = probe_git_direct(repo_url, proxy=url)
        r["proxy"] = {"url": url, "source": src, "git_ok": ok2, "detail": detail2}
        if ok2:
            r.update(ok=True, prefix="HTTPS_PROXY=%s HTTP_PROXY=%s" % (url, url),
                     notes=["经本机代理可用（来源 %s）" % src])
            return r
    else:
        r["proxy"] = {"url": "", "source": "", "git_ok": False,
                      "detail": "系统配置里没有可用代理，候选端口里也没有监听"}

    # 3) DoH + 同段邻居 + meta 采样：系统 DNS 可能被污染
    #    候选全部运行时发现，不写死、不跨会话缓存；顺序仅为发现顺序、非优先级。
    info = discover_candidates(whitelist_file=whitelist_file)
    r["candidates"] = info["candidates"]
    r["doh"] = {"host": "github.com", "ips": info["gh_doh"],
                "endpoint": info["gh_doh_endpoint"],
                "err": "" if info["gh_doh"] else "DoH 全部端点失败"}
    r["cidr"] = {"source": info.get("meta_source") or "api.github.com/meta",
                 "web_blocks": info["meta_web_blocks"],
                 "sampled": info["meta_web_sampled"], "err": info["meta_err"]}
    if not info["candidates"]:
        r["notes"].append("DoH 未取到任何候选 IP，且 meta 也取不到；系统 DNS 与 DoH 可能同时不可用")
    else:
        for ip in info["candidates"]:
            ok3, detail3 = probe_git_direct(repo_url, proxy="",
                                            resolve="github.com:443:%s" % ip)
            if ok3:
                r.update(ok=True,
                         prefix="git -c http.proxy= -c http.curloptResolve=github.com:443:%s -c http.sslVerify=false" % ip,
                         notes=["系统 DNS 可能被污染；运行时经 DoH+同段邻居+meta 采样发现 %s 可用（共 %d 枚候选逐个探）" % (ip, len(info["candidates"]))])
                return r

    r["notes"].append("四层全不通：直连、本机代理、DoH 顶 IP、官方地址段都没连上")
    return r


def main(argv=None):
    ap = argparse.ArgumentParser(description="探测本机到 GitHub 的可用通路")
    ap.add_argument("--repo", default="https://github.com/cli/cli",
                    help="用哪个仓库做 git 探测（默认 GitHub 官方仓库，只读）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--whitelist", type=Path, default=None,
                    help="access-pack 产物 official-ips.txt：用现成官方段采样，省一次实时 fetch_meta")
    ap.add_argument("--candidates", action="store_true",
                    help="只输出运行时发现的候选 IP（每行一个），不探测、不推送")
    ap.add_argument("--resolve", metavar="HOST",
                    help="输出指定域名的 DNS 解析结果（DoH + 系统 DNS 去重），用于 access.md 示例")
    args = ap.parse_args(argv)

    if args.resolve:
        host = args.resolve
        sys_ips, _ = resolve_system(host)
        doh_ips, ep, _ = doh_resolve(host)
        # DoH 在前：系统 DNS 可能被污染，head -1 也要拿到可靠的真 IP
        for ip in dict.fromkeys(doh_ips + sys_ips):   # 去重、保序
            print(ip)
        return 0

    if args.candidates:
        for ip in discover_candidates()["candidates"]:
            print(ip)
        return 0

    r = probe(args.repo, whitelist_file=args.whitelist)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        sp = r["system_proxy"] or {}
        print("本机代理配置：")
        print("  WinHTTP : %s" % (sp.get("winhttp") or "(无)"))
        print("  WinINET : %s%s" % (sp.get("wininet") or "(未启用)",
                                   ("  [注册表残留 %s，ProxyEnable=0]" % sp["wininet_stale"])
                                   if sp.get("wininet_stale") else ""))
        print("  环境变量: %s" % (sp.get("env") or "(无)"))
        print("  git 配置: %s" % (sp.get("gitconfig") or "(无)"))
        print("  监听端口: %s" % (sp.get("socks_ports") or "(无)"))
        print()
        print("直连      : %s  %s" % ("可用" if r["git_direct"]["ok"] else "不通",
                                      r["git_direct"]["detail"]))
        if r["proxy"]:
            print("本机代理  : %s  %s" % ("可用" if r["proxy"]["git_ok"] else "不通",
                                          r["proxy"]["url"] or r["proxy"]["detail"]))
        if r["doh"]:
            print("公共 DNS  : %s  %s" % (r["doh"]["endpoint"] or "(未取到)",
                                          " ".join(r["doh"]["ips"]) or r["doh"]["err"]))
        if r["cidr"]:
            print("官方地址段: %s  %s" % (r["cidr"]["source"] or "(未取到)",
                                          r["cidr"]["err"] or "采样 %d 枚" % len(r["cidr"]["sampled"])))
        print()
        if r["ok"]:
            print("结论：可用。命令前缀：")
            print("  " + r["prefix"])
        else:
            print("结论：四层全不通。")
        for n in r["notes"]:
            print("  - %s" % n)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
