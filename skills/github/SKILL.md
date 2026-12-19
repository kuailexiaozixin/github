---
name: github
description: "GitHub 全场景技能（统一入口，含 12 个子技能）。覆盖国内网络下访问与克隆、推送与认证、仓库运维主线、分支库（fork）的建与跟、Projects 看板、Codespaces 云端环境、开源项目搜索筛选、agent 技能管理、gh 自身的登录配置与扩展、浏览器打不开 GitHub 时的系统代理/DNS/hosts 诊断与修复。触发关键词：访问 GitHub、克隆仓库、git clone 慢/失败、克隆慢/提速/性能诊断/跑不动/不稳、下载 GitHub 文件、GitHub 网络不通、push/推送、git push 失败、多IP推送、GitHub 认证、gh auth、gh 命令、GitHub 维护、处理 issue、分诊、管理 PR、合并 PR、CI 失败、发布 release、上传产物、安全告警、Dependabot、ruleset、fork、分支库、上游同步、gh repo sync、看板、Project 排期、codespace、云端开发环境、搜开源项目、开源项目推荐、github搜索、/github-search、gh skill、技能管理、技能市场、安装技能、浏览器打不开 GitHub、无法访问 GitHub 网站、恢复浏览器访问、修复访问、gh 报错、gh 命令失败、unknown JSON field、gh 报错诊断、GitHub Actions、workflow 文件、写 workflow、CI 配置、yml 工作流、reusable workflow、composite action、pull_request_target、CodeQL、GitHub Pages、静态站点、发布源、deploy-pages、自定义域名、CNAME、域名接管。"
---

# GitHub 全场景技能

统一入口：把请求分派到正确的子技能。命令、参数、出口判据、环境读数都不在本文件，分别在子技能、脚本与 `references/`。这是索引，不是操作手册。

## 1 分派：十二选一，命中即停

按请求要产出的东西选**一个**子技能，不要同时打开两份：

| 要做什么 | 子技能 |
|---|---|
| 拿代码/仓库/文件、克隆/下载慢或中断、跑不动/不稳、修"浏览器打不开 GitHub" | `github-access/SKILL.md`（性能诊断与提速见其 §6.5）|
| 交代码（push、打 tag、核对远端收到） | `github-push/SKILL.md` |
| 管已有仓库（issue、PR、CI、release、设置、安全告警） | `github-ops/SKILL.md` |
| 在别人仓库上长期改动（建 fork、跟上游） | `github-fork/SKILL.md` |
| 排期、立项、看板推进 | `github-project/SKILL.md` |
| 云端环境（codespace 建/连/端口/账单） | `github-codespace/SKILL.md` |
| 找项目（"有没有现成的开源 xx"） | `github-search/SKILL.md` |
| 装配 agent 技能（安装/发布/更新 skills） | `github-skill/SKILL.md` |
| 动 gh 自身（登录、scope、凭证助手、别名、扩展）与账号级对象（gist、密钥） | `github-cli/SKILL.md` |
| 写/改/审 workflow 文件 | `github-actions/SKILL.md` |
| 发布静态站点（Pages、域名与防接管） | `github-pages/SKILL.md` |
| 命令已报错要诊断与恢复 | `github-failsafe/SKILL.md` |

技能仓库发布归 `github-skill`（虚拟文件树经 worktree 构建、push 与 publish 两步不互相替代、假绿判据等细节见该子技能）；npm 包发布走 `github-ops` §5.5。

子技能之间**允许命令重叠**——每份都要能独立读完一条主线；重叠处各写自己的出口判据，不设"权威在哪份"。

**出口**：打开目标子技能，从其第 0/1 步开始。判不出属于哪层时，问用户一句"要拿还是交、要结果还是要环境"再回到本步。

## 2 跨层任务按数据依赖串联

