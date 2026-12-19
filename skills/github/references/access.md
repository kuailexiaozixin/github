# 访问通道参考（access 深度资料）

本文件放**实测数据与判读规则**，主线流程在 `github-access/SKILL.md`。两边不重复：改通道数据只改这里。

> **运行时依据**：本节所有 IP 都是**历史测量值（带日期）**，**仅用于理解 GitHub 前端分布**，**不是脚本运行时挑 IP 的来源**。推送/访问时一律由 `probe_github_net.py` 当场重新发现（DoH → 同段邻居 → meta 采样）。**任何 IP 只在当次探测有效，不跨会话、不跨小时**——不要抄本节地址写进脚本，也不要复用上一次运行得到的 IP 列表。

## 零、术语速查（读判据前先看这里）

| 术语 | 一句话 | 在本技能里的位置 |
|---|---|---|
| **客户端 / 连接栈** | curl / git / gh 各有自己的 DNS 解析、TCP 连接与 TLS 协商实现，这一整条链路叫连接栈；一条通不代表另一条通 | 判据必须"用要用的客户端探"：推代码用 `git ls-remote`，取 REST 用 curl，gh 子命令只能 gh 自己探 |
| **顶 IP** | 跳过域名解析，把 `host:443` 直接映射到一枚 IP（curl 用 `--resolve`，git 用 `-c http.curloptResolve`）；只绕解析层，不绕代理 | §一分组、§四两套写法、push §2 的 `curloptResolve` 对照 |
| **同 /24 邻居** | IP 前 24 位相同的一段地址（如 `140.82.112.x`）；GitHub 前端按段部署，DNS 给的 IP 不通时同段其他枚可能通 | `probe_github_net.py` 的 `same_segment_neighbors()` |
| **SHA** | commit 的 40 位十六进制对象 ID（`b6770c8…`）；`ls-remote` 打印出 SHA = 远端真的应答了 ref，比 HTTP 200 更贴近"能 push" | push §2 出口、access §五出口 |
| **DNS 解析层 vs 连接层** | 解析层把域名换成 IP（系统 DNS / DoH / hosts）；连接层拿 IP 建 TCP+TLS。`insteadOf` 只改 URL 字符串、仍走原域名解析，`curloptResolve` 在连接层给映射——这就是六枚 IP 成败相反的原因 | §五"两套写法不能互相代替"、push §2 对照表 |
| **系统代理** | WinINET/WinHTTP 用户配置或环境变量声明的转发端口；git 读 `http.proxy`（环境变量+全局配置）、curl 读 `HTTPS_PROXY`、gh 读环境变量但不读 git 配置 | §三三类配置源表、`probe_github_oneclick.py` 的 `system_proxy()` |
| **镜像 / 前缀站** | 把请求转发到中转服务器的 URL 前缀（如 `ghfast.top/<完整 GitHub URL>`）；只绕路径不绕协议，取回内容必须验 | §三表格与"只取公开产物、取回必验"红线 |

## 一、按 host 分列的前端分布（结构判据，非运行时数据源）

**设计立场：动态发现优于静态 hosts 列表。** 网络上流传的"GitHub hosts 列表"（各类定时更新仓库、hosts 同步工具）本质是过期快照：下达时可用、到用户机器上可能已失效；本技能一律用运行时 DoH + 官方 meta 段采样当场发现候选，不内置、不推荐、不分发任何静态列表。用户若自行使用静态 hosts，按§二的块标记+备份原则管理。

GitHub 各 host 有各自的一组前端 IP，**本机可达性不是机器属性、是当场状态**：出现过同一 IP、同一 DNS 解析结果，相隔 15 分钟直连从超时翻转成 200。因此本节只讲**哪些 host 要分开处理**这种稳定结构，`--resolve` 用的候选 IP 一律由 `probe_github_net.py` 当场重新发现（DoH → 同段邻居 → meta 采样），不写死、不跨会话复用。

| host 组 | 结构判据（稳定） | 用法 |
|---|---|---|
| `github.com` | web 前端分散在多段地址，其中混有 api 前端 | 顶 IP 时按 host 分组选，选错前端表现为 400/301 而非超时 |
| `api.github.com` | 独立于 web 的前端组 | `gh` 与 REST 走这里；`gh` 是否可用取决于它，与 curl 能否 `--resolve` 无关 |
| `raw.githubusercontent.com` / `objects.githubusercontent.com` | 同一组 anycast 前端 | raw 文件与大对象；根路径返回 301 属正常 |
| `codeload.github.com` | 独立前端，DNS 解析会变 | tarball 下载；用 `/archive/...tar.gz` 真实路径验证，不看根路径 |

### 判读规则

