---
name: github-cli
description: "GitHub CLI 自身运维子技能——装在哪、登录谁、权限够不够、配置对不对、扩展与别名、内置帮助主题，以及账号级对象（gist 与 SSH/GPG 公钥，不挂在任何仓库上那类）。覆盖 gh auth（login/logout/refresh/setup-git/status/switch/token）、gh config（get/set/list/clear-cache）、gh alias（set/list/delete/import）、gh extension（browse/create/exec/install/list/remove/search/upgrade）、gh completion、gh licenses、gh preview、gh copilot、gh co 别名、gh help 的 8 个帮助主题、gh gist（clone/create/delete/edit/list/rename/view）、gh ssh-key 与 gh gpg-key（list/add/delete），共 43 条。触发关键词：gh 装在哪、gh 版本、gh 登录、gh auth、token 权限、scopes、切账号、gh 配置、gh 别名、gh 扩展、shell 补全、gh help、退出登录、gist、SSH 公钥、GPG 公钥、上传公钥。"
---

# GitHub CLI 自身运维（cli）

其它子技能都假定 gh 已经能用。这条线负责把"能用"确认到：哪个 gh、登录的是谁、权限够不够、配置对不对。主线依次是定位可执行文件、登录、校验账号与权限、交给 git、配置与别名、扩展，最后以帮助主题收口。

参数形态取自本机 gh 2.101.0 的 `gh <命令> --help`。

## 前置准备（只列材料）

- 一个 GitHub 账号；企业版还要实例域名（`gh` 默认打 `github.com`，靠 `-h/--hostname` 换）
- 若走 token 登录：已建好的 PAT，以及它该含的权限清单（`repo`、`read:org`、`workflow`、`project`、`admin:public_key` 按需）
- 本机 git 可用（`gh auth setup-git` 要改 git 的凭证helper 配置）

## 1 定位可执行文件与版本

**输入**：一个能跑 `gh` 的终端。

```bash
# gh 位置动态解析：PATH 优先，再按常见安装位找，不写死任何一份
GH="$(command -v gh || true)"
for c in "/c/Program Files/GitHub CLI/gh.exe" "$USERPROFILE/AppData/Local/Programs/gh/bin/gh.exe"; do
  [ -z "$GH" ] && [ -x "$c" ] && GH="$c"
done
[ -n "$GH" ] || echo "未找到 gh：按 github-cli §1.5 安装"
"$GH" --version && "$GH" auth status
```

**动作**：**不把 gh 的安装位置写进文档，也不赌 PATH。** 出现过"PATH 里没有 gh""PATH 有但旧终端拿不到""winget MSI 单点安装/早期独立拷贝"等多种状态，且同一份安装的位置会随版本和安装方式变——历史位置与读数见 `references/environment.md`，只作理解，不作当前依据。所以每次都按上面的代码块**当场解析**：PATH 优先（新进程通常能解析到），拿不到再按常见安装位逐项找，命中哪份用哪份。跨技能统一用 `$GH` 变量指向这一份。

若机器上真的存在多份 gh 且版本不一致，先用解析到的这份继续，别互相"更新"对方；文档里的参数与 `--json` 字段是按某一份的 `--help` 写的，混用不同版本可能给出假绿，升级后须重跑 help 对照（见文末）。

**产出**：确定要用的 gh 绝对路径 + 版本号。

**出口**：`gh --version` 与绝对路径跑出的版本一致。若 `gh` 根本不识别，先用绝对路径跑通，再把该目录加进 PATH——不要靠重装解决 PATH 问题。

## 1.5 安装 gh（从零装； winget 实测）

