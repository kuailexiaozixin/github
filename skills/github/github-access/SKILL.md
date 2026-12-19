---
name: github-access
description: "GitHub 访问与克隆子技能——国内网络下把代码取到本地：整仓克隆、浅/稀疏/单分支克隆、免克隆读目录与文件、release 与 workflow 产物下载、REST 端点手搓、下载结果校验；浏览器打不开 GitHub 时诊断并修复系统代理/DNS/hosts 配置、恢复浏览器访问。覆盖 gh repo clone/read-file/read-dir、gh release download、gh run download、gh attestation download、gh api。触发关键词：访问 GitHub、克隆仓库、git clone 慢/失败、Connection reset、下载 GitHub 文件、不克隆只看代码、取 release 产物、下载 artifact、GitHub 网络不通、raw 打不开、浏览器打不开 GitHub、无法访问 GitHub 网站、恢复浏览器访问、修复访问、DNS 污染、代理残留、hosts 钉死。"
---

# GitHub 访问与克隆（access）

把 GitHub 上的东西取到本地。主线依次是判需求、选通道、取回本地、校验，取不到就升级通道再来一遍。国内网络下 `github.com` 直连不稳，所以"选通道"这一步不能跳。

按 host 分列的可用 IP、镜像/代理实测、REST 端点清单、git 传输参数与 Windows 落盘坑，都在 `../references/access.md`；本文件只写流程，数据改动只在那份文件里做。

## 前置准备（只列材料）

- 目标对象的定位：`owner/repo`，以及分支/标签/提交 SHA；release 产物要版本号；workflow 产物要 run ID
- 是否需要凭证：公开仓库与公开 release 不登录也能取；私有仓库、或想吃满 5000 次/小时配额要有 token（见 github-cli 的登录主线）
- 本机是否挂了代理、监听端口是多少（决定第 2 步能不能升级）

## 1 判需求：要整仓，还是只要内容

**输入**：用户的一句话需求，翻译成下面四类之一。

| 要什么 | 取法 | 别用 |
|---|---|---|
| 要在本地跑、改、提交 | 第 3 步克隆 | 打 tar 包（没有 git 历史，之后推不上去） |
| 只要读几个文件/看目录结构 | 第 4 步免克隆读 | 整仓克隆（大仓库几十秒到几分钟） |
| 要发布产物（exe/zip/deb） | `gh release download` | 浏览器手点、curl 猜直链 |
| 要某次 CI 构建的输出 | `gh run download <run-id>` | 从 release 里找（可能没上传） |

**「别猜直链」具体在禁什么**：release 资产的正确 URL 只能从 API 拿——`GET /repos/{owner}/{repo}/releases`（按 `published_at` 取最新，`/releases/latest` 对 prerelease-only 仓库会 404）读 `assets[].browser_download_url`，它形如 `https://github.com/<owner>/<repo>/releases/download/<tag>/<资产名>`。**不要手拼这个 URL**：资产名会随构建版本变（`nanobot-0.5.4-setup.exe` → `nanobot-0.5.5-setup.exe`），拼错文件名拿到的是 GitHub 404 页而非文件；也不要把 API 的 `assets[].url`（`api.github.com/.../assets/<id>`）当下载链接用——那是元数据端点，返回 JSON。直链拿到后过第三方代理（如 `gh-proxy.com`）时，也只代理 `browser_download_url` 原样，api 域不吃。

取内容的成本梯度：**免克隆读 < 稀疏+精准克隆 < 全量克隆**。判需求时除"要不要本地跑"外，还要问一句"要整个仓库还是只要某几个目录、要不要钉到某个版本"——大仓库或只需部分目录时，先走第 4 步免克隆读或第 3 步稀疏克隆，不要默认整仓。

**出口**：确定了一类，进第 2 步。判不出来就问用户"要本地跑还是只看、要全部还是部分目录、要不要钉版本"，这是三条不同的通道成本。

## 2 选通道：三条都当场探，按结果挑一条（没有固定优先次序）

