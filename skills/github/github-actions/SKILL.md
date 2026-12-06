---
name: github-actions
description: "GitHub Actions 工作流写侧子技能——只依赖官方工具链，workflow 文件怎么写好、写安全、写省钱。覆盖 workflow 骨架与触发器、成本与性能纪律（timeout-minutes、concurrency、paths 过滤、matrix、缓存、浅检出）、复用治理（reusable workflow 与 composite action 的选型判据）、安全纪律（最小权限、SHA 锁定、危险触发器、模板注入防护、secrets 处置与 OIDC）、校验只依赖官方能力（推送解析、gh workflow、CodeQL actions 分析）。触发关键词：GitHub Actions、workflow 文件、写 workflow、CI 配置、yml 工作流、reusable workflow、composite action、matrix、concurrency、timeout-minutes、pull_request_target、GITHUB_TOKEN 权限、模板注入、工作流安全、CodeQL。"
---

# GitHub Actions 工作流写侧（actions）

这条线负责 workflow 文件本身：写新工作流、改老工作流、评审别人提交的工作流。跑起来之后的排 CI 与查日志是另一条线（github-ops 第 4 步）；跑命令报错走 github-failsafe。分界一句话：**文件在生产者手里（要写/改/审 yml）在本线，文件已经推上去、要看运行结果在 github-ops**。

本线的 YAML 键与行为取自 GitHub Actions 官方语法与官方文档，校验只依赖官方能力。

## 1 workflow 骨架与触发器

**输入**：要自动化的场景（CI、发布、定时、手动）。

```yaml
name: ci                          # 给 job/step/workflow 都起名，日志里靠它定位
on:
  push:
    branches: [main]
    paths: ["src/**", ".github/workflows/**"]   # 路径过滤：改 README 不跑整条管道
  pull_request:
    branches: [main]
  workflow_dispatch:              # 留手动入口，配合 gh workflow run 用
  schedule:
    - cron: "0 3 * * 1"           # 注意是 UTC
permissions: {}                   # 工作流级先清零，需要的权限在 job 级单独给
concurrency:
  group: ci-${{ github.ref }}     # 同分支同工作流只跑最新
  cancel-in-progress: true        # PR 工作流取消被取代的旧运行；部署类绝不取消（排队）
jobs:
  test:
    runs-on: ubuntu-latest
    timeout-minutes: 10           # 每个 job 必设：挂死的 job 不设会跑满 6 小时
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false   # 不需要 git push 就关掉凭证持久化
          fetch-depth: 1               # 浅检出
```

**出口**：`on` 的触发与实际场景一致；每个 job 都有 `timeout-minutes` 与明确的 `runs-on`；`permissions` 有意识设过而不是默认。

## 2 成本与性能纪律

- **timeout-minutes 每 job 必设**，取该 job 历史耗时上限的富余值，不设默认 360。
- **concurrency 分场景**：PR/CI 用 `cancel-in-progress: true`；部署/发布工作流绝不取消，让它们排队（省略 cancel-in-progress）。
- **触发面收到最小**：`paths`/`paths-ignore`、`branches` 过滤；定时任务想清楚必要性。
- **matrix 有意识设计**：跨版本/OS 组合按真实支持矩阵取，不为 coverage 凑组合；独立 job 并行，只在真依赖处用 `needs:`。
- **缓存**：优先用 setup 类 action 自带缓存（如 setup-node 的 `cache: npm`），精细控制用 `actions/cache`，key 用 lockfile 哈希（`hashFiles('**/package-lock.json')`）；**发布/签名工作流禁用一切缓存**（防制品投毒从缓存路径进来）。
- **产物设 `retention-days`**，不养默认 90 天的日志债。

## 3 复用与治理

**选型判据**：整条管道跨仓库复用 → reusable workflow（`workflow_call`，调用端 `uses: owner/repo/.github/workflows/x.yml@<SHA>`）；只是几个步骤复用 → composite action。超过一层嵌套条件或一份 400 行的 yml 就是拆分信号。

