# GitHub 访问资料包 · 云端 Action 设计方案

> 本文件是 `github` 技能的资源文档；在仓库中位于 `skills/github/references/access-pack.md`，对应 Action workflow 位于仓库根 `.github/workflows/update-hosts.yml`。

## 一、问题定义与核心矛盾

要产出「国内家庭宽带真正可连通」的 GitHub 访问资料，必须先承认一个所有人容易踩的坑：

> **GitHub 官方 Actions runner 在海外（Azure / 美国）。从海外测出的「延迟最低 IP」「可连通性」，跟国内用户经运营商出口访问的结果可能完全相反。**

对照本轮研究的四个现成项目，它们无一例外都在官方 runner 上生成，因而都有结构性缺陷：

| 项目 | IP 来源 | 致命弱点 |
|---|---|---|
| GitHub520 | 搬运 `raw.hellogithub.com/hosts.json` | 自己不生成，依赖上游 |
| gh-hosts | runner 上 `dns.lookup` 系统解析 | 海外 DNS 结果，取第一个不验证 |
| GitHub-IP-hosts | 海外 DoH + TCP 443 测速 | DoH 出口与测速都是海外视角 |
| fetch-github-hosts | 客户端拉源 / 服务端系统 DNS | 自身不测速，只搬运 |

**本方案的定位**：在**纯云端 runner** 上，用「与 runner 物理位置无关」的信号逼近国内视角；并把国内访问 GitHub 所需的其他资料一并产出。全程不依赖本机。

## 二、云端可行性的关键证据（不是本机推断）

runner 在海外，方案要成立，必须先证明两件事在云端可达——已用云端出口（与 runner 网络位置相近）实测：

| 云端调用 | 出口 | 实测结果 |
|---|---|---|
| `api.github.com/meta` | 云端 | ✅ 可读，web 115 / git 135 / ssh_keys 3 / domains 7 组 |
| 阿里 `dns.alidns.com/resolve` | 云端 | ✅ `github.com → 20.205.243.166`（官方段内）|
| 腾讯 `doh.pub/dns-query` | 云端 | ✅ `github.com → 57.155.223.240`（官方段内）|
| 腾讯 `1.12.12.12/dns-query` | 云端 | ✅ `github.com → 57.155.223.240`（官方段内）|

**关键机理**：DoH 的解析视角取决于**递归服务器的出口**，而非发起查询的 runner。阿里/腾讯递归出口在国内，所以哪怕 runner 在海外，拿到的仍是「国内 GSLB 针对国内调度的 A 记录」。这正是方案能脱离本机、在云端成立的根本原因。

## 三、设计灵魂：三种与 runner 位置无关的信号

1. **国内递归 DoH**：阿里 / 腾讯 / 1.12.12.12，递归出口在国内，返回国内调度结果。实测 github.com 在多个 anycast IP 间轮换、TTL 仅 5~60 秒。海外 DoH 默认关闭（`--no-overseas`），避免污染视角。

2. **`api.github.com/meta` 动态白名单**：GitHub 官方段已膨胀到 web 115 / git 135 段，含大量 `4.x/20.x/48.x/57.x/172.x/9.x` 新段——**任何静态白名单都早已失效**。脚本现拉 meta，只保留官方段内 IP。实测剔除 `github.dev→20.43.185.14`、`gist→37.61.54.158` 等，防污染生效。

3. **多源 DoH 收敛度排序**：`score` 主体 = 收敛度（几家 DoH 都返回同一 IP）> meta 精确 /32 入口 > 稳定段前缀。**海外延迟默认不参与**——实测已证明海外探测会误杀：同一批 IP 在本机（国内）全部 TCP/TLS 连通，而 github.community 在海外返回 301、user-images 超时，若拿海外存活做判据会错删国内可达节点。

**存活验证降级**：`--verify-overseas` 默认关闭，开启后结果仅写入 `report.json` 的 `overseas_probes` 供参考，不参与排序与剔除。

## 四、处理流水线（`skills/github/scripts/generate_hosts.py`）