**输入**：目标 host（`github.com` / `api.github.com` / `raw.githubusercontent.com` / `codeload.github.com` / `objects.githubusercontent.com`）。

```bash
# 一条命令判定该类 host 今天是否直连可用
curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" --connect-timeout 5 https://github.com/
git ls-remote https://github.com/<owner>/<repo>.git        # 克隆类请求的最终判据
```

**动作**：三条通路各自独立探测，**用哪个客户端就先用哪个客户端探**——要 `git clone/fetch/push` 就用 `git ls-remote` 探，不要用 `curl` 的 200 代替（实测过 `curl` 通而 `git` 不通的同一秒）。探的顺序按成本排：直连 → 代理（先扫常见端口）→ 顶 IP。顶 IP 时 git 要用 `-c http.curloptResolve=github.com:443:<IP>`，**不要用 `url.<ip>/.insteadOf`**（后者在当前网络下六个 IP 全失败，机制见 `references/access.md` 第四节末）。IP 由 `probe_github_net.py` 当场发现（DoH → 同段邻居 → meta 采样），不要抄 access.md 表里固定地址；该表仅作历史参考，超过两周即失效。

**产出**：一个可用通道（直连 / 顶 IP / 代理），以及它的适用范围——`--resolve` 只对显式写了该 host 的命令生效。

**出口**：`git ls-remote` 有输出即通道打通。**gh 与 git 是两条路**：`gh` 打 `api.github.com` 且用自己的解析结果，`--resolve` 和 hosts 文件对它无效，所以顶 IP 只影响 `git`/`curl`。gh 那条不通时按需要什么选替代：只要 REST 那份 JSON，就用顶 IP 的 curl 直接取端点（写法见 `../references/access.md` 第四节末段）；需要 gh 子命令自己的产出（`gh pr checks`、`gh run view --log` 这类没有对应 REST 字段的），只能挂代理让 gh 本身走通。

## 3 克隆：先定范围，再定版本

整仓克隆不是默认动作。先在"只要部分目录（稀疏）"与"必须整仓（全量）"之间选，再决定是否把版本钉到 tag/分支/SHA（精准）。成本顺序：免克隆读（第 4 步）< 稀疏+精准 < 全量；大仓库或只需少数目录时优先稀疏+精准。

```bash
# 全量克隆——协议按 gh config，fork 会自动把上游加成 upstream 远端
gh repo clone <owner>/<repo>                       # 省略 OWNER 时用当前登录账号
gh repo clone <owner>/<repo> 本地目录              # 指定落地目录
gh repo clone <owner>/<repo> -- --depth=1          # git clone 的参数放 -- 之后
gh repo clone https://github.com/<owner>/<repo>    # 写了协议就按写的来，忽略 git_protocol
gh repo clone <owner>/<repo> --no-upstream         # 克隆自己的 fork 时不挂 upstream
gh repo clone <owner>/<repo> -u origin2            # 改 upstream 远端名（值可为 @owner）

# 传输量大时（按需求三选一，不要默认全量）
git clone --filter=blob:none --sparse <url> && git -C <repo> sparse-checkout set <目录>  # ① 只要部分目录（优先）
git clone --branch <tag或分支> --depth 1 <url>                            # ② 要钉版本（精准，见下节）
gh repo clone <owner>/<repo> -- --depth=1                                  # ③ 确实要整仓：只取最新提交
git fetch --unshallow                                                       # 浅克隆补回完整历史
```

何时仍要全量：改动分散在多个目录、要跑完整测试套件、要在未 checkout 的目录里搜索/引用、或仓库本身很小——这时稀疏的按需补拉反而更慢。

#### 稀疏克隆：只把需要的目录落到工作区（大仓库优先）

`--sparse` 单独用只是在工作区做路径过滤，文件对象仍会全部下载；真正省流量必须配 `--filter=blob:none`（partial clone：服务端先不传 blob，git 用到时按需补拉）。两者组合才有意义。

完整流程（cone 模式，按目录包含，绝大多数场景够用）：

