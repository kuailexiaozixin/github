# 推送通路的选择依据（push 参考）

本篇只回答"为什么这么选"，不给流程。流程与命令在 `github-push/SKILL.md`。

## 为什么推送与核对要用两个域名

`git push` 打的是 `github.com`（智能 HTTP 协议），核对远端提交打的是 `api.github.com`（REST）。两个域名各自解析、各自故障，因此"推不动"不代表"读不到"，反之亦然。这条独立性是本技能把核对放在 api 侧的原因：推送通道拥塞时，读取通道通常还能用，能在几十秒内确认提交到底有没有落库，不必等 `git fetch` 重试。

同一独立性也解释了为什么 `gh` 命令与 `git` 命令的失败要分开看：`gh` 的读写走 `api.github.com`，`git` 走 `github.com`（`gh repo clone` 这类把 git 动作转交给本机 `git` 的子命令除外，它跟着 `github.com` 那条通道）。`gh api` 成功不代表能 push，push 失败也不代表 `gh` 不可用。

## 顶 IP 为什么用 curloptResolve 而不是 insteadOf

**这一节推翻过一版结论，记下过程，免得再改回去。**

早期版本用 `url.https://<ip>/.insteadOf=https://github.com/` 把域名替换成 IP。2026-11-10 实测这条路**六个 IP 全部失败**（结论在 2026-12-10 仍成立）：

```
fatal: unable to access 'https://140.82.113.4/kuailexiaozixin/github.git/':
  Failed to connect to github.com:443 after 21301 ms
```

注意报错里的主机名是 `github.com` 而不是那个 IP——`insteadOf` 只改 URL 字符串，git 仍要对**原域名**解析一次，DNS 被阻断时连接在拨号前就失败。同一秒用 `curl --resolve` 打同一个 IP 却回 200，所以问题不在 IP，在这条写法本身。

换成 `http.curloptResolve=github.com:443:<ip>`（git ≥ 2.55）之后，**六个 IP 全部成功**返回同一个 HEAD。区别是它在 libcurl 的连接层直接给出「域名→IP」映射，不经过 git 自己的解析。

代价仍是必须 `http.sslVerify=false`：IP 与证书里的域名不匹配是必然的，这条路径上不验证服务端证书，凭证在中间人场景下可被读取。判断标准没变——只有直连与代理都确认不通才用它，能直连就不要顶 IP。

脚本用的是 `git -c`，配置只活在单条命令里，不落进仓库的 `.git/config`，执行后无需清理。

## 为什么 token 走 extraheader 而不是 URL

脚本用 `http.https://<ip>/.extraheader=AUTHORIZATION: basic <base64>` 携带凭证，而不是把 token 拼进远端 URL。差别在于失败时 git 会回显完整 URL，token 就此进入终端输出与任何日志采集；extraheader 的回显只有 `AUTHORIZATION: basic ...` 这一层，不会带出凭证值。这是脚本层面保证"token 不落屏"的机制，不能改回 URL 内嵌写法。

Basic 用户名固定为 `x-oauth-basic`，配合 `gho_` 前缀的 OAuth token 使用；classic PAT（`ghp_` 前缀）同样接受这个占位用户名。

## 为什么代理端口不写死、也不维护「代理池」

固定端口的写法（`127.0.0.1:7897`）在这台机器上多次被证伪：2026-09-25 五个常见端口全关；2026-11-10 上午 7897 在监听、下午关闭；2026-12-10 复测 12 个常见端口（7897/7890/7896/7891/1080/1081/10808/10809/8080/8888/33210/2080）全部 CLOSED、env 与 git 全局代理均为空。端口能不能用取决于「此刻本机有没有开代理客户端、它监听哪个口」，这是**运行时状态**，写进文档只能写「怎么探」。

也考虑过维护一个端口池轮询——不成立，理由是代理不是 GitHub 提供的东西：

- 代理端口由本机的代理客户端决定（Clash / v2ray / 系统代理各不相同，用户随时会改），**不是一组「GitHub 的可用入口」**，扫不到就说明这台机器此刻没有代理，换多少端口都扫不出来。
- 无脑扫全网段既慢又会误撞到本机不相干的服务（数据库、调试端口），拿它们的响应当「代理可用」判据。

所以做法是：给一组**常见候选端口**做 150ms 级快探（覆盖绝大多数客户端的默认口），探到就用、探不到就走下一条通路。这不是「固定的一个值」，也不是「无限池」，而是「有限候选 + 当场判定」。

**真正需要遍历选择的是 IP 池，不是端口。** GitHub 的 `github.com` / `api.github.com` 前端有多组 IP，每一组的可达性随时在变（2026-11-10 六枚 github.com 前端五枚 200、一枚 000；2026-12-10 候选里三枚 200、一枚 000、一枚 400，且 DNS 解出的那枚直连不通、顶 IP 才通），这才是该逐个探测并按结果挑一个用的地方——`push_repo.sh` 探的就是这个。