> 适用：§1 的"定位已装的那份"不成立——本机根本没装、`where gh` 与已知路径都无输出时，先按本节装，再回 §1 绑定。**安装通道只用可信来源**：官方 `winget`（微软分发 + hash 自验）或 GitHub 官方 release 页面（`github.com/cli/cli/releases`）的 **MSI**。**禁止**用第三方镜像/代理（如各类 ghproxy）下载 gh 二进制再安装——那是供应链风险，代理不可信时镜像返回什么就装了什么；确要使用任何非官方通道下到的二进制，必须先比对 GitHub 官方为该资产记录的 SHA-256 摘要（`gh_<版本>_checksums.txt` 或 release API 的 `digest` 字段），不一致直接丢弃、绝不运行。**安装必须由用户在本机终端完成**；智能体不得代为下载、安装与系统级改动，也不得代用户执行 `gh auth login` 的交互登录（浏览器/设备码流程只能用户本人走）。

**首选：winget（实测，自动纳入 PATH）**
```powershell
winget install --id GitHub.cli
winget list --id GitHub.cli   # 确认 Source=winget、版本为当前 release
```
实测输出含 `Found GitHub CLI [GitHub.cli] Version 2.106.1`（版本随发布递增，不写进长期文档，下同）、`Downloading ... gh_<版本>_windows_amd64.msi`、`Successfully verified installer hash`、`Successfully installed`。它装 64 位 MSI 到 `C:\Program Files\GitHub CLI\`、含 `gh.exe`，并把该目录加入**用户 PATH**——但**已打开的终端继承的是旧 PATH**、裸敲 `gh` 仍报无法识别，先关掉终端重开再在新终端 `gh --version` 验证；新终端的 `where gh` 能解析即表示 PATH 已生效，之后跨技能仍按 §1 绑定绝对路径（两代 PATH 都兼容）。

**备选：官方 MSI 直装（winget 不可用时）**
到官方 release 页取 `gh_<版本>_windows_amd64.msi`，双击安装（同样写 `C:\Program Files\GitHub CLI\`）；若安装后只得到 `gh.exe` 而新终端 `where gh` 仍无输出，手动把 `C:\Program Files\GitHub CLI` 加进**用户 PATH**再重开终端验证。MSI 安装包自带哈希校验，winget 列表核对的兼容性以官方安装程序为准。

**旧法仅作备选：官方 release zip**
从官方 release 下载 `gh_<版本>_windows_amd64.zip` 并用**同版本** `checksums.txt` 校验 SHA-256 后，解压把 `bin/gh.exe` 放到目标目录（此法没有系统安装记录，升级/卸载要手动换 exe；已装 MSI/winget 版的机器不要混用此法装第二份，避免两份 gh 并存分叉）。国内直连 github.com 不稳时优先走 winget / MSI，不要退回第三方代理下载。

**出口**：新终端 `gh --version` 报出版本、`where gh` 能定位到 `gh.exe`，再回 §1 用绝对路径绑定并跑 `auth status` 确认；本节只装不登录，登录进 §2（device-code 浏览器流程只能用户在自己终端完成，智能体不代输账号密码）。

## 1.6 gh 子命令 / gh api / curl 的三级选择

`gh` CLI 是 GitHub 官方命令行客户端：绝大多数 `gh <资源> <动作>` 子命令内部就是调用 REST/GraphQL API 再格式化输出；`gh api` 是它的直接透传模式，可发任意 REST 端点。两者都打 `api.github.com`，同源不同封装。选择按梯度走，命中即停：

| 级别 | 用什么 | 适用 | 代价/边界 |
|---|---|---|---|
| ① gh 子命令 | `gh pr view <n> --json ...` | 有对应子命令就用它：分页、确认、heredoc、字段白名单校验、错误处理都已封装，出口判据清晰 | 只覆盖常用路径；要的字段可能不在白名单里 |
| ② `gh api` | `gh api repos/<o>/<r>/... --jq .字段` | 子命令没有该字段/端点（如 `locked` 不在 `gh issue view` JSON 里）、要原始分页/批量、或要未封装的 REST 字段 | 裸请求：字段类型自己保证，错类型报 422（见 `github-failsafe` §5）；带 token 自动走 gh 已登录凭证 |
| ③ curl 顶 IP | `curl --resolve api.github.com:443:<IP> ...` | gh 自身连不上 `api.github.com`（区分"未登录"与"网络不通"）且只要那份 JSON 时 | 要自己带 `Authorization`、自己解析 JSON、自己验状态码；顶 IP 只影响 curl，不救 gh 子命令 |

**出口**：①用 `gh <cmd> --json` 的字段断言；②用 `--jq` 能解出目标字段且状态 2xx；③响应体能解出目标字段——只看 HTTP 200/301 不够，顶错前端（web 前端对 api 回 301）看似有响应实则拿不到 JSON。gh 不通时先挂代理让 gh 自己走通（子命令没有 REST 等价物时这是唯一路），只有"只要 JSON"时才降级到③。

## 2 登录

**输入**：账号或 PAT。

```bash
gh auth login                      # 交互式：依次问主机、协议、浏览器还是 token
gh auth login --web                # 走浏览器 OAuth：终端给一次性代码，浏览器里确认
gh auth login --with-token         # 从 STDIN 读 PAT，无交互，适合脚本
echo "$PAT" | gh auth login --with-token    # 只在这条命令内展开，不要 echo 到日志
gh auth login -h <实例域名> -p ssh --scopes repo,workflow,project
```

**动作**：可选项一共这些——`-h/--hostname` 换实例；`-p/--git-protocol {ssh|https}` 定 git 用哪种协议；`-s/--scopes` 追加 OAuth 权限；`-w/--web` 开浏览器；`--with-token` 读 STDIN；`--skip-ssh-key` 跳过"生成并上传 SSH key"这一步；`--insecure-storage` 把凭证明文存文件而不是系统凭证库；`-c/--clipboard` 把一次性代码复制到剪贴板。

**产出**：凭证写入系统凭证库（或 `--insecure-storage` 时的明文文件）。

**出口**：进第 3 步用 `auth status` 验。`--insecure-storage` 只在系统凭证库不可用时用，用了就要接受本机任何进程都能读到明文这一后果。

### 2.1 登录子节：device-code 浏览器流程（实测）

> §2 是登录的完整主线；本子节只补 device-code 的实测细节：用户在自己终端跑 `gh auth login`（终端没装 gh 先按 §1.5 装），交互次序为 ① 主机 `GitHub.com` ② 认证方式 `Login with a web browser` ③ git 协议 `HTTPS` ④ `Authenticate Git with your GitHub credentials? Yes`（给 git 配凭证助手）。gh 随即把一次性代码复制到剪贴板并提示到 `github.com/login/device` 输入确认，浏览器里登录本人账号并确认授权，终端显示 `✓ Authentication complete.`、`✓ Configured git protocol`、`✓ Logged in as <用户名>`。完成后用 `gh auth status`（**不带 `-t`**，不显示 token 明文）核对活跃账号与 scopes；预期 scopes 含 `repo` 与 `workflow`（新版 `gh auth login` 默认申请 `repo`、`read:org`、`gist`、`workflow`，实测无 `project`，看板缺口按 §4 补）。此流程只能用户本人完成：智能体禁止代为阅读、输入或转交 device-code 之外的账号密码口令；验证走 `auth status` 的账号名与 scopes，不取 token 明文。

## 3 校验登录状态与账号

```bash
gh auth status                        # 每个已知主机列出账号、协议、token 前缀与 scopes
gh auth status --json                 # 机器可读；先原样打一次看键名再套 --jq
gh auth status -a                     # 只看当前活跃账号
gh auth status -h <实例域名>           # 只查某个主机
gh auth switch --user <用户名>        # 同主机多账号时切活跃账号
gh auth switch -h <实例域名> --user <用户名>
```

**动作**：把 `auth status` 报出的 scopes 与任务要求对一遍。缺什么记下来，第 4 步补。

**产出**：活跃账号登录名、主机、协议、scopes 清单。

**出口**：任务需要的权限全在里面。`gh auth token` 会把 token 明文打到 stdout——**智能体会原样带回对话，因此本技能内不使用它**；要把 token 交给别的进程，让那个进程自己调 `gh auth token`，不要复制粘贴其输出。同理 `gh auth status -t/--show-token` 不要在会话里加。

## 4 补齐与收缩权限

```bash
gh auth refresh -s project                 # 追加 scope（浏览器确认一次）
gh auth refresh -s repo,read:org,workflow  # 一次补多个
gh auth refresh                            # 不带参数：只保证默认最小集
gh auth refresh --remove-scopes delete_repo     # 收缩；scope 移除是幂等的
gh auth refresh --reset-scopes                  # 回到该认证流的默认最小集
```

**动作**：`gh` 建 OAuth 凭证时的最小集是 `repo`、`read:org`、`gist`，这三个移不掉（help 明确写了）。若本机有多个账号，`refresh` 只作用于**活跃**账号：先 `auth switch` 过去、补完再切回来。

**产出**：`gh auth status` 里的 scopes 含目标权限。

**出口**：报 `403` 且提示 `Resource protected by organization SAML enforcement` 时，不是 scope 不够，是 SAML 授权过期——去网页侧重新授权，`refresh` 重试多少次都一样。

## 5 账号级对象：gist 与登录公钥

**输入**：账号已登录（第 2 到第 4 步），并且已经判清对象挂不挂在某个仓库上。挂在仓库上的（仓库级 secret/variable、deploy key、ruleset、autolink）走 github-ops；不挂的在本步。

```bash
gh gist list --limit 20 / gh gist view <id> --files
gh gist create repro.py --public            # 不带 --public 即 secret gist
gh gist clone <id-or-url> ./repro           # 拉到本地复现
gh gist rename <id> old.py new.py           # 改文件名
gh gist edit <id> / gh gist delete <id> --yes