1. **每个 host 有自己的一组前端 IP，不能混用。** web 前端与 api 前端分属不同地址段，用错的表现是 301（被踢到别的 host）或 400/404，**不是网络故障**——这时换 IP 没用，要换 host 对应的那一组。
2. **`404`/`400`/`301` 与 `000` 是两件事。** 前者说明 TCP+TLS+HTTP 全程走通、只是这个前端上没有该资源、被重定向，或协议/前端不匹配，属"可用但要换 host/看具体资源"；`000`（curl 无状态码）才是连不上。
3. **`--resolve` 只对显式指定该 host 的命令生效。** `git clone` 会同时打 `github.com`（智能协议）与 `objects.githubusercontent.com`（大对象），只顶一个会中途失败；`gh` 走 `api.github.com`，`--resolve` 是 curl 参数、对 gh 不适用；**挂代理时**域名由代理侧解析，本机 hosts 也不参与。所以「gh 打不通」的正确顺序是：先按第三节挂 `HTTPS_PROXY` 重试 gh，只有直连与代理两条都不通时才退回 curl 顶 IP，写法见第四节末段。**不要把「gh 不吃 curl 的 --resolve」误读成「gh 在这台机器上走不通」**——`gh` 是否可用取决于它走的 `api.github.com` 通不通，与 curl 能否 `--resolve` 是两回事。
4. **读数随时失效，而且可能几分钟内就翻转。** 出现过同一 IP、同一 DNS，直连结果相反的情况。所以**任何 IP 和端口状态只在当次探测有效，下次运行必须重探**，不要跨会话、跨小时复用，也不要拿本节的地址写进脚本。挂上代理时**不要**再用 `--resolve`：代理会自己选路，顶 IP 只会绕过代理。

## 二、重测步骤（约 30 秒，只读请求，不落凭证）

### DNS 层诊断（§6 升级顺序第 2 级，别跳到顶 IP）

顶 IP 之前先判解析层，三种形态的判据与处置不同：

| 形态 | 判据 | 处置 |
|---|---|---|
| 解析到劫持 IP | `nslookup github.com` 给出的 IP 不属于 GitHub 官方段（用 `probe_github_net.py --resolve github.com` 的 DoH 结果对照） | 优先 DoH 换真地址；应急可写 hosts，但 IP 会变、不要长期留 |
| NXDOMAIN / 解析超时 | `nslookup` 报 `can't find` 或超时，而 DoH 能解析 | 系统 DNS 被污染/不可用；用 DoH 结果直连或顶 IP，不改 hosts |
| 解析正确但连接失败 | DoH 与系统 DNS 给出同一批 IP，`curl` 仍超时或 000 | 不是 DNS 问题，是连接层/TLS 层；按 §一判读规则与第五节 TLS 兜底走 |

本机 DNS 缓存会掩盖修复结果：`ipconfig /flushdns`（Windows）清缓存后再复测，不要清一次就判定"改 hosts 没用"。这些动作都属系统设置层，需用户本人执行；智能体只诊断、报告现象与建议。

**hosts 写入的最佳实践（用户手动改或脚本改都遵循）**：所有新增行放进一对带标记的行之间（如 `# >>> github-hosts-begin` / `# <<< github-hosts-end`），使整块可一眼识别、整体删除即还原；写入前先备份原 hosts，回滚时整块删除或覆盖备份。不要零散插行——散落的钉死行日后无法与系统/其他软件写入的内容区分，`clean-hosts` 只能按"指向已死 IP 的 GitHub 行"逐条删，容易漏。技能脚本的 `--apply clean-hosts` 已自带备份（`~/.github-repair-backups/hosts.bak`）与按死 IP 判定，但用户自己粘贴静态 hosts 列表时仍应按块标记+备份来做。

```bash
# 1) 先看直连是否本来就通（通的话不用管 IP 池）
for h in github.com api.github.com raw.githubusercontent.com codeload.github.com; do
  printf '%-28s ' "$h"; curl -s -o /dev/null -w "%{http_code}\n" --connect-timeout 5 "https://$h/"
done
# 读数会翻转：同一 DNS IP 的 github.com 可在超时与 200 之间来回切换；raw/codeload 根路径 301 属正常

# 2) 不通或很慢时，逐 IP 顶住真实资源再测（换 host 就换 URL 与 IP 段）
#    候选 IP 用探针当场发现，不要照抄固定列表。先取候选，再逐个顶住测：
#      python github-push/scripts/probe_github_net.py --candidates
for ip in <探针发现的候选 IP>; do   # 把上一行输出的每一枚 IP 填进来，不要照抄旧固定列表
  printf '%-16s ' "$ip"
  curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" --connect-timeout 4 --max-time 12 \
    --resolve github.com:443:$ip https://github.com/cli/cli
done
# api.github.com 用 https://api.github.com/repos/cli/cli；api 前端通常无需顶 IP
# raw 用 https://raw.githubusercontent.com/cli/cli/trunk/README.md 顶 185.199.108–111.133

# 3) 记下"host + IP + 状态码 + 日期"，回填第一节表格，替换旧行而不是追加
nslookup github.com     # 一并记录当日 DNS 结果，判断是不是解析层问题
```