```bash
git clone --filter=blob:none --no-checkout <url> <repo>       # 先只取提交与树，不落工作文件
git -C <repo> sparse-checkout init --cone                     # 开 cone 模式：按目录包含，自动带根目录文件
git -C <repo> sparse-checkout set <目录A> <目录B>             # 声明要哪几个目录（仓库根相对路径，空格分隔）
git -C <repo> checkout <分支>                                # 此刻才补拉这些目录的 blob
git -C <repo> sparse-checkout list                           # 出口：回显刚设的目录
```

一行等价写法（快速开一个稀疏仓库）：

```bash
git clone --filter=blob:none --sparse <url> && git -C <repo> sparse-checkout set <目录A> <目录B>
```

日常调整：

```bash
git -C <repo> sparse-checkout add <目录C>          # 追加一个目录，保留原有
git -C <repo> sparse-checkout set <目录A>          # 重写为只含这一个目录
git -C <repo> sparse-checkout reapply              # 手改 .git/info/sparse-checkout 后让工作区重算
git -C <repo> sparse-checkout disable              # 关闭稀疏、恢复全量工作区（不动历史）
```

非 cone 模式（要按文件名/通配精确挑文件，规则写进 `.git/info/sparse-checkout`）：

```bash
git -C <repo> sparse-checkout set --no-cone '/*' '!/docs/' '/docs/need.md'
```

边界：服务端须支持 partial clone（`uploadpack.allowFilter`）——GitHub 支持，自建 GitLab/Gitea 未必；不支持时 `--filter=blob:none` 被忽略、退化成整仓。稀疏只省工作区和 blob、不省提交历史，历史极大时再叠加 `--depth 1`。稀疏下 `grep` 没命中可能只是没 checkout，别据此断定"代码里没有"（见本节出口）。

#### 精准拉取：把版本钉到指定 tag / 分支 / SHA

"精准"是**版本维度**（与稀疏的"范围维度"正交，两者可叠加），目的不是省流量而是可复现——取到的必须是明确指定的 ref，不是默认分支当时的最新。与稀疏叠加时先建 partial clone 再 fetch 指定 SHA。按要拿到什么选：

```bash
# 克隆时就要指定版本
git clone --branch <tag或分支> --depth 1 <url>                # 按 tag/分支浅克隆
git clone <url> && git -C <repo> checkout <完整SHA>           # 取某个具体提交（对象需在本地或可补拉）
git clone --filter=blob:none <url> && git -C <repo> fetch origin <SHA> --depth 1   # partial clone 下补拉指定提交

# 已经克隆好，只要切到精确版本
git -C <repo> fetch --tags                                    # 拿到所有 tag
git -C <repo> checkout <tag>                                  # 切到 tag（detached HEAD）
git -C <repo> checkout -b <本地名> <SHA>                      # 从 SHA 建本地分支再改

# 不克隆，只读某个 ref 的文件（配合第 4 步）
gh repo read-file <path> --repo <owner>/<repo> --ref <tag|分支|SHA>
gh api "repos/<owner>/<repo>/contents/<path>?ref=<SHA>" --jq .content | base64 -d
```

**出口**：`git -C <repo> rev-parse HEAD` 与请求的 ref 解析值一致——用 `git rev-parse '<tag>^{commit}'` 取 tag 指向的提交再比对。tag 分轻量/附注两种，附注 tag 直接 `rev-parse <tag>` 得到的是 tag 对象本身，必须加 `^{commit}` 才是提交。参数细节与 Windows 坑见 `../references/access.md` 的「稀疏克隆与精准拉取的参数细节」小节。


**动作**：慢/中断时先加传输参数而不是重来：`git -c http.version=HTTP/1.1 -c http.postBuffer=524288000 -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=120 clone ...`（写成 `-c` 前缀做单次试验，确认有效再 `--global`）。顶 IP 克隆要 `git -c url.https://<IP>/.insteadOf=https://github.com/`，这条路在 github-push 里有已验证的脚本。