一个请求横跨多个子技能时，顺序由数据依赖定、不由偏好定。常见链：拉到本地改完再交（access → push → ops）；找到候选再验（search → access → search 核质量）；建完仓库挂看板（ops → project）；在别人仓库长期改动（fork 建库并纠正默认远端 → fork 跟上游 → push 交付 → 提回上游转 ops）。前一步出口判据满足才进下一步，不满足就停原地解决。

## 3 自检：按场景分级，不搞一刀切

**不要假定"上次能连这次也能"，但也不必每个任务都探。** 自检强度随任务对网络的依赖程度分级：

| 场景 | 自检要求 |
|---|---|
| **写操作**（push/publish/release/上传产物） | **必做**，且强制重探。直接用 `push_with_probe.py`（探测→选路→推送→核对远端一步到位，内部清缓存、按 verdict 拼命令、顶 IP 前做 git 版本硬门），不必手动读 JSON 再拼 `-c`。bash 环境用 `push_repo.sh`。写前核对凭证 scope（`github-push` 第 1 步）。 |
| **读操作但依赖网络**（clone/拉取文件/gh api 查询） | 连接失败时才探；直接用 `probe_github_oneclick.py` 按 verdict 选通路（verdict=topip 时输出已带 `probe_github_net.py` 的候选 IP，不必二次调用）。同一进程内读阶段复用 5 分钟缓存。 |
| **纯本地/离线**（写 workflow 文件、审 yml、改本地文档、整理已抓取内容） | **不自检**——不碰网络。 |

因此第 1 节的"命中即停"与本节不冲突：自检不是无条件前置，而是**进入依赖网络的子技能后、按上表决定强度**。脚本与降级链见 `github-push/scripts/probe_github_oneclick.py`、`push_with_probe.py`、`push_repo.sh` 及 `github-push/SKILL.md` 第 2 步。当前通路、端口、版本、凭证读数均为易变快照，集中在 `references/environment.md`，仅作历史理解，不作当前状态。

## 红线

- 破坏性动作（force push、删远端分支/仓库/release、`gh repo sync --force`）执行前向用户确认，说明会丢什么。
- 不用 `--no-verify` 绕钩子；不在智能体会话执行 `gh auth token` 或 `gh auth status -t`。
- 凭证值不打印、不写仓库或工作区、不在子任务间传阅。
- 取内容前先判是否需要落盘：只读/只查结构走免克隆读（github-access 第 4 步），不下载整仓；只需部分目录走稀疏+精准（第 3 步），不默认全量。真正要本地跑/改/提交、或要跑完整测试套件时才落盘，按用途选最小范围。全量克隆在国内链路慢且易中断，落盘内容还要承担清理成本。

## 参考文件职责

- `references/environment.md`：环境与凭证的历史实测读数，兼「正文易变读数登记」（gh 版本/安装/哈希/端口/日期戳集中收纳，正文不内联；整体更新只改这里，非当前状态）。
- `references/access.md`：网络数据（按 host 的 IP 表、镜像/代理状态、重测脚本）。
- `references/network-repair.md`：浏览器打不开 GitHub 时的系统配置层诊断与修复全流程（WinINET/DNS/hosts/WinHTTP，含 repair_github_net.py 与回滚流程），从 github-access §7 下沉。
- `references/access-pack.md`：云端 Action 定时生成「国内视角 GitHub 访问资料包」的设计方案、产能清单与**本地消费方式**；实现为仓库根 `.github/workflows/update-hosts.yml` 加 `scripts/generate_hosts.py`、`scripts/domains.json`、`scripts/_net_common.py`（DoH/meta 公共原语，probe/repair/generate 共用），产出在 `output/`（hosts、known_hosts、官方 IP 与域名清单等）。要判断某产物怎么用（SSH 防中间人 / 官方段白名单校验 / commit 验签 / 订阅）读该文件第七、八节。
- `references/ops.md`、`references/push.md`、`references/search.md`：运维、推送、搜索主线的论证来源，只答"阈值与取舍为什么这样定"；命令在对应子技能正文。