**出口**：每个 host 至少有一个 IP 返回该类资源应得的状态（web/api/raw 200；objects 允许 404）。全部候选都拿不到时不是 IP 池的问题，按第五节走代理。

## 三、镜像与代理前缀（机制判据，非运行时状态）

**本机代理状态是运行时状态，只能当场探，写进文档只会过期。** 出现过"env 与 git 全局配置全空、常见端口全关"的状态，也出现过代理在监听、git 全局配置带代理的状态——**时有时无，每次都要重探，不要把任何一次读数当机器属性。**

| 方案 | 用法与风险（稳定判据） |
|---|---|
| 本地代理 | 端口由本机代理客户端决定（Clash/v2ray/系统代理各不相同）且随时会改；先读系统代理配置（`probe_github_oneclick.py` 的 `system_proxy()`）再扫端口，用 `curl -x http://127.0.0.1:<端口> -sI https://github.com` 验证 |
| `ghfast.top` 前缀 | `https://ghfast.top/<完整 GitHub URL>`，用于 release 直链与 raw 文件；只取公开产物，取回后必须验证。**注意：此通道会失效（实测 2026-12-17 该前缀对 release 资产返回 0 字节），用它前先小样探活，失效即弃** |
| `gh-proxy.com` 前缀 | `https://gh-proxy.com/<完整 GitHub URL>`（吃 `github.com`/`objects.githubusercontent.com` 形式，不吃 `api.github.com` 资产端点）；**本机实测最快通道**（2026-12-15 约 1.2 MB/s、2026-12-17 约 5 MB/s 下完 68.7MB release 资产），release 产物下载首选；取回必验（大小/MZ/哈希） |
| 其他第三方前缀站 | 不列入推荐：实测出现过域名失效、超时、502 乃至广告/博彩跳转。确需使用时由用户自己填可信前缀，先取公开小样验证（大小/哈希/内容），不要把任何前缀当稳定设施 |
**代理不是全有全无：git 可能被一条全局配置单独带着走。** 三类进程读三种不同的配置源，误判几乎都出在这里。**但「本机是否真有这条配置」必须当场查**（`git config --global --get http.proxy`），不要把任何一次读数当默认值。

| 通道 | 吃什么配置 | 怎么查 |
|---|---|---|
| `git`（clone/fetch/push/ls-remote） | 环境变量 **加** 全局 `http.proxy` | `git config --global --get http.proxy` |
| `curl` | 只吃环境变量（`HTTPS_PROXY`）与 `-x` | `echo $HTTPS_PROXY` |
| `gh` | 只吃环境变量（Go 的 net/http 不读 git 配置） | 同上 |

**脚本一律用 `-c http.proxy=` 做单条命令隔离**：无论本机当前有没有全局代理残留，这都能保证量到的是真直连；有残留时还能避开下面两类假故障（先查配置再判断命中哪一类，不要默认命中）：

- **代理客户端没开、配置还留着**：git 先去撞死端口，几秒后报 `Failed to connect to 127.0.0.1`。看着像网络坏了，其实是配置残留。
- **代理开着但出口不通**：端口 OPEN、连上就断。这时换端口没用，要换通路。

两种报错形态不同（前者带 `over proxy 127.0.0.1`，后者是连上后被 reset），但都会让人误以为「GitHub 连不上」。所以「`git push` 成功」不能证明网络通，也不能证明 `gh` 能用；反过来「`gh` 报错」也不一定是凭证坏了（见 `github-push` 第 1 步）。判断顺序：先 `git config --global --get http.proxy`，再 `curl -x` 试代理，最后才怀疑凭证。

**一次 `EOF` 不等于代理坏了。** 代理链路上瞬时断流很常见，判据是**连试三次**而不是一次定生死；三次全失败才换通路（对应 `github-push` 第 2 步"连续两次同一通路失败就换下一条"）。同理，`curl -x` 偶尔回 403 也可能是出口池轮换，别据此判定 token 无效。

第三方前缀站是中转服务，存在篡改与投毒风险：只用于取**公开**产物，取回后要验（运行 `--version`/`--help`，或对照 release 的 attestation）；不要经它取需要凭证的接口，也不要用它下载源码后直接执行。

## 四、免克隆取内容的 REST 端点清单

`gh` 能直接做到的事优先用 `gh`（`gh repo read-file`、`gh repo read-dir`、`gh release download`、`gh run download`、`gh attestation download`）。gh 不可用或要脚本化时才手搓 API：

```
GET /repos/{owner}/{repo}/git/trees/{ref}?recursive=1   # 整棵文件树（含 sha 与 path）
GET /repos/{owner}/{repo}/git/blobs/{sha}               # 单个 blob，content 为 base64
GET /repos/{owner}/{repo}/contents/{path}?ref={ref}     # 单文件（含 download_url）
GET /repos/{owner}/{repo}/compare/{base}...{head}       # 只取变更文件
GET /repos/{owner}/{repo}/releases/latest               # 注意：这是 JSON 元数据，不是二进制
```

