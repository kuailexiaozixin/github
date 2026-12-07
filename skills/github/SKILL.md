---
name: github
description: "GitHub 全场景技能（统一入口，含 12 个子技能）。覆盖国内网络下访问与克隆、推送与认证、仓库运维主线、分支库（fork）的建与跟、Projects 看板、Codespaces 云端环境、开源项目搜索筛选、agent 技能管理、gh 自身的登录配置与扩展、浏览器打不开 GitHub 时的系统代理/DNS/hosts 诊断与修复。触发关键词：访问 GitHub、克隆仓库、git clone 慢/失败、下载 GitHub 文件、GitHub 网络不通、push/推送、git push 失败、多IP推送、GitHub 认证、gh auth、gh 命令、GitHub 维护、处理 issue、分诊、管理 PR、合并 PR、CI 失败、发布 release、上传产物、安全告警、Dependabot、ruleset、fork、分支库、上游同步、gh repo sync、看板、Project 排期、codespace、云端开发环境、搜开源项目、开源项目推荐、github搜索、/github-search、gh skill、技能管理、技能市场、安装技能、浏览器打不开 GitHub、无法访问 GitHub 网站、恢复浏览器访问、修复访问、gh 报错、gh 命令失败、unknown JSON field、gh 报错诊断、GitHub Actions、workflow 文件、写 workflow、CI 配置、yml 工作流、reusable workflow、composite action、pull_request_target、CodeQL、GitHub Pages、静态站点、发布源、deploy-pages、自定义域名、CNAME、域名接管。"
---

# GitHub 全场景技能

围绕 GitHub 的任务入口。本文件只做一件事：把请求送到正确的子技能，并说明这份技能集合是在什么环境前提下实测出来的。命令、参数、出口判据全部在子技能里，本文件不含命令。

## 前置准备（只列材料）

- 一份 `gh` 可执行文件的路径（本机 `gh` 不在 PATH，取法见 `github-push/SKILL.md` 第 0 步）
- 一份凭证（三种来源与各自权限见下面第 3 步）
- 一句话任务描述，或一个 issue / PR / 仓库链接

## 1 判定任务落在哪一层

**输入**：用户的请求原文。

**动作**：按请求要产出的东西选一个子技能，**十二选一分派，命中即停**，不要同时打开两份：

- 要**拿**代码、仓库、单个文件，或反映访问慢/失败，或**修**"浏览器打不开 GitHub"（系统代理/DNS/hosts 配置层）：`github-access/SKILL.md`
- 要**交**代码（push、打 tag、核对远端收到）：`github-push/SKILL.md`
- 要**管**一个已有仓库（issue、PR、CI、release、仓库设置、安全告警）：`github-ops/SKILL.md`
- 要**在别人的仓库上做长期改动**（建 fork、跟上游同步、改动放在自己的分支上）：`github-fork/SKILL.md`
- 要**排期**、立项、看板上把工作项推进到收口：`github-project/SKILL.md`
- 要**云端环境**（codespace 建/连/端口/账单）：`github-codespace/SKILL.md`
- 要**找**项目（"有没有现成的开源 xx"）：`github-search/SKILL.md`
- 要**装配 agent 技能**（安装/发布/更新 skills）：`github-skill/SKILL.md`
- 要动 **gh 自身**（登录、补 scope、配 git 凭证助手、别名、扩展、补全）与**账号级对象**（gist、SSH/GPG 公钥），或**无 gh 时用 git 原生凭证管理器/SSH 把仓库连上**（§6.5）：`github-cli/SKILL.md`
- 要**写/改/审 workflow 文件**（GitHub Actions 工作流的编写、性能与成本、安全纪律、官方校验）：`github-actions/SKILL.md`
- 要**发布静态站点**（GitHub Pages 发布模式、部署 workflow、自定义域名与防接管）：`github-pages/SKILL.md`
- **命令已报错要诊断与恢复**（JSON 字段错、Markdown 正文拼接、HTTP 401/403/404/422 判别、重试纪律）：`github-failsafe/SKILL.md`