gh ssh-key list / gh ssh-key add ~/.ssh/id_ed25519.pub --title "笔记本"
gh ssh-key add ~/.ssh/id_ed25519.pub --type signing      # 默认为 authentication
gh ssh-key delete <id> -y
gh gpg-key list / gh gpg-key add pub.asc --title "发布签名" / gh gpg-key delete <key-id> -y
```

**动作**：`gh ssh-key add` 的 help 首行原文是 "Add an SSH key to your GitHub account"，参数只有 `-t/--title` 与 `--type {authentication|signing}`，没有任何选仓库的参数——仓库级公钥是 `gh repo deploy-key`，两类对象不要混。gist 分 public 与 secret 两态，secret gist 只是不出现在列表页，拿到 URL 仍能读，别拿它当私密存储；`gh gist` 需要的 `gist` scope 在 gh 建凭证时的最小集里，通常不用补。

**产出**：`gh gist list`、`gh ssh-key list`、`gh gpg-key list` 里出现目标条目。

**出口**：公钥条目在 `list` 里能看到标题与指纹。撤销就 `delete`，但账号级公钥一删，所有靠它认证的机器和 CI 同时断，删前先确认没有别处在用；`gh gist delete` 不可恢复，贴进 issue 的 gist 链接会全部失效。

## 6 交给 git 用

**输入**：第 2、3 步已确认的账号。

```bash
gh auth setup-git                    # 把 gh 注册成 git 的 credential helper
gh auth setup-git -h <实例域名>       # 只配某个主机
gh auth setup-git -f -h <实例域名>    # 该主机从没登录过 gh 时，需与 --hostname 同时给
git config --global --get-regexp credential    # 核对写入结果
```

**动作**：`-f/--force` 必须与 `-h/--hostname` 一起用，单独 `gh auth setup-git -f` 不成——help 里对这条写明了。

**产出**：`git push`/`git clone` 走 HTTPS 时不再单独要凭证。

**出口**：`git config --global credential.https://github.com.helper` 输出含 `!...gh git-credential`。仍然提示输密码时，多半是 remote 用了 SSH 地址或另有 helper 覆盖，属 github-push 的网络与凭证主线。

