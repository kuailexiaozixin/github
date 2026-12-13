# 环境与凭证读数（历史实测快照）

> **读法约束**：本文件全部是**带日期的历史快照**，记录"那天这台机器是什么样"，用于解释"为什么状态会变、为什么必须当场探测"。**不得据此推断当前有没有代理、哪个端口在监听、哪个 IP 可用、gh 是什么版本**。任何执行动作一律以当场自检输出为准（见 `../SKILL.md` 开工自检）。历史出现过的端口、IP、版本、配置串都不是默认值，不要照抄进命令。

本文件集中收纳所有易变的单次实测信息，方便整体更新；根 `SKILL.md` 与子技能正文不重复这些读数。

## 凭证能力边界（写操作前快查）

| 凭证 | 前缀 | 能力 | 允许 | 禁止 |
|---|---|---|---|---|
| 环境变量 `GITHUB_TOKEN` | `gho_` | OAuth，scope=`gist,read:org,repo,workflow` | 读写仓库、push、release | 看板（缺 `project` scope，需按 `github-cli` 补） |
| 系统钥匙串同账号 | 同上 | 同 gho_ | 同上 | 同上 |
| 技能根 `.env` PAT | `ghp_` | **零 scope classic** | 读公开仓库、提升匿名额度 | **一切写操作**（建仓/push/release 一律 404） |

判别只看**前缀**（`ghp_` classic / `github_pat_` 细粒度 / `gho_` OAuth），**不要**用"X-OAuth-Scopes 为空"判类型——零 scope classic 与无 scope 都返回空。写操作一律用含 `repo` 的环境变量凭证；细粒度 PAT（`github_pat_`）建仓需 `Administration`(write) 或 `Repository creation`(write) 之一。token 值不打印、不落工作区。写操作前按 `github-push` 第 1 步核对 scope。

## 历史环境读数（快照，非当前状态）

- **gh 版本/安装**：实测 2026-12-07 为 2.106.1，winget 官方 MSI、`Successfully verified installer hash`；`gh` 无 `upgrade` 子命令，升级走 winget `GitHub.cli`。命令与 `--json` 字段取自当时 `--help` 对照，升级后须重跑对照。安装见 `github-cli` §1.5。
- **gh 可执行文件**：现役 MSI 装在 `C:\Program Files\GitHub CLI\gh.exe`；早期 `AppData\Local\Programs\gh\bin` 与 `D:\WPS*\gh\bin` 的独立拷贝实测已不存在。因已启动终端（尤其 IDE 内置）常背旧 PATH，文档一律先绑定绝对路径，`where gh` 仅作辅证。
- **网络读数会翻转**：不同日期实测差异极大——有的日期直连全通、代理端口全关；有的日期 git 直连通而 gh 不通、需挂代理；有的日期直连与代理都不通、只有顶 IP 可用；也出现过代理客户端关掉后 git 撞死端口。成因（git 全局 `http.proxy` 配置有无）也在不同日期翻转。**结论：不照抄任何一天的通路，每次任务按当场自检选路。**
- **API 额度**（实测快照）：匿名 Search 10 次/分、Core 60 次/小时；带 token 为 Search 30 次/分、Core 5000 次/小时；代码域检索匿名直接 401，必须带 token。
- **浏览器打不开 GitHub**：怀疑系统代理/DNS/hosts 配置层时走 `github-access` 第 7 步；按 host 的 IP 表、镜像/代理历史状态与重测脚本见 `access.md` 第一/三/四节（历史表只用于理解机制，取值一律以当场自检为准）。

## 正文易变读数登记（集中收纳，正文不内联）

> 正文（各子技能）里凡是会随 gh 升级 / 网络变化 / 复测而变的具体读数，一律登记在此，正文只保留「以当场自检 / `gh --help` / 官方文档为准」的结论与指针。**更新只改本节，不回写正文。** 下文数值均为历史快照，非当前状态。

- **gh 版本读数**：`2.97.0`（早期）、`2.101.0 (2026-09-15)`、`2.106.1`、`2.78.0`（无 `gh skill` 旧版）——版本随 winget 发布递增，正文引用一律写「随 gh 走」。
- **gh 安装位置**：现役 MSI 在 `C:\Program Files\GitHub CLI\gh.exe`；早期 `AppData\Local\Programs\gh\bin` 与 `D:\WPS*\gh\bin` 两份独立拷贝实测已不在磁盘。字节数 `42755384`、SHA-256 前缀 `df050891` 为历史读数。
- **代理端口读数**：历史出现 `7897` 等，**均不可照抄**——每次任务按 `github-push` 第 2 步当场探测。
- **凭证前缀/长度读数**：`GITHUB_TOKEN` 前缀 `gho_`、长度 40；技能根 `github/.env` 那枚 `ghp_` 零 scope（只读）。判别与前缀能力表见上方「凭证能力边界」。
- **命令示例占位日期**（如 ops 的 `reopen` 注释、`--date`、`updatedAt` 筛选）属命令示例，不是读数，留在正文。
- **日期戳论证**（「不同日期通路会翻转」这类）正文保留结论，具体某日读数归本节与 `access.md`。

## 发布技能仓库的实测坑（集中记录，便于更新）

用 `gh skill publish` 发布技能仓库时，以下均为实测踩坑（详见 `github-skill/SKILL.md` 对应步骤）：

- `SKILL.md` 带 UTF-8 BOM → frontmatter 解析失败，报 `missing required field: name / description`；发布前确认首字节是 `---`。
- 发布树根 `.gitignore` 的无锚点规则（如 `pyinstaller/`、`examples/`）会吞掉 `skills/<name>/` 下同名目录，导致 add 后内容不进暂存、commit 显示 nothing to commit；发布树根 `.gitignore` 换极简缓存规则，排除规则留在 `skills/<name>/.gitignore`。
- detached HEAD 下 push 用完整 refname `HEAD:refs/heads/<branch>`；写 `HEAD:<branch>` 报 not a full refname。
- `gh repo create` 不支持 `--topic`（unknown flag）；主题用 `gh repo edit --add-topic` 单独加。
- `gh skill publish --tag` 仍可能交互问 immutable releases，用管道喂 `n`；发布后必须回查远端 tree sha 与 release，不能只看退出码。

## gh 的 `.local/` 本机状态目录

- `gh` 首次运行会在当前工作目录生成 `.local/state/gh/device-id`（36 字节 UUID，本机状态非技能内容），落点随调用时 cwd；在哪个技能目录跑过发布/同步，`.local/` 就冒在哪个目录。
- 技能脚本零读取、登录态走 token，删掉只是下次在该目录跑 gh 时重新生成；`.gitignore` 应登记 `.local/`（本机段），未登记时 `git status` 会一直冒 `?? .local/`。
- 清理时把 `.local/` 整目录移入回收站即可（可恢复），不要提交进任何仓库。