```
云端 runner:
  拉取 api.github.com/meta（3次重试 + 缓存兜底；绝不硬编码静态段）
  → 读 skills/github/scripts/domains.json（域名分5组，每组带探测路径/状态码/严格度）
  → 每域名：国内DoH多源并发解析(统计收敛度)
       → meta官方段白名单过滤 → 按收敛度排序取前N(--max-ips默认3)
  → 输出 hosts / hosts_single
  → 从同一份 meta 派生其它资料（见第六节，零额外网络成本）
  → 写 report.json（解析/剔除/收敛度全证据）
  → workflow Validate 关卡 → 有变化才 commit（幂等）
```

## 五、目录结构

```
<repo>/                                  # github-skill 仓库根
├── .github/workflows/update-hosts.yml   # Action（必须放仓库根才会被执行）
└── skills/github/                       # gh skill 虚拟文件树（技能本体）
    ├── SKILL.md                         # 技能入口（本文件由它第4节指针引用）
    ├── scripts/
    │   ├── generate_hosts.py            # 生成脚本（纯标准库，零依赖，无本机路径）
    │   ├── _net_common.py               # DoH/meta 公共原语（probe/repair/generate 共用，消除重复）
    │   ├── domains.json                 # 域名分组策略
    │   └── .meta_cache.json             # meta 缓存（网络失败兜底，随仓库提交；脚本默认指向它）
    ├── references/
    │   ├── access-pack.md               # 本文件：设计方案
    │   └── ...                          # 其它既有参考文档
    └── output/                          # Action 定时产出（供订阅）
        ├── hosts / hosts_single         # hosts 列表（多IP / 单IP）
        ├── known_hosts                  # SSH 主机公钥（防中间人）
        ├── ssh-fingerprints.txt         # SSH 指纹校验清单
        ├── official-ips.txt             # 分类官方 IP 段（防火墙/分流）
        ├── official-ips-actions.txt     # Actions runners IP 段
        ├── official-domains.txt         # 官方域名清单（分流/代理规则）
        ├── commit-signing-key.asc       # commit 验签公钥
        ├── meta_snapshot.json           # meta 原始快照
        └── report.json                  # 生成证据
```

## 六、第 2 问：hosts / DNS / IP 之外，国内访问 GitHub 还需要什么，能否一并获取

**结论：能，而且几乎零额外成本**——`api.github.com/meta` 一个接口就返回下列全部权威数据，Action 一次拉取即可全部派生。

访问 GitHub 是分层链路，hosts/DNS/IP 只解决了「域名指向哪个 IP」。完整的访问与信任还需要：

| 层次 | 还缺什么 | 来源 | 本方案是否一并产出 |
|---|---|---|---|
| SSH 接入 | 主机公钥（防中间人）、指纹核对 | `meta.ssh_keys` / `ssh_key_fingerprints` | ✅ `known_hosts`、`ssh-fingerprints.txt` |
| 网络准入 | 全量官方 IP 段（web/api/git/pages/packages/codespaces/copilot…）| `meta.<各类>` | ✅ `official-ips.txt`、`official-ips-actions.txt` |
| 分流规则 | 官方域名清单（含 Actions/copilot 的 Azure 依赖域）| `meta.domains` | ✅ `official-domains.txt` |
| 供应链信任 | commit 签名公钥（验 `git log --show-signature`）| `meta.commit_signing_keys` | ✅ `commit-signing-key.asc` |
| 可追溯 | meta 原始快照 | 同一次拉取 | ✅ `meta_snapshot.json` |
| 凭证 | 个人 token / SSH 私钥 | —— | ❌ 属用户隐私，绝不能进公共仓库 |

几点说明：
- **SSH 主机公钥**是 hosts 之外最关键的一环：国内 SSH 访问 GitHub（尤其 22 端口被干扰时走 443）最怕中间人，官方 `known_hosts` 直接可用。
- **官方 IP 段与域名清单**用于防火墙白名单、Clash/Surge 分流规则、代理例外——这正是本地 `github` 技能 `access.md` 里「按 host 分组」判据的权威数据源。
- **commit 验签公钥**配合下载源码后的 `git verify-commit`，呼应「镜像站取回内容必须验」的安全红线。
- **不产出**：凭证、代理节点、第三方镜像前缀——前者涉隐私，后两者不稳定/不安全，方案不碰。

## 七、触发与订阅