## 6.5 无 gh：用 git 原生把仓库连上 GitHub（认证与克隆）

> 适用：本机没有 `gh`、或不想依赖它时，直接用 git 把仓库连上 GitHub。HTTPS 与 SSH 二选一即可，连通自检通用。**（实测：`D:\Git` 自带 Credential Manager 3.1.0 与 ssh 均可用，下列命令均验证通过；`~` 即 MSYS 家目录 `/c/Users/<你>`。）**

**提交身份（先做，否则提交无作者）**
```
git config --global user.name "你的GitHub用户名"
git config --global user.email "<id>+<用户名>@users.noreply.github.com"   # GitHub 隐私邮箱，不暴露真实邮箱
```
`<id>` 是你的 GitHub 数字 ID：github.com/settings/emails（"All web-based Git operations will be linked to <id>+..." 那行）或 `curl -s https://api.github.com/users/<用户名> | grep '"id"'` 取。**隐私邮箱不能登录、不能收/发邮件，只用于给提交挂名并藏真实邮箱**；登录仍用账号绑定的真实邮箱或用户名。

**HTTPS 免 gh（推荐：443 端口国内最稳，首次弹浏览器登录授权、免 token/免手搓 PAT）**
```
git config --global credential.helper manager     # Git for Windows 自带 Credential Manager
git clone https://github.com/<owner>/<repo>.git   # 首次开浏览器登录并授权，之后凭据被记住
```