未登录 60 次/小时、带 token 5000 次/小时；批量遍历 blob 很容易吃满配额，先用 `X-RateLimit-Remaining` 响应头看余量（`gh api -i <端点>` 就能看到）。

**批量操作前先自检余量（动作前置，不是事后分诊）**：凡是要连发多个 API 请求的脚本/流程（遍历 releases、逐个 asset 取 metadata、逐目录拉树），**动手前先 `GET /rate_limit` 看 core 桶余量**——该端点本身不占 core 额度：

```bash
gh api rate_limit --jq '.rate'          # limit/remaining/reset(epoch 秒)/used
```

判据：`remaining` 明显小于接下来要发的请求数时，先补凭证再跑——**匿名桶只有 60 次/小时，几个脚本各查一轮 release 列表就能吃满**（实测：一次正常调试把匿名配额耗尽，后续所有 API 请求 `403 rate limit exceeded`，而下载通道仍正常，看起来像"下载坏了"其实是 API 限流）。补 token 的顺位：环境变量 `GH_TOKEN`/`GITHUB_TOKEN` → `gh auth token`（gh CLI 已登录时免交互取到，升到 5000 次/小时）。`gh api` 已登录时会自动用凭证；裸 `curl`/`urllib` 必须显式带 `Authorization: Bearer <token>`，否则全程匿名。

### 端点选择器：按需求定端点，别混用

同一件事有多个端点，选错的典型代价是拿到一堆元数据却以为拿到了正文（如把 `releases/latest` 当二进制），或把 JSON 端点当纯文本解析出一堆尖括号报错。按需求直接选：

| 要什么 | 端点 / 来源 |
|---|---|
| 单文件纯文本 | `raw.githubusercontent.com`（不占 core 额度）|
| 单文件 + 元数据（sha、download_url） | `GET contents/{path}` |
| 整棵文件树 | `GET git/trees/{ref}?recursive=1`（超大仓库 `truncated=true`，需按子目录再取）|
| 两版本差异 | `GET compare/{base}...{head}`（`files[]` 含 patch；`status` 为 ahead/behind/diverged/identical）|
| 发布物元数据 / 下载 asset | `GET releases/latest`、`GET releases/tags/{tag}`（JSON，不是二进制；asset 走 `browser_download_url`）|
| CI 状态 / 日志 / 产物 | `GET actions/runs`、`/jobs`、`/artifacts`（artifact 下载是 302 重定向）|
| 源码包 | `codeload.github.com/<owner>/<repo>/.../archive/<ref>.tar.gz`（不走 API 额度）|
| 代码片段 | `gist` 端点（`files` 对象 + `raw_url`；`truncated=true` 时正文不全，走 `raw_url`）|
| 最近活动 | `GET events` 系列（见下，非实时）|

**Events 活动流**：端点族为 `GET /events`（全站）、`/repos/{owner}/{repo}/events`（单仓）、`/users/{u}/events/public`（用户公开）、`/orgs/{org}/events`、`/users/{u}/received_events`（需登录）。每条事件形如 `{id,type,actor:{login},repo:{name},payload,created_at,public}`，按 `type` 分流解析 `payload`（`PushEvent.payload.commits`、`ReleaseEvent.payload.release`）。**官方明确非实时——延迟从数十秒到数小时，不能用于实时监控**，做活动摘要按 `type` 聚合、不按到达时间做即时判断。

### 响应诊断：状态码先分诊，再决定重试还是停手

拿到非预期结果时先按码分流，别一律重试或换方式——很多“失败”其实是配置态或端点用错：

| 现象 | 判定 | 处置 |
|---|---|---|
| `403`/`429` + `x-ratelimit-remaining:0` | 主限流 | 停手等 `x-ratelimit-reset`（epoch 秒），不循环重试、不换方式绕过 |
| `403`/`429` + `retry-after` | secondary 限流 | 等指定秒，指数退避 |
| `401 Bad credentials` | token 失效或缺 | 刷新 token，不当网络故障处理 |
| `404` | 资源真不存在 | 换路径 / 确认 owner、repo；web 404 而站点 200 是仓库问题，换 IP 无用 |
| `422 Validation Failed` | 搜索语法或权限错 | 检查 `repo:` 限定符与 token 权限 |
| `5xx` | GitHub 服务端 | 稍后重试一次 |
| `302 Found` | archive / artifact 下载重定向 | 取 `Location`；artifact URL 短时过期 |
| `410 Gone` | artifact 已过期 | 不重试，重新触发构建 |
| `202 Accepted` | stats 首次异步计算 | 稍后重试 |
| `total_count=0` / `[]` | 配置态（未配 Actions、无匹配）| 如实记空，不是故障 |
| jq 报解析错、响应以 `<` 开头 | 端点返回了 HTML（如 `/markdown` 默认）| 换 `Accept` 头或不走 jq，看原始响应 |