克隆 **fork 出来的仓库**时 `gh repo clone` 会自动加一条名为 `upstream` 的远端，并把**默认远端仓库设成上游**（帮助原文），之后不带 `-R` 的 `gh issue`/`gh pr` 命令会打到原仓库而不是你的分支库。三种处置：克隆前知道不要就加 `--no-upstream`；想留但换个名字用 `-u/--upstream-remote-name <名>`（值可为 `@owner` 形式）；已经克隆完的用 `gh repo set-default <你的>/<repo>` 纠正回来。另外两条默认行为：`OWNER/` 省略时按当前登录账号补全，仓库地址没写协议时按 `gh config get git_protocol` 决定走 HTTPS 还是 SSH。克隆之后要长期在这份 fork 上改动，接着走 github-fork 的第 3 步（把 gh 的默认远端仓库纠正回你自己的 fork）。

**产出**：本地仓库目录 + `git log -1` 有目标提交。

**出口**：先确认范围对了（稀疏时 `sparse-checkout list` 含目标目录，`ls` 能看到文件），再确认 `git -C <repo> rev-parse HEAD` 与远端 `git ls-remote` 的 SHA 一致；钉版本时按上方 tag/SHA 判据比对。克隆的是 fork 时还要多看一眼 `git remote -v`：`upstream` 是否存在、指向哪个仓库，以及默认仓库是否已按上段纠正到你的分支库——否则下一条 `gh issue comment` 会写到别人的仓库上。只要部分目录时先 `sparse-checkout set` 再看文件是否存在，别在没 checkout 的目录里 grep 到空结果就断定"代码里没有"。

## 4 不克隆取内容

**输入**：仓库定位 + 路径/tag/run ID。

```bash
# 看目录结构（免克隆；--ref 支持分支/标签/SHA）
gh repo read-dir --repo <owner>/<repo> --ref <ref>
gh repo read-dir docs --repo <owner>/<repo> --json name,path,type,size

# 读单个文件
gh repo read-file README.md --repo <owner>/<repo>                 # 终端里走分页器，管道里输出原文
gh repo read-file src/main.py --repo <owner>/<repo> --ref v1.2.0
gh repo read-file config/app.yaml --repo <owner>/<repo> --output ./app.yaml --clobber

# release 产物
gh release download v1.2.3 --repo <owner>/<repo>                  # 该 tag 全部资产
gh release download -p '*.deb' -p '*.rpm'                          # 不带 tag 取 latest，必须配 -p 或 -A
gh release download v1.2.3 --archive=zip -D ./src/                 # 取源码包到指定目录
gh release download v1.2.3 -O -                                    # 单个资产写到 stdout

# 某次 CI 构建的产物
gh run download <run-id>                       # 不带 run ID 取的是"最近一次"，跨 run 必须显式给
gh run download <run-id> -n app-build -D ./out/
```

**动作**：`read-file`/`read-dir` 的 help 标注为 preview，参数形态可能随 gh 版本变；脚本里长期用要先 `gh help repo read-file` 对一遍。默认拒绝输出含终端转义序列的文件，确认来源可信才加 `--allow-escape-sequences`；用 `--output` 落盘时写的是原始字节。私有仓库或需要更高配额时带 token（gh 自动用已登录凭证，curl 手搓要 `-H "Authorization: Bearer $GITHUB_TOKEN"`）。

**手搓 API 时的端点选择与响应诊断**：同一件事（读文件/比版本/发布物/CI/源码包/片段/活动）该选哪个端点、拿到非预期状态码怎么分诊，判据表在 `../references/access.md` 第四节的「端点选择器」与「响应诊断」两小节——按需求定端点后再发请求，遇到 403/429/302/410/202 先查表再决定停手还是重试，不要一律换方式重试。

**产出**：本地文件，或读到的内容。

**出口**：`gh repo read-dir` 能列到目标路径、`read-file` 的 `--json size` 与落地文件字节数一致。整仓打包不要克隆时用 `https://github.com/<owner>/<repo>/archive/refs/heads/<分支>.tar.gz`（走 `codeload.github.com`，顶 IP 时要用 codeload 那组 IP）。

## 5 校验取到的东西

**输入**：落地文件。