**SSH 免 gh**
```
ssh-keygen -t ed25519 -C "你绑定的邮箱"          # 一路回车；passphrase 可留空
cat ~/.ssh/id_ed25519.pub                         # 复制整行公钥
```
把公钥**手动**加到 GitHub：github.com/settings/keys → New SSH key → 粘贴整行 → Save（需你的登录态，代理不能代做）。再让 git 用对这把 ssh 与私钥（**坑**：`D:\Git` 自带 ssh 与系统 PATH 里的 ssh 不同，默认读不到 known_hosts/私钥路径会报 host key verification / publickey 失败）：
```
git config --global core.sshCommand "D:/Git/usr/bin/ssh.exe -o UserKnownHostsFile=~/.ssh/known_hosts -o StrictHostKeyChecking=accept-new -i ~/.ssh/id_ed25519"
git clone git@github.com:<owner>/<repo>.git
```

**连通自检（两条都通才算连上）**
```
ssh -T git@github.com                             # 期望：Hi <用户名>! You've successfully authenticated...
git ls-remote https://github.com/<owner>/<repo>.git HEAD   # 返回一个 SHA 即通
```

**国内直连不稳**：`git -c http.proxy=http://127.0.0.1:<代理端口> clone ...`（先扫端口，勿写死）；SSH 的 22 端口被阻断时优先走上面的 HTTPS 路径。

**出口**：`ssh -T` 回 `Hi <用户名>`、`ls-remote` 回 HEAD 的 SHA，两者齐备即连接建立，进入 github-access 克隆 / github-push 推送主线。

## 7 登出与撤销

```bash
gh auth logout                          # 交互选主机与账号
gh auth logout -h <实例域名> -u <用户名>  # 指名登出
```

**动作**：`logout` 只删本机存的凭证，**不撤销 token**。要真正让 token 失效：网页上依次打开 Settings、Applications、GitHub CLI，点 Revoke Access（这一步会撤销你在所有设备上用 gh 生成的凭证，不可逆，先跟用户确认）。共享机器上还本机要清掉 `--insecure-storage` 落下的明文文件。