技能仓库的发布归 `github-skill`：必须用 `gh skill publish` 建 release，不能只靠 `git push` 了事（会缺规范校验与 release）。**但「不走推送主线」不等于「不 push」**：`gh skill publish` 本身不推代码，流程里仍要先把提交 push 到远端，两者是先后两步、不能互相替代，见 `github-skill` 端到端流程第 ③⑤ 步。 **发布须按 gh skill 要求的 `skills/<name>/` 虚拟文件树结构构建**（用 git worktree 建独立发布树、把本地 root 结构映射进去，**不改动本地技能安装目录结构**，改了会破坏宿主加载；详见 `github-skill` §4 与端到端流程）。

**npm 包发布走 Trusted Publishing（OIDC）**：当仓库包含 npm 包且需自动发布时，`github-ops` 第 5.5 节有完整的 publish.yml 模板 + npmjs.com 配置步骤 + 验证证据。免 token、免 2FA、免网页批准，推 v* tag 即自动发布。2026-11 起 npm 直接 publish 需 bypass-2FA 或 stage 批准；2027-01 后统一走 trusted publishing。

子技能之间**允许命令重叠**，这是有意的设计：每份子技能都要能独立读完一条主线，不靠跳转才成立。所以同一条命令会在两三份文件里出现（例如 `gh repo fork`/`gh repo sync` 同时在 github-ops 的仓库生命周期与 github-fork 的分支库跟进里）。重叠处每份都写自己的出口判据，不写"权威在哪一份"，改命令时按校验脚本一次扫全包，不依赖单点引用。

**产出**：一个子技能文件路径，以及该子技能里要进入的步骤号。

**出口**：打开该文件，从它的第 0 或第 1 步开始执行。在本文件里找不到答案不是问题，答案本就不在这里；判不出属于哪一层时，问用户一句要拿还是交、是要结果还是要环境，再回到本步。

## 2 跨层任务按数据依赖串联

**输入**：第 1 步判出的多个意图。

**动作**：一个请求可能横跨多个子技能，顺序由数据依赖决定，不由偏好决定。常见的四条链：拉到本地改完再交（access 取码、push 交付、ops 发 release）；找到候选再验（search 出榜、access 读文件、search 第 5 步核质量）；建完仓库就挂看板（ops 建库、project 建字段灌卡）；在别人的仓库上长期改动（fork 建库并纠正默认远端、fork 第 4 步跟上游、本地改完由 push 交付、要提回上游转 ops 第 3 步）。前一步的出口判据满足才进下一步，不满足就停在原地解决，不要跳到下游步骤。

**产出**：本次实际要跑的几个子技能及各自步骤范围。

**出口**：每条链的终点子技能自己的收口步通过。

## 3 历史环境读数（只用于理解机制，不得当作当前状态）

> **读法约束**：本节全部是**带日期的历史快照**，记录的是「那天这台机器是什么样」，用于解释「为什么状态会变、为什么必须当场探测」。**不得据此推断当前有没有代理、哪个端口在监听、git 全局配置写了什么、哪个 IP 可用**。任何执行动作一律以第 4.1 节的一键自检脚本与 `git config --global --get http.proxy` 的实际输出为准。历史上出现过的具体值（端口、IP、配置串）都不是默认值，不要照抄进命令。


### 凭证能力边界（写操作前快查；详见 4.3）

| 凭证 | 前缀 | 能力 | 禁止 |
|---|---|---|---|
| 环境变量 GITHUB_TOKEN | gho_ | OAuth（gist,read:org,repo,workflow） | 看板（缺 project scope） |
| 系统钥匙串同账号 | 同 gho_ | 同左 | 同左 |
| 技能根 .env PAT | ghp_ | **零 scope classic，只读** | **一切写操作**（一律 404） |

判别凭证类型**只看前缀**，不要用「X-OAuth-Scopes 为空」判型（零 scope classic 同样返回空）。
标 2026-09-25 的是当天读数，标 2026-11-10 的是复测读数；两者不一致只说明**状态会翻转**，不构成「以哪天为准」的规则。2026-11-11 复测已再次翻转：`http.proxy` 全局配置为空、git 真直连被 reset、顶 IP 候选全不可达、`gh` 直连却可用。所以每趟任务都要重新探测，不要照抄任何一天。

