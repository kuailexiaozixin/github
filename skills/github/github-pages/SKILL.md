---
name: github-pages
description: "GitHub Pages 静态站点发布子技能——发布模式选型、分支发布与官方 Actions 部署工作流、自定义域名与防接管、gh 侧核对与排障衔接。只依赖官方 actions（checkout/configure-pages/upload-pages-artifact/deploy-pages）。触发关键词：GitHub Pages、静态站点、发布源、deploy from branch、deploy-pages、upload-pages-artifact、github-pages 环境、自定义域名、CNAME、apex、域名接管、DNS 验证、.nojekyll、gh-pages、个人主页、项目站点。"
---

# GitHub Pages 静态站点发布（pages）

Pages 把仓库里的静态文件变成公开网站：无后端、免费 HTTPS、推代码即上线。这条线管"怎么发、发什么模式、域名怎么绑"；构建逻辑本身是 workflow 写侧（github-actions），跑起来的排障在 github-ops 第 4 步。本线只依赖官方 actions，规则取自 GitHub Pages 官方文档与 gh 实测。

## 1 先选发布模式

| 场景 | 模式 |
|---|---|
| 纯静态 HTML / 使用 Pages 内置 Jekyll，不需要控制构建 | **分支发布**（Deploy from a branch） |
| 用 Jekyll 以外的生成器（Hugo、Next.js…）或要控制构建环境 | **Actions 部署** |
| 仓库里有符号链接 | 只能 Actions 部署（分支发布不支持） |

**分支发布的源位规则**：源分支任选，源文件夹只有两种——分支根目录 `/` 或分支的 `/docs`；推送源分支即触发发布。**坑**：选了 `/docs` 之后把该文件夹删掉，站点构建直接报"缺 /docs"错误，恢复文件夹或改源位才能修好。

**Actions 部署的开启**：Settings → Pages → Source 选 GitHub Actions，之后由 workflow 自己驱动；Pages 设置不锁定某个 workflow，只链接最近一次部署的运行记录。

**两个模式都适用的机制性事实**：Pages 站点在互联网公开（仓库私有也公开），敏感数据发布前移除；用 GITHUB_TOKEN 推的提交**不触发** Pages 构建（防自触发循环）；外部 CI 构建的产物提交到 gh-pages 分支时，Pages 会检测到无构建需求、只做部署段。

## 2 分支发布流程

1. 确认源分支存在 → Settings → Pages → Source 选 Deploy from a branch → 选分支与文件夹 → Save。
2. `.nojekyll`：站点根放这个空文件即跳过 Jekyll 处理，纯 HTML/已构建产物建议都带，省一次无意义构建。
3. 发布人须是**邮箱已验证**的账号，否则推送不触发构建——"推了没反应"先查这个。

**出口**：Settings 页出现站点 URL，浏览器打开可见内容；没出现时按第 5 步排障。

## 3 官方 Actions 部署工作流

官方 action 链固定四段，全部来自 GitHub 官方：

```yaml
name: deploy-pages
on:
  push:
    branches: [main]
  workflow_dispatch:
permissions:
  contents: read
  pages: write          # 部署 Pages 必需
  id-token: write       # deploy-pages 用 OIDC 验证部署身份，必需
concurrency:
  group: pages          # 部署排队不取消：与 CI 不同，Pages 部署不能 cancel-in-progress
  cancel-in-progress: false
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: <构建命令>                        # 纯静态站可省
      - uses: actions/configure-pages@v5       # 取 Pages 元信息（可选但官方模板含）
      - uses: actions/upload-pages-artifact@v3
        with:
          path: <构建产物目录>                  # 纯静态站常为 '.'
  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment:
      name: github-pages                       # 官方模板固定环境名，无则自动创建
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - id: deployment
        uses: actions/deploy-pages@v4
```

要点：**PR 触发的运行只构建不部署**（deploy 段只挂在推默认分支/手动触发上，防 fork PR 部署）；`environment: github-pages` 上加部署保护规则、只允许默认分支部署；产物目录必须含站点根（index.html）或 `.nojekyll`。

**出口**：Actions 页该 workflow 最新运行绿色、deployment 步骤输出 page_url 可访问。

## 4 自定义域名

**选型**：子域名（www / blog.example.com）用 CNAME 记录，官方口径 www 是最稳的类型（不受 Pages IP 变动影响）；裸域名（apex，example.com）用 A 记录。官方建议 apex 与 www 都配——DNS 都配对时 Pages 自动在两者间重定向。

**顺序红线：先 GitHub 后 DNS**。先在 Pages 设置填域名保存，再配 DNS 记录——反着做在域名已被占用时等于把它让给别人。A 记录指向 GitHub Pages 的官方 IP（见 GitHub Docs 自定义域名页当前清单，以文档为准不凭记忆写死）；子域名 CNAME 指向 `<用户名>.github.io`。

**防接管（本线最重要的安全纪律）**：

- 仓库删除、计划降级、站点被禁用时，已绑但**未验证**的域名存在被其他用户接管绑定的风险；站点被禁用且域名未验证的，立即改 DNS 或移除记录。
- **验证域名**：个人/组织 Settings（不是仓库 Settings）→ Pages → Add a domain，在 DNS 加 TXT 记录（主机名形如 `_github-pages-challenge-<用户名>.<域名>`，值见页面），生效最长 24 小时，点 Verify。验证后只有本账号/组织的仓库能用该域名及其直接子域名发布，且需保留 TXT 记录维持验证状态。
- **禁用通配符 DNS**（`*.example.com`）：官方明确警告即使验证过域名，通配符记录仍有立即被接管的风险。
- 分支发布模式：GitHub 会在发布分支写 CNAME 文件；Actions 部署模式：把 CNAME 文件放进构建产物目录，否则每次发布覆盖丢失。Pages 设置页的域名配置仍是权威入口。

## 5 gh 侧核对与排障衔接

```bash
gh repo view <owner>/<repo> --json homepageUrl     # 绑了自定义域名则回显，未绑为空（2026-12-06 实测）
gh api repos/<owner>/<repo>/pages                  # Pages 站点信息；未开启 Pages 时回 404（2026-12-06 实测），不是网络故障
```

排障分界：**站点没更新/构建失败**，先看 Actions 页最近一次 pages 相关 workflow 运行（分支发布模式下也是一条 workflow，重新跑即可重试）；**DNS 检查不通过**回第 4 步核对记录与顺序；gh 命令本身报错走 github-failsafe。构建逻辑要改回 github-actions。

## 红线

- fork PR 的运行绝不接 deploy 步骤；deploy 只挂默认分支推送与手动触发。
- 域名先 GitHub 后 DNS；站点停用而域名未验证时，处置 DNS 是第一步，不是重新开关 Pages。
- 不用通配符 DNS 记录指向 Pages。
- 仓库公开性变更（降级、转移）会直接下线私有仓库的站点，变更前确认站点归属。
- 敏感数据不上 Pages：站点公开性与仓库可见性无关。