- shell 逻辑超过几行放进独立脚本文件，workflow 里只留 `./script.sh`——内联脚本没法本地跑、没法 lint。
- 复用 workflow 传 secrets 要**显式逐个传**（`secrets: token: ${{ secrets.TOKEN }}`），不用 `secrets: inherit`（把全部密钥无差别灌进去）。
- `.github/workflows/` 目录挂 CODEOWNERS，改工作流的 PR 让平台负责人审。
- 自己写的 action 走语义化版本 tag；第三方引用见第 5 步的锁定纪律。

## 4 上下文与 secrets：注入防护

`${{ }}` 展开发生在 shell 之前——把不可信值（PR 标题、分支名、commit message）直接插进 `run:` 等于让人写你的 shell：

```yaml
# 错：PR 标题里塞 `rm -rf` 会被当 shell 执行
- run: echo "${{ github.event.pull_request.title }}"
# 对：经 env 中转，值只作为数据到达
- run: echo "$TITLE"
  env:
    TITLE: ${{ github.event.pull_request.title }}
```

- secrets 不进 workflow 级 `env`（会暴露给同 job 所有步骤），步骤级按需传；自研 action 里非 GitHub 管理的敏感值用 `echo "::add-mask::$VALUE"` 掩码。
- 消除静态凭证：云端与 registry 发布用 OIDC 短期令牌（npm Trusted Publishing 一类的配置见 github-ops 第 5.5 节）；实在消不掉的不硬编码、定期轮换。
- 用 GitHub 官方 actions 优先；第三方 action 先读源码再引用。

## 5 引用锁定与危险触发器（安全红线）

- **第三方 action 一律锁 SHA**：`uses: owner/action@<完整commit sha>`，版本号写在行尾注释里，用 Dependabot 负责升版。只锁 `@v1` 等可变 tag 等于没锁——历史上多起事故（tag 被指向恶意提交）里锁 SHA 的仓库全部幸免。
- **`pull_request_target` 默认当特权触发器对待**：它以 base 分支权限跑、且天然能拿到 fork 的代码，几乎总被用错。fork PR 场景改用普通 `pull_request` + 人工审批，或拆两段 workflow。
- **`workflow_run` 同理慎用**：能用 `workflow_call` 复用就不要用它桥接。
- 检出代码永远用完整 commit SHA，不用 PR 编号、分支名这类可变引用。
- 公共仓库不用自托管 runner；必须用时临时化、限网、不存敏感数据。
- 生产部署走 environment + 必需审批人。

## 6 校验（只依赖官方能力）

workflow 文件的校验分两道，都不需要额外装工具：

- **语法层**：GitHub 在 workflow 文件推送/触发时解析 YAML，语法与表达式错误会在 Actions 页的运行详情里报错并拒绝执行。所以推一个只含 workflow 改动的提交、看它能否被识别，是最便宜的语法验证；本地写完可用 `gh workflow list`（推后能列出即被识别）间接确认。
- **安全层**：官方 CodeQL 代码扫描支持分析 workflow 文件（配置 `language: actions`），能检出注入与危险触发器类问题，作为必需检查接入后不干净不合并；配置入口在仓库安全设置，扫描结果在 Security 页看。

**出口**：改动推送后 `gh workflow list` 能看到该 workflow、首次运行无 YAML 报错；接了 CodeQL 的仓库扫描无 high 及以上发现。

## 7 排障衔接

workflow 已推上去要查为什么失败：`gh run view <run-id> --log-failed` 起步，完整流程与出口在 github-ops 第 4 步；`gh workflow run` 报 422（无 workflow_dispatch 触发器）这类命令层错误按 github-failsafe 处置——那是写侧要修的信号：给 workflow 补 `workflow_dispatch:` 再推。

## 红线

- 第三方 action 不锁 SHA 不进仓库；`pull_request_target`/`workflow_run` 引入前必须给出"为什么普通触发器不够"的理由。
- `permissions: {}` 起步是默认，逐 job 白名单是例外，例外要能一句话说清用途。
- 不可信上下文值不直接插 `run:`/`env:` 之外的任何执行位置。
- 发布与签名工作流禁用一切缓存。
- 官方扫描不干净不合并，不因"本地跑得通"跳过发现。
