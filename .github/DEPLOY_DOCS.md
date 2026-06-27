# 部署文档站(Cloudflare Pages + Access,私有)

文档用 MkDocs Material 构建,经 GitHub Actions(`.github/workflows/docs.yml`)部署到 **Cloudflare Pages**,前面挂 **Cloudflare Access** 做身份门 → 只有你放行的邮箱能打开。

仓库侧已就绪(workflow + mkdocs.yml)。下面是**只有你能在浏览器里做的一次性设置**。

## 1. Cloudflare 账号 + Pages 项目
1. 注册 Cloudflare(免费):<https://dash.cloudflare.com>
2. 左侧 **Workers & Pages → Create → Pages → Direct Upload**,项目名填 **`quant-docs`**(必须和 workflow 里 `--project-name=quant-docs` 一致)。创建后先空着即可,首次 GitHub Action 跑起来会推内容进去。

## 2. 拿两个密钥
- **Account ID**:Cloudflare 仪表盘右侧栏 "Account ID",复制。
- **API Token**:右上头像 → **My Profile → API Tokens → Create Token → Custom token**,权限选 **Account · Cloudflare Pages · Edit**,创建并复制(只显示一次)。

## 3. 把密钥加进 GitHub 仓库
GitHub repo → **Settings → Secrets and variables → Actions → New repository secret**,加两条:
- `CLOUDFLARE_API_TOKEN` = 上面的 API Token
- `CLOUDFLARE_ACCOUNT_ID` = 上面的 Account ID

## 4. 触发首次部署
推一次 `docs/` 或 `mkdocs.yml` 的改动到 main(或在 Actions 页手动 **Run workflow**)。成功后 Cloudflare 给你一个 `https://quant-docs.pages.dev` 的地址。

## 5. 上身份门(关键 —— 这步让它"私有")
Cloudflare 仪表盘 → **Zero Trust**(首次会让你建一个免费 team)→ **Access → Applications → Add an application → Self-hosted**:
- Application domain 填你的 Pages 域名(`quant-docs.pages.dev`,或绑定的自定义域名)。
- 加一条 **Policy**:Action = **Allow**,Include = **Emails**(列出你和协作者的邮箱)或 **Emails ending in**(你的域名)。

完成后,任何人打开文档站都会先被 Cloudflare 拦下来要求邮箱验证码登录,只有名单里的邮箱能进。**这就实现了"只给有权限的人看"。**

## 本地预览(不用部署也能看)
```bash
uv sync --extra docs
uv run mkdocs serve     # 打开 http://127.0.0.1:8000
```

## 备注
- 想换公开/换 GitHub Pages,把 workflow 最后一步换成 Pages 部署即可,其余不变。
- `pages.dev` 默认就是公网可达,**Access 策略是唯一的私有保障** —— 第 5 步别跳过。