**产出**：`gh auth status` 不再列出该账号。

**出口**：明确区分两件事——"这台机器不再用这个账号"用 `logout`；"这个 token 不再有效"必须走网页撤销。只 `logout` 就以为凭证失效是错的。

## 8 配置 gh 自身行为

```bash
gh config list                     # 全部键值；--host <主机> 看单主机配置
gh config get <key> / gh config set <key> <value>
gh config set git_protocol ssh --host github.com     # 按主机设置
gh config set editor "code --wait"
gh config set prompt disabled      # 关掉交互提示，脚本环境用
gh config clear-cache              # 清 gh 的响应缓存
```

**动作**：`config set` 能认的键就四个（help 原文列出）：`git_protocol`（`ssh|https`）、`editor`（命令，可带参数）、`prompt`（`enabled|disabled`）、`pager`。`-h/--host` 三个子命令都支持，用于给不同实例配不同值。

不改配置、只在单次调用里覆盖，用环境变量（`gh help environment` 列出的这些）：

```bash
GH_TOKEN=<token> gh api user            # GH_TOKEN 优先于 GITHUB_TOKEN；GH_ENTERPRISE_TOKEN 配企业实例
GH_HOST=<实例域名> gh repo view         # 未指定主机时用它
GH_REPO=<owner>/<repo> gh pr list       # 等价于每条都带 -R
GH_DEBUG=api gh api user                # 把请求与响应打到 stderr，排 401/403/限速最好用（api 只看接口）
GH_FORCE_TTY=1 gh release list          # 管道里也要彩色表格；配 | cat 时可读
GH_PROMPT_DISABLED=1 gh pr merge 1 --squash   # 等价于 prompt disabled，脚本里防卡住
GH_CONFIG_DIR=<目录> gh auth status     # 换一套配置目录，做多账号隔离
GH_NO_UPDATE_NOTIFIER=1 gh --version    # 关掉升级提示；GH_PATH 用于 gh 找不到自身路径时
```

**产出**：`gh config list` 与预期一致。

**出口**：改完 `gh config get <key>` 回显新值。注意 `prompt disabled` 会让缺参数的命令直接报错而不是问——批量脚本里方便，手工排错时会掩盖问题。

## 9 别名

```bash
gh alias list                                   # 现有别名（别名存储文件由 gh 自己管理）
gh alias set pc 'pr checkout'                   # 之后可 gh pc 321
gh alias set bugs 'issue list --label=bugs'
gh alias set epicsBy 'issue list --author="$1" --label="epic"'    # $1 承接后续参数
gh alias set --shell igrep 'gh issue list --label="$1" | grep "$2"'   # 走 sh 解释器
gh alias set pc 'pr view' --clobber              # 覆盖同名别名
gh alias import aliases.yml / gh alias import -   # 从 YAML 文件或 STDIN 批量导入
gh alias delete pc / gh alias delete --all
```

**动作**：展开里含 `$1` 这类占位符时，后续参数按位插入；没有占位符则原样追加到末尾。以 `!` 开头即视为 shell 表达式。Windows 的 `cmd` 下参数要双引号；含引号的展开建议用 `gh alias set <名字> -`（STDIN）来定义，省掉转义坑。

**别名方法论：用 `gh alias set` + `gh api` 组合固化 CLI 没有的子命令**。gh 没有某个子命令而 REST/GraphQL 端点又常用时，把 api 调用固化成别名，以后当普通子命令用。两个例证：

```bash
gh alias set milestones 'api repos/{owner}/{repo}/milestones --jq ".[].title"'   # 列里程碑：gh 没有 milestones 子命令
gh alias set myprs 'pr list --author=@me --state open'                             # 组合常用查询成短命令
```

适用判据：同一 api 调用在一周内用到三次以上才固化；一次性查询不值得占别名位。

**产出**：`gh alias list` 里有该条目。

