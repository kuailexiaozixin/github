---
name: github-failsafe
description: "gh 命令失败诊断与恢复子技能——横切所有 gh 主线的事件层。当任一 gh 命令报错需要诊断时进入：按七步恢复清单处置错误，覆盖 JSON 字段纠错（含用非法字段探合法字段清单的技巧）、Markdown 正文拼接的 heredoc 模式、权限类错误的判别与处置（404 不是网络故障、凭证 scope 边界）、重试纪律红线。触发关键词：gh 报错、gh 命令失败、unknown JSON field、JSON 字段、HTTP 422、HTTP 403、HTTP 401、GraphQL 报错、命令重试、恢复清单、报错诊断。"
---

# gh 命令失败诊断与恢复（failsafe）

这条线不产生新任务，只在任一 gh 命令失败后接手。所有子技能（ops、push、fork、project……）跑命令报错时都进这里，处置完拿着结论回原主线继续。参数形态取自本机 gh 2.101.0 实测。

## 1 七步恢复清单

**输入**：一条失败命令的完整原文与错误输出。

**动作**：按顺序走，每步判别后要么回到原主线，要么进下一步；**同一命令不换诊断不得重试超过两次**，两次失败还按原样重试就是盲试。

1. **读错误原文**。不要凭"又失败了"行动，错误文本里通常直接写明是字段、分支、权限还是网络。
2. **字段或用法错**（`Unknown JSON field`、`unknown flag`、`accepts at most N arg(s)`）：用第 2 步探出合法清单，修正后重试**一次**。
3. **分支或 PR 创建错**（`Head sha can't be blank`、`No commits between`、`Head ref must be a branch`）：查 `git status`、`git branch --show-current`、`git remote -v`、`git log --oneline <base>..HEAD`——通常是分支没推、base 写错或没有可比较的提交。查清前不要重试。
4. **权限错**（HTTP 401/403、GraphQL permission 类）：按第 4 步判别凭证，确认确实缺权限就停下向用户报告，不要换随机参数重试。
5. **HTTP 422**：查请求形态——`gh api` 的字段类型（第 5 步）、review 评论的 `commit_id`/`path`/`line` 定位参数、`gh workflow run` 的触发器（`does not have 'workflow_dispatch'` 表示该工作流不能手动触发，去读工作流文件而不是重试）。
6. **网络或超时**：换更明确的超时或更窄的请求重试一次；仍失败回网络主线收口，不要在本线连续盲试。
7. **收尾**：每次处置把"错误原文 → 判因 → 动作"记下来；回到原主线时带上修正后的命令。

**出口**：原命令在修正后成功，或判明必须用户介入（权限、确认类）而停下。

## 2 JSON 字段：探合法清单与常见纠错

`--json` 字段名写错时，gh 会报错并**回显全部合法字段**。利用这一点主动探字段：

```bash
gh repo view <owner>/<repo> --json _fields 2>&1   # 故意传非法字段，回显 Available fields 全清单
```

实测（2.101.0）：报 `Unknown JSON field: "_fields"` 后列出该命令全部合法字段；同样适用于 `gh pr view`、`gh issue view` 等。先探清单再改字段，比反复猜快。

实测确认过的字段纠错：

| 写错 | 改用 |
|---|---|
| `defaultBranch` | `defaultBranchRef` |
| `stargazersCount` | `stargazerCount` |
| `merged`（repo view） | `state`、`mergedAt` |
| search 结果里的 `mergedAt` | 用 `closedAt`，或改 `gh pr view` 取 |
| `gh pr view --json stacked` | 无此字段；堆叠信息走 `gh stack view --json`（扩展，见 github-ops 第 3 步） |

搜索过滤的实测分界：`gh search prs --state` 只接受 `open|closed`；要筛已合并用独立的 `--merged` 标志（`gh search prs --merged`），写成 `--state merged` 直接报错。

**出口**：字段清单来自命令回显，不来自记忆；改完先跑一次最小读命令验证。

## 3 Markdown 正文：heredoc 拼接

双引号里的反引号会**先被 shell 执行**再把结果交给 gh——实测 `echo "test: \`echo executed\`"` 输出 `test: executed`。所以含反引号、代码块或 `` `$(...)` `` 的 Markdown 正文不能直接放 `--body "..."`。

单引号 heredoc（`<<'EOF'`）原样保留一切字符，实测反引号与代码块完整无执行：

```bash
gh pr comment <number> --body "$(cat <<'EOF'
正文里的 `code` 与代码块都原样保留。
```ts
const x = true
```
EOF
)"
```

适用范围：`gh pr create/edit/comment`、`gh issue create/edit/comment`、两条 discussion 评论命令同理。与本技能体系另一条规则的分工：**临时短正文用 heredoc，长正文或已有文件用 `--body-file <文件>`**（`gh issue create --body-file report.md`）；注意 `variable`/`secret` 两族没有 `--body-file`，值在文件里用 `< 文件` 喂标准输入。

**出口**：先 `printf '%s\n' "$body"` 本地看一眼拼出的正文再发，防 shell 已经吞了字符。

## 4 权限错误：判别与处置

**第一步永远是分清"没有权限"和"网络不通"**，两者的处置完全不同：

- **HTTP 404 `Not Found`**：GitHub 对无权限资源统一回 404 以防探测，**不是网络故障**。零 scope 的只读 token 做任何写操作都是 404——先查凭证类型与 scope（判别只看 token 前缀与 `gh auth status` 的 scopes），不要换 IP 重连。
- **HTTP 401**：凭证无效或过期，`gh auth status` 看账号还在不在。
- **HTTP 403**：凭证有效但缺 scope 或撞组织 SAML/策略。SAML 过期报 `Resource protected by organization SAML enforcement`，网页侧重授权才能解，`gh auth refresh` 重试无意义。
- **GraphQL 权限错**（如建组织仓库报 `correct permissions to execute CreateRepository`）：真实权限问题，停下向用户报告，不要继续改参数。

**处置边界**：确认缺 scope 时，补 scope 要走浏览器交互的 `gh auth refresh -s <scope>`——无人值守会话里不要发起，把缺什么告诉用户让用户完成。`gh auth status`（不带 `-t`）看 scopes 就够诊断，任何把 token 打进 stdout 的方式都不用。

**出口**：错误归类为"凭证缺权限"且需用户操作时，报告缺的 scope 名与补法后停下；归类为其它（字段、分支、422）则回对应步骤。

## 5 gh api 的字段类型与 422

`gh api` 写操作的 422 多半是字段类型发错：

| 要发 | 写法 |
|---|---|
| 字符串 | `-f/--raw-field name=value`（字面量，不做类型推断） |
| 数字/布尔 | `-F/--field count:=10`、`-F enabled:=true`（`:=` 保类型） |
| 复杂 JSON | `--input payload.json` |

实测要点：需要布尔的端点发 `-f enabled=true` 传的是字符串 `"true"`，常回 422——改 `:=` 或 `--input`。

**出口**：422 消失且响应含预期对象。仍 422 时回第 1 步第 5 条查定位参数，不重复发同一请求体。

## 红线

- 同一命令不换诊断不得重试超过两次；第三轮必须换判因或停下。
- 权限类错误（401/403/GraphQL 权限）确认为真缺权限后立即停下报告，不换参数硬试。
- 无人值守会话不发起 `gh auth refresh`、不执行任何把 token 打进 stdout 的命令。
- 422 类错误先查请求形态再重试，重试时请求体必须与上次不同（改对过）。