限流分桶（core / search / code_search / graphql 各自独立）与响应头读法见本节前述；`GET /rate_limit` 查询本身不占 core 额度。

### gh 打不通时：先挂代理重试，仍不通才退回 curl 顶 IP

`gh` 走 `api.github.com`，`--resolve` 是 curl 参数、对 gh 不适用；挂代理时域名由代理侧解析，本机 hosts 也不参与（规则 3）。**但「gh 直连失败」不等于「gh 不可用」**：哪条通只当场探，不照搬任何一次历史读数——`gh` 走 `api.github.com`，该前端直连可用时 `gh` 直连就可用（未登录时提示 auth 是凭证问题，不是网络问题）。因此顺序是——

1. 先扫端口、再**用 shell 直接变量赋值前缀**挂代理重试 gh（不要套 `env` / `timeout` 包装，静默假绿见 `github-skill` 第 7 节）。端口不要写死 7897：

```bash
PYTHONIOENCODING=utf-8 python -c "
import socket
for p in (7897,7890,7896,1080,10808,10809,8080,8888):
    s=socket.socket(); s.settimeout(0.15)
    print(p,'OPEN' if s.connect_ex(('127.0.0.1',p))==0 else 'CLOSED'); s.close()"

# 用上一步探到 OPEN 的端口
HTTPS_PROXY=http://127.0.0.1:<端口> HTTP_PROXY=http://127.0.0.1:<端口> \
  "$GH" api user --jq .login   # $GH 按 github-push §0 当场解析
```

**端口开没开是每时每刻的状态，不是机器属性**，所以只能当场探，不要写死。

2. 代理也不通，才改用顶 IP 的 curl 取同一个端点：

```bash
# api 候选 IP 运行时解析，不要抄固定表：系统 DNS 若有污染，改用 DoH
API_IPS=$(python github-push/scripts/probe_github_net.py --resolve api.github.com 2>/dev/null)
for ip in $API_IPS; do
  printf '%-16s ' "$ip"
  curl -s -o /dev/null -w "%{http_code}\n" --connect-timeout 4 \
    --resolve api.github.com:443:$ip -H "Authorization: Bearer $GITHUB_TOKEN" \
    https://api.github.com/repos/<owner>/<repo>
done
# 探到 200 的那个 IP 上取数据，Accept 头决定返回的媒体类型
curl -s --resolve api.github.com:443:<可用IP> -H "Authorization: Bearer $GITHUB_TOKEN" \
  -H "Accept: application/vnd.github+json" https://api.github.com/repos/<owner>/<repo>
```

顶 IP 时只看状态码判成败不够：web 前端组对 api 返回 301，看着"有响应"其实拿不到 JSON。出口判据是响应体能解出目标字段，而不只是 2xx/3xx。

### git 顶 IP 与 curl 顶 IP 是两套写法，不能互相代替

`curl --resolve` 只对 curl 生效。**git 要用 `http.curloptResolve`**（git ≥ 2.55），不能用 `url.<ip>/.insteadOf`：

| 场景 | 写法 | 实测结论 |
|---|---|---|
| curl 取 REST | `curl --resolve api.github.com:443:<IP> ...` | 可用（顶对 api 前端 IP 回 200） |
| git 的 fetch/push/ls-remote | `git -c http.curloptResolve=github.com:443:<IP> ...` | 可用（顶对 host 前端 IP 返回 HEAD） |
| 同上，改成 `-c url.https://<IP>/.insteadOf=https://github.com/` | — | **不可用**（报 `Failed to connect to github.com:443`，见 push.md 论证） |

失败机制：`insteadOf` 只改 URL 字符串，git 仍要对**原域名**做一次解析；DNS 被阻断时，连接在拨号前就失败。`curloptResolve` 是在 libcurl 的连接层直接给「域名→IP」映射，不经过系统解析。

**另一条：`curl` 通不代表 `git` 通。** 同一天同一秒，`curl --resolve github.com:443:<IP>` 回 200，而 git 走同一条 IP 报连接失败。所以探通路时要**用真正要用的那个客户端去探**（推代码就用 `git ls-remote` 探，别用 curl 代替）。

写操作（POST/PATCH）同样能用这条通道，但负载编码要另外注意，见下面第五节的 Windows 侧坑。


## 五、git 传输参数与 Windows 落盘坑

```bash
git -c http.version=HTTP/1.1 ...        # 部分网络对 HTTP/2 支持差
git -c http.postBuffer=524288000 ...    # 500MB 缓冲，大仓库推送/拉取
git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=120 ...   # 慢但不误判为断
git -c http.sslVerify=false ...         # 仅限自签/中间人代理环境，公网仓库不要关
```