```bash
ls -l 目标文件                       # 只看大小不足以判定完整
./目标程序 --version                  # 二进制必须跑一次；中转站可能返回截断但大小正常的文件
gh release view <tag> --json assets --jq '.assets[] | "\(.name) \(.size)"'   # 与本地大小对照（需 gh 2.x 支持该字段）
sha256sum 目标文件                    # 官方给了哈希就对照哈希
gh attestation download 目标文件 --repo <owner>/<repo>       # 官方签名产物：先取证明（离线可用）
gh attestation verify 目标文件 --repo <owner>/<repo>         # 再验证明链，见 github-ops 第 5 步
```

**动作**：经第三方前缀站下载的，一律做运行验证或哈希对照后再使用；前缀站存在篡改风险，只用于取公开产物。

**出口**：三项任一成立即可宣布取到——版本号回显正确、哈希与官方一致、attestation 验证通过。

## 6 不通时的升级顺序

按顺序试，每步失败记录现象再进下一步，不要跳级也不要回退重试同一招：

1. `curl -sI https://github.com/` 与 `git ls-remote`：判是网络层还是仓库权限层。仓库 404 而站点 200，是仓库不存在或私有未登录，换 IP 无用。
2. `nslookup github.com`：解析失败/超时是 DNS 层，临时 hosts 可应急但 IP 会变（数据见 `references/access.md` 第一节）。
3. 体积问题：`--depth 1`、`--filter=blob:none`、`--sparse`、或改走第 4 步免克隆。
4. 要的是 REST 端点能返回的数据：用顶 IP 的 curl 直接取，不依赖 gh 连得上（写法与 IP 分组见 `../references/access.md` 第四节末段）。
5. 挂代理：`HTTPS_PROXY=http://127.0.0.1:<探到的端口> git -c http.proxy= clone ...`。端口要当场扫（常见候选见 `references/access.md` 第三节），不要照抄 7897。挂上代理后**去掉**所有 `--resolve` / `curloptResolve` / `insteadOf` 设置，否则流量绕过代理，两头不讨好。
6. 前缀站兜底：`https://ghfast.top/<完整 GitHub URL>`，取回必做第 5 步校验。
7. 都不行：把 `curl -v` 的报错原文与日期交给用户，说明是本机网络环境限制，不要连续重试。

**TLS 后端替换（受限/沙箱环境专用）**：若报错是 `schannel: AcquireCredentialsHandle failed: SEC_E_NO_CREDENTIALS`（安全包中没有可用的凭证）——典型于沙箱/受限运行环境把系统证书存储对该进程隔离了，直连与挂代理（CONNECT 隧道其实已建立）都会失败。这时把 git 的 TLS 后端从默认 schannel 换成 openssl 并显式喂 CA bundle，命令与边界见 `references/access.md` 第五节末。此招只救 `git`；`gh` 是 Go 二进制自带 TLS + 系统根证书，通常不受此隔离影响，仍按第 5 步挂代理走通。

## 6.5 慢、不稳、跑不动：性能诊断与提速

「能连通」不等于「跑得动、跑得快」。卡住时先按层定位瓶颈，再对症选型，最后才调参数——不要一上来就换线路或加并发。

**第一步 · 分层计时定位瓶颈**：依次测 DNS → TCP → TLS → TTFB → git 层，每层单独计时，找出耗时/失败发生在哪一层：

```bash
# DNS：系统解析 vs 国内 DoH 对比，差很大或系统返回异常段＝解析被污染
nslookup github.com 223.5.5.5
# TLS：看卡在 TCP 还是 TLS——ClientHello 后无响应＝TLS 握手被切断，换 DNS/hosts 无效
curl -v -m 15 https://github.com 2>&1 | grep -E 'Trying|Connected|Client Hello|SSL'
# git 层：比 clone 轻，只拉引用；这条过而 clone 卡＝流量/大文件问题，这条不过＝代理没套到 git
git ls-remote https://github.com/git/git HEAD
```