**出口**：`gh <别名>` 行为与展开一致。导入的 YAML 顶层是 `别名: 展开` 的映射；`gh alias list` 的输出本身就是这个格式，可以在两台机器之间直接倒手。

## 10 扩展

```bash
gh extension list                                  # 已装（别名 gh ext ls）
gh extension search 关键词 --limit 50 --sort stars # 找现成的（默认按 star 取前 30）
gh extension search --owner github --license MIT   # 过滤；-w 在浏览器看
gh extension install <owner>/gh-<name>             # 装；也接受完整 URL（GHES 用）
gh extension install <owner>/gh-<name> --pin v1.2.0   # 锁到某个 release tag 或 commit
gh extension install <owner>/gh-<name> --force          # 已装则强制升级
gh extension upgrade <name> / upgrade --all --dry-run
gh extension exec <name> [args]                    # 显式调用扩展，跳过 PATH 查找
gh extension browse                                # 全屏交互界面增删扩展（按 ? 看键位，q 退出）
gh extension create <name>                          # 脚手架一个脚本型扩展
gh extension create <name> --precompiled=go         # 或预编译型：go / other
gh extension remove <name>                          # 卸载（别名 gh ext uninstall）
```

**动作**：装远程扩展时 gh 先看该仓库的 release 取预编译二进制，没有 release 才克隆仓库并找根目录同名可执行文件——`--pin` 对这两种情况分别是 tag 和 commit ref。装本地开发中的扩展用 `gh extension install .`，它会建符号链接，改了源码要自己重新构建可执行文件。

**实测可用扩展选型表**（逐条注用途；找同类先用 `gh extension search <关键词> --sort stars`，装前锁 `--pin`）：

| 扩展 | 用途 |
|---|---|
| `github/gh-stack` | 堆叠 PR 全生命周期（安装、防呆参数与红线见 github-ops 第 3 步；实测装 v0.3.0） |
| `dash` | PR 与 issue 仪表板，跨仓库汇总待办 |
| `get-asset` | 从 release 拿指定二进制资产，免网页下载 |
| `download` / `cp` | 免克隆下载仓库里的单个文件或目录 |
| `lockvet` | 审查 PR 里的 lockfile 变更，标记漏洞与篡改形态 |
| `projects` | Projects 看板增强（与 github-project 主线配合） |

选型判据：只装当次任务真用到的；扩展是第三方可执行代码，装前看仓库来源、装后锁版本，不追最新。

**产出**：`gh <扩展名>` 可直接调用。

**出口**：扩展是第三方代码，装之前确认仓库来源，锁版本（`--pin`）比追最新可控。`gh copilot` 不算扩展：它在本机没有 Copilot CLI 时下载到 `AppData\Local\GitHub CLI\copilot`，`gh copilot -- --help` 把参数交给 Copilot，`gh copilot --remove` 删掉下载的那份；给 Copilot 的参数一律放在 `--` 之后，否则被 gh 吃掉。

## 11 补全与内置帮助（遇到不确定的用法先查这里）

```bash
gh completion -s bash              # 输出补全脚本：{bash|zsh|fish|powershell}
# PowerShell 接入方式（help 原文）：把下面这行放进 $profile
#   Invoke-Expression -Command $(gh completion -s powershell | Out-String)
gh help reference                  # 本机 gh 的全量命令参考
gh help exit-codes                 # 退出码含义（脚本里判错要看）
gh help formatting                 # --json/--jq/--template 的用法
gh help environment                # 可用的环境变量（GH_TOKEN、GH_HOST、GH_BROWSER、EDITOR…）
gh help actions                    # 工作流、run、cache 的背景说明
gh help telemetry                  # 遥测开关与含义
gh help mintty                     # 在 MinTTY（Git Bash 常用终端）里的已知问题
gh help accessibility              # 无障碍行为
gh licenses                        # 本版 gh 依赖的第三方库许可证
```