写成 `-c` 前缀做单次试验，确认有效再 `git config --global`，避免全局设置影响其它仓库。

Windows 侧三个高频坑：

- **MSYS `/tmp` 不跨调用**：Git Bash 里 `curl -o /tmp/x` 写的临时目录可能在下一次调用就不在了。下载目标用 `$USERPROFILE/文件名` 或绝对 Windows 路径。
- **zip 里有一层子目录**：多数 release 包内是 `app-v1.0.0-windows-x86_64/`。解压后要把二进制从子目录移到目标 bin 根（`mv <子目录>/*.exe . && rmdir <子目录>`），否则调用方找不到。
- **含中文的 JSON 负载不要写在命令行上**：直接在命令行 `-d '{"description":"中文"}'` 会被 Windows 本地编码破坏，返回 400 `Problems parsing JSON`。把负载写成 UTF-8 文件后用 `--data-binary @payload.json` 发送；`gh api` 那条对应写法是 `--input payload.json`。

### TLS 后端替换：schannel 证书存储被隔离时改用 openssl

**现象**：`curl`/`git` 报 `schannel: AcquireCredentialsHandle failed: SEC_E_NO_CREDENTIALS`（“安全包中没有可用的凭证”）。多见于沙箱/受限运行环境把系统证书存储对该进程隔离了——此时直连、挂代理（CONNECT 隧道其实已建立）都会失败，但 `gh`（Go 二进制，自带 TLS 与系统根证书）通常不受影响。

**做法**：把 git 的 TLS 后端从默认 schannel 换成 openssl，并显式喂 CA bundle（Windows git / PortableGit 自带一份）：

```bash
# CA bundle 路径（PortableGit 自带，按本机实际位置；本机示例见文末）
CA="C:/Users/<你>/AppData/Roaming/WPS 灵犀/portable-git/PortableGit/mingw64/etc/ssl/certs/ca-bundle.crt"
# 单条命令带 -c 前缀，不写进 --global；受限且需代理时叠加 http.proxy
git -c http.sslBackend=openssl \
    -c http.sslCAInfo="$CA" \
    -c http.proxy=http://127.0.0.1:<本机代理端口> \
    ls-remote https://github.com/<owner>/<repo>.git
# 等价：GIT_SSL_CAINFO="$CA" git -c http.sslBackend=openssl ...
```

**出口判据**：`git ls-remote` 能打印远端 HEAD/分支即 TLS 通道打通；`clone`/`push` 同法带上前缀（`-c http.sslBackend=openssl -c http.sslCAInfo="$CA"`）。

**边界**：此招只解决 `git`（它可选 openssl 后端）。`curl` 后端仍是 schannel、受限环境未必有独立 CA 可用，直接取文件不可靠——REST 数据优先用 `gh`（挂 `HTTPS_PROXY`/`HTTP_PROXY` 代理走通）或顶 IP 取端点（本文件第四节）。本机实测可用的 CA bundle：`C:/Users/<你>/AppData/Roaming/WPS 灵犀/portable-git/PortableGit/mingw64/etc/ssl/certs/ca-bundle.crt`。

### 稀疏克隆与精准拉取的参数细节（主线见 github-access 第 3 步）

partial clone 与 sparse-checkout 是两件事，叠加才是"大仓库只取几个目录"的完整解法：

| 参数 | 作用 | 单独用的局限 |
|---|---|---|
| `--sparse` | 初始化工作区稀疏位，先只放根目录文件 | 不省 blob，文件对象仍全部下载 |
| `--filter=blob:none` | promisor 仓库：提交/树先给，blob 用到时再补拉 | 不控制工作区显示哪些目录 |
| `--depth 1` | 只取最新一层提交历史 | 与上面两者正交，历史极大时才叠加 |
| `--single-branch` | 只取一条分支的引用 | 换分支需再 `git remote set-branches` |

服务端前提：`--filter` 依赖 `uploadpack.allowFilter`（GitHub 已开）。服务端不支持时 git 会**静默忽略** filter、退化成整仓——判据是 clone 后 `git config --get remote.origin.promisor` 返回 `true`；返回空说明没生效，别以为省了流量。

cone vs 非 cone：`sparse-checkout init --cone` 按**目录**包含（自动带根目录文件，规则简单）；`--no-cone` 按 pattern 匹配（可精确到文件，但规则写在 `.git/info/sparse-checkout`，语法是 gitignore 反向匹配）。日常优先 cone，只有要挑单文件才切非 cone。

精准拉取的 SHA/tag 要点：

- 用完整 40 位 SHA，短 SHA 在浅克隆/partial clone 里可能因对象不在本地而失败。
- 轻量 tag `rev-parse <tag>` 即提交；附注 tag 得到的是 tag 对象，要 `rev-parse '<tag>^{commit}'` 才是提交——出口比对一律用后者。
- partial clone 里 `fetch origin <SHA> --depth 1` 会把该提交及其 blob 补进本地；之后 `checkout <SHA>` 才能离线用。
- `--no-checkout` 克隆后必须显式 `checkout <分支>`，否则工作区是空的，`sparse-checkout set` 设了目录也看不到文件。