判读：系统 DNS 明显慢于 DoH → 解析层问题；TCP 通、TLS 失败 → 连接层干扰（hosts/DNS 救不了，需代理）；ls-remote 过而 clone 卡 → 数据卷/断点问题。判据细节与按 host 的慢点分布见 `../references/access.md` 的「性能分层诊断」小节。

**第二步 · 按场景选克隆方式**（此时若连通性已解决，慢多半是数据卷）：

| 场景 | 方式 |
|---|---|
| CI/部署，用完即弃、只要最新代码 | `--depth 1`（最快；注意后续 fetch 更贵，GitHub 不推荐开发长期使用）|
| 开发者长期用、要完整历史 | `--filter=blob:none`（blobless，官方推荐；checkout/blame 首次触发补拉）|
| 只看/改少数目录 | `--filter=blob:none --sparse` + `sparse-checkout set` |
| 超大仓长期维护 | `scalar clone` 或 `git maintenance register`（后台维护 + commit-graph + MIDX + prefetch）|

不要默认全量；也不要把 `--depth 1` 当通用加速——它牺牲历史、且 shallow fetch 在服务端更贵。方式选择的取舍与官方数据见 `../references/access.md` 的「克隆方式选型」小节。

**第三步 · 并行化与后台维护**（大仓/多端点才值得，按本机实测定线程数，勿全局照搬）：`fetch.parallel`、`checkout.workers`、`pack.threads` 默认多为 1，设 0 或 `<1` 让 git 用逻辑核数；长期仓库用 `git maintenance register` 把 commit-graph/repack/prefetch 转后台。命令与边界见 `../references/access.md` 的「并行化与后台维护」小节。

**第四步 · 大文件下载加速**：release/源码包这类单流被限速的，用 aria2 多连接分段（`aria2c -x 8 -s 8 -k 1M`）或 curl `Range` 分段；下载后必须按第 5 步做哈希/attestation 校验（分段只加速、不改变内容可信性）。前提：服务端支持 `Accept-Ranges`，且先确认连接数上限、避免触发限流。命令模板见 `../references/access.md` 的「大文件分段下载」小节。

**一键工具**：上面第一、二、三步的「延迟择优选 IP + 顶 IP 减量克隆 / 分段下载」已封装成本机脚本 `scripts/gh_fast.py`（纯标准库、跨平台）。`probe` 列出候选 IP 按实测 TLS 延迟排序、`download <url> -j 4` 分段并行下载、`clone <owner/repo> --mode blobless` 顶最快 IP 减量克隆（顶 IP 用 `curloptResolve` 而非 `insteadOf`，否则 SNI 证书校验失败）。`download` 还支持：分片落盘续传（中断不丢已下字节）、读循环内测速、慢线路主动断连换线、故障线路拉黑、`--mirror` 多镜像线路池、`--speed-rank` 先实测各线路吞吐再排序、`--sha256` 校验。工具把所有 IP/线路运行时发现、不写死；顶 IP 只绕 DNS，有系统代理时须先去掉 `http.proxy=`。小文件分段反而更慢（握手开销），只在单流被限速的大文件上用。上述机制的判据与取舍见 `../references/access.md` 的「大文件分段下载」小节。

**出口**：瓶颈定位到具体层，并选用了匹配场景的方式；提速后复测同一命令确认耗时下降，而不是只凭感觉。

## 7 浏览器打不开 GitHub（系统配置层，已下沉）

诊断与修复 WinINET 系统代理、系统 DNS/hosts 钉死、WinHTTP 的完整流程（含 `repair_github_net.py` 诊断脚本、8 个 `--apply` 动作、备份回滚与退出码表）在 `references/network-repair.md`。入口：浏览器打不开但 git/gh 可能通、或§6 升到顶仍不通；只改系统配置层，不碰 git/gh 自身配置。改系统配置前必须向用户确认并说明回滚方式。

**红线**：`http.sslVerify=false` 会去掉中间人防护，只在自签证书的企业代理环境里针对单条命令用（`git -c`），绝不写进 `--global`；不要为了拉一个仓库把全局 git 配置改掉，会影响其它仓库的推送。