- `gh` 版本以本机 `gh --version` 为准（2026-12-07 实测 2.106.1 (2026-12-04)，由 winget 装的官方 MSI、`Successfully verified installer hash`）。全部子技能的参数与 `--json` 字段取自当前版本机 `--help` 对照；升级后必须对受影响段落重跑 help 对照，不要假设升级后的参数集与文档一致。安装/升级走 winget `GitHub.cli`（`gh` 仍无 `upgrade` 子命令），禁走第三方代理下载，见 `github-cli` §1.5。
- 现役单份 gh 是 winget 的 MSI 安装（`C:\Program Files\GitHub CLI\gh.exe`）；更早 `AppData\Local\Programs\gh\bin` 与 `D:\WPS*\gh\bin` 的两份独立拷贝确已不存在（2026-12-07 核实三处路径均无文件），不再维护，只换现役这一份。PATH 仍分两地说、结论不变：MSI/winget 把 `GitHub CLI` 目录写进用户 PATH，但**已启动的终端（尤其 IDE 内置终端）仍背旧 PATH**，裸敲 `gh` 照样报无法识别。故文档里的 `gh` 仍一律先绑定绝对路径（`C:\Program Files\GitHub CLI\gh.exe`），不是因为它不在 PATH，而是当前 shell 无法判断自己继承的是哪一代 PATH；绑定后两条分支都对，新终端的 `where gh` 仅作辅证、版本以绝对路径版为准。
- 凭证三处：环境变量 `GITHUB_TOKEN` 是 gh 的 OAuth token（前缀 `gho_`，scopes 为 `gist, read:org, repo, workflow`，**不含 `project`**，看板操作会失败，需按 `github-cli` 补 scope）；系统钥匙串同一账号的副本；技能根目录 `github/.env` 里一枚只读 classic PAT（前缀 `ghp_`，读公开仓库与提升 API 额度用）。token 值不打印、不落工作区。
- **凭证能力边界（2026-11-10 复测，任何写操作前必看）**：`.env` 那枚 `ghp_` 是**零 scope** 的 classic PAT，只能读公开仓库，禁止用于建仓、推送、发 release 或任何写操作；把它 export 成 `GITHUB_TOKEN` 后 `GET /user` 照样返回 200，但 `X-OAuth-Scopes` 为空，写端点一律回 404 `Not Found`（GitHub 对无权限资源统一回 404，不是网络故障）。写操作一律用含 `repo` 的环境变量凭证。`X-OAuth-Scopes` 为空**不能**据此判定「细粒度 PAT」：零 scope 的 classic PAT 同样为空；判别凭证类型只看前缀（`ghp_` classic / `github_pat_` 细粒度 / `gho_` OAuth）或 `github-push` 第 1 步的 scope 核对。细粒度 PAT（`github_pat_`）也能建仓，但需 `Administration`(write) 或 `Repository creation`(write) 之一，见 `github-ops` 建库条目。
- 额度实测：匿名 Search 10 次/分钟、Core 60 次/小时；带任一 token 为 Search 30 次/分钟、Core 5000 次/小时；代码域检索匿名直接 401，必须带 token。
- **直连与代理要分开记，不要合成一句「网络可用」。** 2026-11-10 当天读数：`curl` 直连 `github.com`／`api.github.com`／`codeload.github.com` 三个都 000（各挂 5 秒超时），只有 `raw.githubusercontent.com` 回 301；同一时刻 `git ls-remote https://github.com/cli/cli HEAD` **直连可用**、`gh api user` **直连不通**、两者各自挂上 `http://127.0.0.1:7897` 之后都通。**那天的**成因是当时 git 全局配置里有一条 `http.proxy=http://127.0.0.1:7897`，git 因此在走代理、curl 与 gh 不走；**该配置 2026-11-11 复测已不存在**，不要据此推断今天的成因。可保留的方法是「`git 通但 gh 不通` 不代表网络没问题，先查 `git config --global --get http.proxy`」。当天五个候选端口只有 7897 在监听（7890／1080／1081／10808／10809 全 CLOSED）。
- 2026-09-25 那天 `github.com` 与 `api.github.com` 直连都可用、五个代理端口都没监听。两组读数不矛盾，是两天网络状态不同：代理开没开、出口通不通都随当天变，所以每次任务都要按当场探测结果选通路，不要照抄前一天。

## 4 开工前的连通性自检（一条命令，30 秒内）