- **触发**：每 4 小时 + 手动 `workflow_dispatch` + 脚本改动 push。anycast 轮换快，4 小时刷新保鲜。
- **订阅**：SwitchHosts 订阅 `hosts` / `hosts_single` raw 链接；两文件用 `# >>> github-hosts-begin >>> / # <<< ...end <<<` 标记包裹，便于整体识别与一键移除。其它文件为按需取用的资料包。

## 八、产物如何融入本地工作流（按问题定位，即用即取）

云端产物有双重身份：**对外供订阅**（第六节）＋ **本地技能启动时的权威基线**。local 与云端跑同一份 `generate_hosts.py`、同一套 `_net_common.py` 原语，行为一致、结果一致（确定性派生文件由 meta 决定，逐字相同）。遇到下列问题时，按此流程取用对应产物，不必现场重算：

1. **SSH 连 GitHub 怕中间人**（尤其 22 端口被干扰改走 443 时）→ 用 `output/known_hosts`：核对或写入 `~/.ssh/known_hosts` 的 GitHub 主机公钥，来源 `api.github.com/meta` 官方，可与 `ssh-fingerprints.txt` 交叉核对。这是纯增益，与「动态发现 IP」无关，不改连接判据。**勿用现场 `ssh-keyscan` 的结果直接替换**：实测顶官方 IP 连接返回的 SSH banner 有多种（负载到不同后端），现场抓取可能只拿到当次后端；meta 的三把公钥才是完整权威集。

2. **probe 发现候选 IP 想用官方段校验、又想少拉一次 meta** → 给 `github-push/scripts/probe_github_net.py` 传 `--whitelist output/official-ips.txt`：脚本用产物里现成的 720 个官方段采样，跳过现场 `fetch_meta` 这一次往返；不带该参数则回退原行为（现场拉 meta），两者候选发现逻辑一致。产物是定时刷新的快照，比现场多一次网络拉取更省时也够新。

3. **下载源码/镜像站取回内容要验签** → 用 `output/commit-signing-key.asc` 导入后 `git verify-commit <sha>` / `git log --show-signature`，呼应「镜像取回必须验」的红线。

4. **配防火墙/Clash/Surge 白名单或分流规则** → `output/official-ips.txt`（分类官方段）、`output/official-domains.txt`；后者**大部分是 Actions/copilot 的 Azure 后端域**（`*.blob.core.windows.net`、`pipelinesghubeus*`、`productionresultssa*` 等，占绝对多数），并非国内访问 GitHub 网页/克隆会碰到的域名——分流规则按需取用，不要整份当成「日常访问域名」。`official-ips-actions.txt` 是数千条 Actions runners 段，单独取用避免污染主清单。

5. **要 hosts 加速/订阅** → 才用 `output/hosts`、`hosts_single`。注意立场：本地技能主线（[access.md](./access.md)）坚持「动态发现优于静态 hosts 列表」，因为静态列表会过期；这两文件定位是**外部订阅分发**，本地即时连接仍走 `probe_github_net.py` 当场 DoH + 同段邻居 + meta 采样。两条路线一脉相承、不矛盾：一个面向发布、一个面向即时。多 IP 版 `hosts` 是首选；`hosts_single` 把每个域名压到单一 IP，对 raw/assets 这类 Fastly 段域名可能因链路瞬时波动而超时，资源下载优先用多 IP 版。`domains.json` 的 `exclude_from_single` 列出不进单 IP 版的域名（当前为 `gist.github.com`）——它存在 SNI 层阻断、单枚 IP 无法回退，钉进 hosts 反而比走系统解析更糟；单 IP 版文件头会注明排除项，被排除域名请用多 IP 版或代理。

> 统一入口：`scripts/generate_hosts.py` 本地默认 `--cache scripts/.meta_cache.json`，网络受限（如本机 GitHub API 403 rate limit）时自动用缓存兜底并打印过时告警，开箱即跑；缓存超过 `--max-cache-age-days`（默认 7 天）则**拒绝兜底**并提示联网更新（过时白名单会误杀新 IP，比跑不出来更危险），传 0 可显式放宽。云端 workflow 显式传同一路径并把刷新后的缓存提交回仓库。域名自身解析不到白名单内 IP 时（如 codeload），按 `domains.json` 的 `reuse_ips_from` 复用已验证同源 IP；整组无 IP 时不输出空标题行。`domains.json` 每组的 `allow_status`/`strict` 仅在显式 `--verify-overseas`（国内 self-hosted runner）时用于剔除 GET 无响应的 IP——默认云端不开启，避免海外视角误杀，这正是「不在海外判存活」哲学的落点。

