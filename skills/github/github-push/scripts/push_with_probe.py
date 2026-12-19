# -*- coding: utf-8 -*-
"""探测→选路→推送一步到位（写操作默认强制重探，消除 verdict 到命令的人肉衔接）。

用法:
    python push_with_probe.py <repo本地目录> [分支] [--dry-run]
        <repo本地目录>  Git 仓库根目录（绝对路径）
        [分支]          默认 main
        --dry-run       只打印将要执行的命令与选路依据，不真的 push

设计（对应 github 技能批判 1/2/4）：
  1. 直接复用 probe_github_oneclick.probe() 的 verdict，由脚本拼出完整 push 命令，
     Agent 不必读 JSON 再手拼 -c http.proxy=...（"最后一公里"自动化）；
  2. 写操作天然强制 no-cache —— 先把 probe 的进程内缓存清掉再探，绝不拿过期的读探测结果；
  3. 顶 IP 通路用 git 版本硬门：http.curloptResolve 需 git>=2.55，版本不够就报错换路，
     不静默退回坏 DNS。
凭证不打印、不写文件：push 走 git 自身的 credential 助手（gh auth 已登录），
脚本只从环境/注册表读 token 用于可选 extraheader，失败不回显 token。
"""
from __future__ import annotations

import argparse
import base64
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import probe_github_oneclick as probe_mod  # noqa: E402


def _git_version_ok_for_curlopt_resolve() -> tuple[bool, str]:
    """批判4：顶 IP 用 http.curloptResolve，需 git>=2.55；不够则给出硬门。"""
    try:
        r = subprocess.run(["git", "--version"], capture_output=True, text=True, timeout=8)
        m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", r.stdout)
        if not m:
            return False, "无法解析 git 版本"
        major, minor = int(m.group(1)), int(m.group(2))
        ok = major > 2 or (major == 2 and minor >= 55)
        return ok, f"git {major}.{minor}.{m.group(3) or 0}"
    except Exception as exc:
        return False, f"git --version 失败: {exc}"


def _token() -> str:
    """只读环境或注册表用户环境变量，绝不打印。"""
    tok = os.environ.get("GITHUB_TOKEN", "")
    if tok and tok not in ("None", "null"):
        return tok
    if sys.platform == "win32":
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment")
            v, _ = winreg.QueryValueEx(k, "GITHUB_TOKEN")
            if v and v not in ("None", "null"):
                return str(v)
        except Exception:
            pass
    return ""


def _git_prefix(verdict: str, out: dict) -> list[str]:
    """按 verdict 返回 git -c 前缀（不含 push 本身）。"""
    port = out.get("open_proxy_port")
    if verdict in ("direct", "git-direct-only"):
        # 真直连：显式清掉全局代理残留
        return ["-c", "http.proxy="]
    if verdict == "proxy":
        return ["-c", f"http.proxy=http://127.0.0.1:{port}"]
    if verdict == "topip":
        ips = out.get("top_ip_candidates") or []
        if not ips:
            raise RuntimeError("verdict=topip 但无候选 IP")
        ok, ver = _git_version_ok_for_curlopt_resolve()
        if not ok:
            raise RuntimeError(f"顶 IP 需要 git>=2.55（当前 {ver}），请升级 git 或改用代理")
        return ["-c", "http.proxy=", "-c", f"http.curloptResolve=github.com:443:{ips[0]}"]
    raise RuntimeError(f"verdict={verdict}，无可用通路")


def main() -> int:
    ap = argparse.ArgumentParser(description="探测→选路→推送一步到位（写操作默认强制重探）")
    ap.add_argument("repo_dir", help="Git 仓库根目录（绝对路径）")
    ap.add_argument("branch", nargs="?", default="main", help="分支，默认 main")
    ap.add_argument("--dry-run", action="store_true", help="只打印选路依据与命令，不 push")
    args = ap.parse_args()

    # 批判2：写操作强制 no-cache —— 清掉进程内缓存再探。
    probe_mod._cache.update(at=0.0, out=None)
    out = probe_mod.probe()
    verdict = out["verdict"]
    print(f"[probe] verdict={verdict}  hint={out['hint']}  cache={out['cache']}")

    if verdict == "none":
        print("[FAIL] 三条通路均不可达，把失败原文交用户")
        return 3

    try:
        prefix = _git_prefix(verdict, out)
    except RuntimeError as exc:
        print(f"[FAIL] {exc}")
        return 4

    cmd = ["git"] + prefix + ["push", "origin", args.branch]
    shown = " ".join(cmd)
    print(f"[plan] {shown}")

    # 可选 token：仅在环境/注册表有值时用 extraheader（不拼进 URL、不回显）
    tok = _token()
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    if tok:
        b64 = base64.b64encode(f"x-oauth-basic:{tok}".encode()).decode()
        # 插到 git 与 push 之间（extraheader 属于 -c 传输配置）
        cmd = ["git"] + prefix + [f"-c", f"http.https://github.com/.extraheader=AUTHORIZATION: basic {b64}", "push", "origin", args.branch]
        print("[plan] 凭证走 extraheader（值不回显）")

    if args.dry_run:
        print("[dry-run] 未执行 push")
        return 0

    repo = Path(args.repo_dir).resolve()
    if not (repo / ".git").exists():
        print(f"[FAIL] 不是 Git 仓库: {repo}")
        return 2
    try:
        r = subprocess.run(cmd, cwd=str(repo), env=env, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        print("[FAIL] push 超时（300s）")
        return 5
    if r.returncode != 0:
        print("[FAIL] push 失败:")
        print((r.stderr or r.stdout or "")[-2000:])
        return 1

    # 批判1：推送后核对远端真的收到（不靠 push 的退出码自证）
    ls = subprocess.run(["git"] + prefix + ["ls-remote", "origin", f"refs/heads/{args.branch}"],
                        cwd=str(repo), env=env, capture_output=True, text=True, timeout=60)
    local_sha = subprocess.run(["git", "rev-parse", args.branch], cwd=str(repo),
                               capture_output=True, text=True, timeout=10).stdout.strip()
    remote_sha = (ls.stdout or "").split()[0] if ls.stdout and ls.stdout.split() else ""
    if local_sha and remote_sha == local_sha:
        print(f"[OK] 远端已收到 {args.branch} = {local_sha[:12]}（防假绿通过）")
        return 0
    print(f"[WARN] push 返回成功但远端 SHA 不一致: local={local_sha[:12]} remote={remote_sha[:12]}")
    return 6


if __name__ == "__main__":
    sys.exit(main())