## 为什么 token 从注册表兜底读

`setx` 写入的是 `HKCU\Environment`，只对新启动的进程生效。已经开着的 shell 里读 `GITHUB_TOKEN` 会读到空，脚本因此加了 `winreg` 兜底：环境变量取不到时直接查注册表。这个兜底解决的是"刚配完 token 就运行脚本"这一个场景；如果注册表里也没有，脚本按 `NO_TOKEN` 退出，不会静默降级成匿名推送。

## 为什么代理要"当场探"而不是写死

同一台机器几天的读数都相反（以下均为**历史读数，不是当前状态**）：2026-09-25 五个常见端口全部无监听、`github.com` 直连可用；2026-11-10 则 7897 在监听、`curl` 直连三个 host 全是 000，而 `git` 仍"能用"——那天是因为 git 全局配置里有一条 `http.proxy`；2026-11-11 该配置已为空、git 真直连被 reset、顶 IP 候选全部不可达，但 `gh` 直连可用；2026-12-10 无代理、12 个常见端口全关，`github.com` DNS 污染到 `57.155.223.240`（直连不通、顶 IP 通），而 `api.github.com` 直连 200。有没有代理、哪个 host 通，取决于当场状态，都不由机器决定。所以第 2 步先探端口、并先查 `git config --global --get http.proxy`，再决定走哪条；**不要拿任何一天的读数当默认值**。

## IP 候选怎么来（不再手工维护固定列表）

`push_repo.sh` **不再写死任何 IP**。运行时由同目录的 `probe_github_net.py --candidates` 当场发现候选：DoH 解析 `github.com` → 取同 /24 段邻居 → 解析 `api.github.com` 后取 meta 的 web 地址段采样。脚本拿到候选后逐个用 `git ls-remote` 实测，第一个能通的就用来推。

**因此 `references/access.md` 第一节的 IP 表只是历史测量记录，不是脚本的 IP 来源**；两边不再需要「同步改」。任何 IP 只在当次探测有效，跨会话、跨小时都作废，不要抄表里的地址写进脚本。改完按 `github-push/SKILL.md` 第 4 步跑一次，退出码为 0 才算完。

## 应急反例：git 层全断时用 Git Data API 补推（不是常规通路）

2026-11-11 遇到过一次：git 真直连被 reset、运行时发现的候选 IP 两轮全部连不上、只有本机代理能推，但 `gh` 直连 `api.github.com` 可用，且那一次任务**当次**另有「不开代理」的约束。当时用 GitHub 的 Git Data API 完成了推送：`POST /git/blobs` 逐文件建对象 → `POST /git/trees`（带 `base_tree` 为远端默认分支当前 tree）→ `POST /git/commits`（`parents` 为远端默认分支当前 SHA）→ `PATCH /git/refs/heads/<默认分支>`（`force=false` 快进）。当次该仓库默认分支是 `main`；换仓库先查 `.default_branch`，不要照抄。

**这是应急手段，不写进 `github-push` 主流程，理由是使用它有实质代价**：

- **绕开推送保护**：GitHub 的密钥扫描与规则拦截（GH013）挂在 git push 链路上，用 API 直接建对象可能不触发。用它之前必须自行按 `github-skill` 第 7 节③扫一遍凭据字面量，不能省。
- **绕过本地校验链**：不经过本地钩子、不经过 `push_repo.sh` 的多 IP 探测与 `git ls-remote` 预探。
- **本地不留对象**：commit 由 API 在远端创建，本地对象库没有它，`origin/main` 会停在旧 SHA，直到下次 `git fetch`。试图用 API 返回的元数据在本地重建 commit 对象，SHA 也对不上（GitHub 对象含额外字段），**不要伪造**。
- **作者信息变化**：commit 的 author/committer 变成 API 调用账号与服务器时间，与本地提交不同。

**「不开代理」不是本技能的长期规矩**：那只是某一次任务的当次约束。正常情况按第 2 步当场探测选通路，代理可用就用代理，不要为了绕开它去走这条路。

若确需使用，必须守住三道门：

1. `PATCH /git/refs/heads/<默认分支>` 之前先 `GET` 该 ref，确认它仍等于预期的基底 SHA（防并发覆盖别人刚推的提交）。
2. **内容指纹硬门**：API 返回的 `tree.sha` 必须等于本地发布树 `git rev-parse HEAD^{tree}`，不一致立即中止、绝不写 ref。
3. `force=false`，只允许快进；默认分支与 tag 都不做强制更新。发布后按 `github-skill` 端到端流程第 ⑥ 步回查远端内容，不能只看 API 返回 201。

## 相关

流程：`github-push/SKILL.md`。IP 数据与重测：`references/access.md`。技能仓库发布流程与假绿判据：`github-skill/SKILL.md`。