Windows 侧坑：

- sparse-checkout 的目录参数用**仓库根相对路径**、正斜杠更稳；含空格的目录加引号。
- 稀疏工作区里 `grep -r`/搜索工具只覆盖已 checkout 的路径，别把"没命中"当"没有"。
- 中文路径在 Git Bash 里 `ls` 可能显示转义（`\350\264\272...`），改用 Python `pathlib` 或 PowerShell 核对真实文件名。


## 六、性能与稳定性：判据与取舍

连通性解决之后，慢与不稳是另一组问题。本节是 `github-access/SKILL.md` §6.5 的判据来源；只讲方法与取舍，不写易变的实测读数（具体数值随网络、仓库、机器变化，须当场重测）。

### 性能分层诊断（§6.5 第一步）

一次 GitHub 操作是若干独立耗时叠加，必须先定位瓶颈层再对症下药：

| 层 | 测法 | 慢/失败说明 |
|---|---|---|
| DNS | 系统解析与国内 DoH 对比 | 系统明显慢于 DoH、或返回异常段＝解析被污染 |
| TCP | 到目标 IP:443 建连计时（多次取中位数）| 超时＝端口/路由层阻断 |
| TLS | 握手计时 + 证书有效性 | TCP 通而 TLS 失败＝连接层干扰，hosts/DNS 无效 |
| TTFB | 发请求到首字节 | 握手快但首字节慢＝链路被限速/掐断 |
| git 层 | `git ls-remote` | 比 clone 轻；它过而 clone 卡＝流量/大文件问题 |

两条纪律：**判据用会实际使用的那个客户端测**（curl 通不代表 git 通，两者 DNS/连接栈不同）；**多次取中位数**，单次样本会被丢包或后台流量带偏。另一个实测结论：**DoH 收敛度不等于链路速度**——多家 DoH 都返回的 IP 未必最快，所以本技能云端产物的排序已改为「meta 官方 `/32` 活跃入口优先、收敛度次之；开 `--rank-by-latency` 时以实测延迟为第一判据」。hosts/顶 IP 只解决解析层，穿不过 TLS 层干扰和跨境丢包；后者只能靠合规代理或减小传输量。

### 克隆方式选型（§6.5 第二步）

GitHub 官方数据研究（不同仓库形态）与 git 文档给出的取舍：

| 方式 | 下载内容 | 适用 | 代价 |
|---|---|---|---|
| 全量 `clone` | 全部提交/树/blob | 小仓、改动分散、要跑全量测试 | 大仓最慢、最易中断 |
| `--depth 1` | 最新提交快照 | CI/部署，用完即弃 | GitHub 明确不推荐开发长期用；shallow fetch 服务端更贵 |
| `--filter=blob:none` | 全历史提交+树，blob 按需 | 开发者长期用（官方首选）| checkout/blame 首次触发补拉 |
| `--filter=tree:0` | 只要提交，树/blob 按需 | 要历史的一次性构建 | 后续 reset 需补大量树 |
| `--sparse` + blobless | 只落少量目录 | 大仓只看/改局部 | 需配 filter 才真省流量 |
| `scalar clone` | partial + sparse + 后台维护 | 超大仓长期维护 | 目录结构变为 `src/` 下 |

原则：**传输减量优先于调参数**；`--depth 1` 不是通用加速，按场景选；比较方式时看完整工作流（初始传输 + checkout + 后续 fetch），不是只看首次 clone 时间。

### 并行化与后台维护（§6.5 第三步）

git 多数并行开关默认保守，大仓/多端点才值得开，且按本机实测定核数、不全局照搬：

```bash
git -c fetch.parallel=0 -c submodule.fetchJobs=0 clone ...   # 0/小于1=用逻辑核数；多 remote/submodule 并行
git -c checkout.workers=0 checkout ...                      # 并行写工作区，SSD+多核受益；机械盘/少核可能更慢
git -c pack.threads=0 repack ...                            # pack 生成多线程，0=自动
scalar register                                            # 大仓：commit-graph/MIDX/prefetch/incremental-repack 转后台
```

后台维护（commit-graph 加速 log、MIDX 加速多 pack 查找、prefetch 预取对象让前台 fetch 更快）的价值在大仓才显现；本技能不预设具体线程数，现场测。

### 大文件分段下载（§6.5 第四步）

单连接被跨境限速时，多连接分段可提升吞吐；只用于公开产物，且必须校验：

```bash
aria2c -x 8 -s 8 -k 1M -c <url>                            # 每 host 8 连接、最小 1M 分片、可续传
# 或 curl Range 分段后合并：先 curl -sI 确认 Accept-Ranges: bytes，再按 --range 分块、合并、核对大小
```