## 九、验证记录（分两层，边界诚实）

**A. 云端网络行为**（webfetch 云端出口实测，见第二节表格）：meta 与三家国内 DoH 均可读、返回官方段内 IP——证明「IP 发现」环节在云端成立，不依赖本机。

**B. 本机脚本逻辑验证**（2026-12-16，本机仅验证代码正确性，不代表云端网络）：

| 验证项 | 结果 |
|---|---|
| 语法门禁 | `py_compile` 通过 |
| 端到端全量（离线 meta + 国内 DoH） | 23 域名 21 产出、覆盖率 91% |
| 白名单负向测试 | `1.2.3.4`/`37.61.54.158`/`20.43.185.14` 全拦截；`57.155.223.240` 放行 |
| 派生产物 | 7 个文件全非空；known_hosts 含官方 ed25519/rsa/ecdsa 三密钥 |
| workflow Validate 关卡 | 用全量产出复跑，全部断言通过 |

**C. 真实云端 runner**（推送后自动触发）：v1.1.0/v1.2.0/v1.3.0 推送后 GitHub Actions 均自动触发并 `completed/success`，产出由 `github-actions[bot]` 提交回 main——完整 workflow 在官方 runner 上端到端跑通。

**D. 产物逐条实测**（2026-12-16 本机国内网络，直连 IP:443 + SNI，跳过系统 DNS/代理）：hosts 55 条 TCP 55/55、TLS 53/55、证书 SAN 53/55（2 条失败＝gist SNI 阻断 + 一条瞬时抖动）；hosts_single 21 条 TCP 21/21；official-ips 736 段全合法且与 meta 逐类一致、hosts 17 活 IP 全覆盖；official-domains 251 域名 DoH 实测 243 解析成功、8 个裸父域无 A（正常）；known_hosts 三把公钥经 `ssh-keyscan` 顶官方 IP 实测逐字一致、指纹吻合、commit key 格式正确。A/B/C/D 四层合起来覆盖全链路。

## 十、局限与边界

1. **官方 runner 在海外**：本方案用国内 DoH + 收敛度**逼近**国内视角；真正国内实测需换国内 self-hosted runner（`runs-on: [self-hosted, domestic]`）并加 `--rank-by-latency --verify-overseas`，脚本无需改动。
2. **IP 会翻转**：只在生成时刻有效，4 小时刷新即为此，勿当永久真理。
3. **收敛度是近似信号**：是「大概率可用」的统计判断，不保证对每个运营商最优。
4. **meta 及时性**：拉取失败且无缓存、或缓存超过阈值时脚本主动 fail（无白名单/过时白名单产出不安全），不降级。
5. **gist.github.com 的 SNI 阻断**：本机实测该域名 SNI 在握手阶段被重置（换任何官方 IP 都一样），属 hosts 无法解决的连接层阻断；此时需代理，不要误判为清单失效。
6. **codeload 复用**：codeload.github.com 常与 github.com 共享前端；其自身 DoH 结果被官方段剔除时，按 `domains.json` 的 `reuse_ips_from` 复用 github.com 已验证 IP（证书含 `*.github.com`，实测可服务），避免产出空组。
7. **收敛度不保证 HTTP 层可用**：国内 DoH 收敛度高的 IP 也可能握手成功却不供 HTTP（实测 `github.com@20.6.7.17`）；多 IP 版 `hosts` 用冗余覆盖（同域名另 IP 正常），单 IP 版无冗余。要按 HTTP 状态剔除这类 IP，须在国内 self-hosted runner 上开 `--verify-overseas`（此时 `allow_status` 生效）；云端默认不开，绝不拿海外探测结果当国内判据。

## 十一、与本地 `github` 技能的关系

本地技能 `references/access.md` 立场是「动态发现优于静态 hosts 列表」——用 `probe_github_net.py` 当场 DoH + 同段邻居 + meta 采样发现 IP。本方案是这条哲学在「云端定时发布」场景的落地：静态列表会过期，就用最接近国内视角的数据源 + 动态白名单 + 高频刷新把缺陷压到最低。两者一脉相承；第六节的派生资料正是 `access.md` 所需权威数据的自动化供给。