**不要假定「上次能连所以这次也能」。** 本机一天之内出现过：直连通、直连而 gh 不通、只有代理通、直连代理都不通但顶 IP 通、代理客户端关掉后 git 撞死端口。任何写死的通路都会在某个时刻失效。

### 4.1 一键自检（替代旧的手工三行命令）

一条命令量出「直连 / gh 直连 / 系统代理 / 顶 IP」四条路，输出结构化 JSON，agent 直接读 verdict 走对应通路：

```bash
python <github技能根>/github-push/scripts/probe_github_oneclick.py
# 输出示例：
# {"direct_git": true, "direct_gh": true, "system_proxy": "127.0.0.1:7897",
#  "open_proxy_port": "7897", "top_ip_candidates": [], "verdict": "direct", "hint": "..."}
```

**代理端口不再写死**：脚本先读 Windows 系统代理（注册表 `Internet Settings` 的 `ProxyServer`/`ProxyEnable`），再回退 `HTTPS_PROXY`/`HTTP_PROXY` 环境变量，最后才扫常见端口；顶 IP 候选**当场 DNS 解析 + 连通性探测**，不照抄 access.md 的历史表。

### 4.2 自动降级链（确定性流水线，逐级 5–12s 超时）

verdict 按优先级直接给通路，**不再人工判断「三条互不替代」**：

| verdict | 含义 | 做法 |
|---|---|---|
| `direct` | git 与 gh 都直连通 | 直接干活 |
| `git-direct-only` | git 直连通、gh 不通 | git 直连；gh 挂系统代理（`gh` 不读 git 的 http.proxy） |
| `proxy` | 只有代理通 | 全部挂 `http://127.0.0.1:<open_proxy_port>`（git 加 `-c http.proxy=`，gh 加 `HTTPS_PROXY=`） |
| `topip` | 直连与代理都不通 | git 加 `-c http.curloptResolve=github.com:443:<top_ip_candidates[0]>`；gh 用 curl 顶 IP 取同端点 |
| `none` | 三条各试两轮仍不可达 | 把失败原文交用户，不要继续盲试 |

**降级是顺序的**：`direct → proxy → topip`，每级 5s 无响应就进下一级；某级命中即停。脚本的 `top_ip_candidates` 已把「顶 IP 要当场重测」内置，无需再单独跑 access.md 的探测。

### 4.3 写操作前的凭证快查（对照表，一眼能查）

| 凭证 | 前缀 | 能力 | 允许 | 禁止 |
|---|---|---|---|---|
| 环境变量 `GITHUB_TOKEN` | `gho_` | OAuth，scope=`gist,read:org,repo,workflow` | 读写仓库、push、release | 看板（缺 `project` scope，需按 github-cli 补） |
| 系统钥匙串同账号 | 同上 | 同 gho_ | 同上 | 同上 |
| 技能根 `.env` PAT | `ghp_` | **零 scope classic** | 读公开仓库、提升匿名额度 | **一切写操作**（建仓/push/release 一律 404） |

判别只看**前缀**（`ghp_` classic / `github_pat_` 细粒度 / `gho_` OAuth），**不要**用「X-OAuth-Scopes 为空」判类型——零 scope classic 与无 scope 都返回空。写操作前按 `github-push` 第 1 步核对 scope。

### 4.4 浏览器打不开而命令行能通（或都通不了）

怀疑系统代理/DNS/hosts 配置层问题时，走 `github-access` 第 7 步诊断与修复；细节与 IP 取值见 `references/access.md` 第一/三/四节（**历史表只用于理解机制，取值一律以 4.1 脚本当场输出为准**）。
## 红线

- 破坏性动作（force push、删远端分支、删仓库、删已发布 release、`gh repo sync --force`）执行前须向用户确认，说明会丢什么。
- 不用 `--no-verify` 绕过钩子，不在智能体会话里执行 `gh auth token` 或 `gh auth status -t`。
- 凭证值不打印、不写入仓库或工作区文件、不在子任务之间传阅。

## 参考文件的职责

`references/access.md` 是唯一一份网络数据（按 host 的 IP 表、镜像/代理状态、重测脚本）。`references/ops.md`、`references/push.md`、`references/search.md` 分别是运维、推送、搜索三条主线的论证来源，只回答"阈值与取舍为什么这样定"，命令一律在对应子技能正文里。