前提与红线：服务端要支持 `Accept-Ranges`；连接数从小起（遇 429 降回来），别把分段当默认；下载后按主线第 5 步做哈希/`gh attestation verify` 校验——分段只改变搬运方式，不改变内容可信性。curl 新版本也在引入自动分段（`--split`），但版本尚新，不依赖它。

**断点续传的反模式（实测踩坑）：用「单个 `curl -C -` + 内建 `--retry`」，别用外层循环反复起 curl 竞争同一个 `.part` 文件。**

跨境大文件常中断，续传时最稳的写法是**一个** curl 进程自带重试与断点：

```bash
curl -sL --retry 30 --retry-delay 3 --retry-all-errors \
     --connect-timeout 30 -C - -o "<file>.part" "<url>"
mv "<file>.part" "<file>"          # 成功后才落名
```

`-C -`（resume from byte offset）让 curl 自己记住已传字节、断了接着续；`--retry` 把重试收在**同一进程**里。反模式是「外层 `while` 循环 + 每轮新起一个 `curl -C -` 写同一个 `.part`」：多个续传实例（或上一轮没退干净的外层循环）会**同时**往同一个 `.part` 追加，字节错乱、文件被污染，甚至**冲过目标大小**（比如 68,715,064 被写成 68,928,082 就再也对不上哈希）。判定是否落全只认「字节数 == 官方 size」这一个事实，不要信循环里 `sleep` 完就假设下完了。真要走外层看门狗，必须**保证同时只有一个 curl 在写**（先杀旧实例再启新实例），或干脆交给单进程的 `--retry`。

**需要「多线路 + 自动换线」时用 `scripts/gh_fast.py download`，不要拿 curl 硬拼。** 单连接被限速、且有多个镜像前缀可用时，curl 的 `-C -` 只会在一条慢线路上续；gh_fast 把下列机制封装好，命令见主线 §6.5「一键工具」。这些机制均经本地可控服务器端到端实测（含故意制造的慢线路/504/中断/无 Range，靠服务端请求日志与 md5 判定，不靠参数核对）：

- **分片落盘续传**：每段写独立 `.partN`（append，不重下已下字节）；合并前核对各段总长 == size，不符则保留断点、不拼坏文件；先写临时文件再改名，中途退出不留半个目标文件。
- **读循环测速自愈**：在读取循环内按间隔采样吞吐，持续低于阈值的线路视为被限速，主动断连、从磁盘断点换下一条线路续——注意必须放在读循环里；只在分段之间判断换线会被单次慢 `read()` 阻塞住，不起自愈作用（这是「看配置对、跑起来没用」的典型坑）。
- **故障线路拉黑**：线路级状态码（限流/网关超时/鉴权失败等）命中即把该线路加入本轮黑名单，后续分段直接跳过，不在死线路上反复重试；连续多条都失败则停止，避免全网故障时空等。
- **线路池与测速择路**：主 URL 与 `--mirror` 前缀组成线路池；`--speed-rank` 先对每条线路实测一小段吞吐、按降序排（只把真拉到数据的排前面），慢的沉底。size 探测也要在 mirror 间兜底——主线路故障时 size 会探成 0，若只看主线路会误判成「不支持 Range」而只下 1 字节。
- **服务端不支持 Range**：探测无 `Accept-Ranges` 时整包单连接下载（仍断点续）；size 完全探不到时按 EOF 收尾，不拿 size=0 当「已下完」。
- **分片起始线路分摊**：多线路时第 i 个分片从第 i 条线路起跑（轮转），而不是所有分片都压第一条——把多条线路的带宽叠加起来；单线路时自然退化为同一条。判据：首轮要能在多条线路上都看到请求，且合并 md5 一致；若所有分片仍挤一条，说明分摊没生效。

借鉴但未吸收的两点，记此备查、不写进脚本：一是「全局速度掉到峰值一定比例、连续几轮后让所有连接重连，赌落到更快节点」——本机可控服务器测不出「换节点」的真实收益，强行实现只会引入反复重连的风险，故只保留上面已被实测覆盖的分片级换线；二是「按系统/架构给 Release 资产自动归档文件夹」——那是下载管理器的业务功能，不属于「取到文件」这条主线。实测阈值（判定比例、冷却、分片数）都是易变量，集中在脚本顶部常量、按现场调，不散落到文档正文。

红线不变：只用于公开产物、下载后按主线第 5 步做哈希/`gh attestation verify`——分段与换线只改变搬运方式，不改变内容可信性；阈值与连接数从小起、按现场实测调，不写死在具体数值上。

## 相关

- 主线流程：`../github-access/SKILL.md`
- 推送侧的多 IP 脚本（`push_repo.sh` 的退出码与为什么关 TLS 校验）：`push.md`
- 运维命令：`ops.md`