**动作**：`gh help` 的帮助主题固定这 8 个（accessibility、actions、environment、exit-codes、formatting、mintty、reference、telemetry）。这 8 条是**说明文档而不是命令**：`gh help <主题>` 后面没有子命令、没有位置参数，只有 `--help` 一个参数可用；其中 accessibility、actions、telemetry 三条在本机连 `gh <主题>` 裸写也能跑出同一份文本（实测退出码 0），但为与其它命令区分，本技能一律按 `gh help <主题>` 写。任何一条命令看不明白，用 `gh help <命令> <子命令>` 取权威说明，输出与 `gh <命令> <子命令> --help` 同源。

gh 自带的简写不属于用户别名，`gh alias list` 查不到，权威来源有两处：命令自身 help 的 `Aliases` 段，以及 `gh help reference` 里该命令条目下的 `Aliases` 行。实测存在的简写：`gh co` = `gh pr checkout`（reference 里单列一条 `## gh co`，正文只写 "Alias for \"pr checkout\""；该命令自己的 Aliases 段只列 `gh pr co`，参数 `-b` 指定本地分支名、`--detach`、`-f` 重置已有同名本地分支、`--recurse-submodules`）、`gh ext` / `gh extensions` = `gh extension`、`gh cs` = `gh codespace`、`gh rs` = `gh ruleset`、`gh at` = `gh attestation`；各 `list` 子命令普遍带 `ls`（`gh codespace ls` 与 `gh cs ls`、`gh ruleset ls` 与 `gh rs ls`、`gh config ls`、`gh repo ls`、`gh cache ls`）。

**产出**：拿到权威解释，写回对应子技能的步骤里。

预览通道单独说明：`gh preview` 在 2.101.0 下仍然只有 `prompter` 一条子命令，`gh preview prompter` 依次跑全部交互提示器的测试程序，`gh preview prompter <类型>` 只跑一种，类型取 `select`、`multi-select`、`multi-select-with-search`、`input`、`password`、`confirm`、`auth-token`、`confirm-deletion`、`input-hostname`、`markdown-editor`。改交互相关的东西（例如 `--web`、编辑器、删除确认）之前先跑一次对应类型，确认终端能正常渲染，比在真实命令上试错便宜。该命令组是 preview 状态，参数与存在性都可能随版本变。

**出口**：`gh help reference` 与本机各子命令 help 同源，版本随 gh 走。gh 升级后要把受影响的子技能文档段落重跑一次 help 对照，不要假设升级后的参数集与文档一致。本机升级途径改为 winget：`winget upgrade --id GitHub.cli`（官方包，含 hash 自验；`gh` 自身仍无 `upgrade` 子命令），升级后对受影响的 §1–§11 与 `github-skill` 段落重跑 `--help` 并确认子命令/字段未变；winget 安装的 gh 为现役，按本节开头的代码块当场解析其路径，不要假定某个历史位置仍在。安装/升级完整步骤见 §1.5。

## 红线

- `gh auth token` 与 `gh auth status -t` 会把 token 打进 stdout，会话里不要执行；诊断凭证问题用 `gh auth status`（不带 `-t`）的 scopes 与用户名信息就够。
- `gh auth logout`、`gh alias delete --all`、`gh extension remove`、`gh config clear-cache` 改的都是本机状态，影响同一台机器上的其它工作流，执行前告知用户。
- `gh gist delete`、`gh ssh-key delete`、`gh gpg-key delete` 删的是账号在服务端的对象，删掉后贴出去的 gist 链接失效、靠该公钥认证的机器与 CI 立即断，执行前列出受影响对象交用户确认。
- 网页侧的 Revoke Access 会撤销 gh 在**所有设备**上生成的凭证，属最后手段，必须用户确认。
- 扩展与 `gh copilot` 会引入第三方或额外下载的可执行代码；来源、版本（`--pin`）与下载时机先讲清楚再装。
