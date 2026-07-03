# 部署文档站(Cloudflare,私有仓库,无需 secret)

文档用 MkDocs Material 构建,经你**已经连上的 Cloudflare 构建**部署。仓库里的 `wrangler.jsonc` 告诉 Cloudflare 把 `./site`(MkDocs 的产物)作为静态站部署。

## 你要做的(就一步:在 CF 后台设 Build command)

Cloudflare 仪表盘 → **Workers & Pages → `quant-stroller-2-the-moon` → Settings → Build**:

- **Build command** 设为:
  ```
  pip install mkdocs-material mkdocs-drawio && mkdocs build
  ```
  (如果 `pip` 不在 PATH,用 `python -m pip install mkdocs-material mkdocs-drawio && mkdocs build`;或用项目自带的、会自动装全部 docs 依赖的:`uv sync --extra docs && uv run mkdocs build`)

  > ⚠ **每给 `mkdocs.yml` 加一个 plugin,就要在这条 Build command 里同步加对应的 pip 包**(如 `mkdocs-drawio`),否则 CF 构建会因"未知插件"失败、**整站部署挂掉**。想一劳永逸就改用上面 `uv sync --extra docs` 那条 —— 依赖只维护在 `pyproject.toml` 的 `docs` extra,后台命令不用再动。
- **Deploy command** 保持:`npx wrangler deploy`(已是)
- 保存后 **Retry / Create deployment** 重跑一次。

构建会:① 装 mkdocs → ② `mkdocs build` 生成 `./site` → ③ `npx wrangler deploy` 读 `wrangler.jsonc`,把 `./site` 当静态资源发布。成功后给你一个 `*.workers.dev` 地址。

## 想要私有(只给指定人看)?
发布出来的 `*.workers.dev` 默认公网可达。要按身份放行,加 **Cloudflare Access**:
仪表盘 → **Zero Trust → Access → Applications → Add → Self-hosted**,domain 填那个 workers.dev 地址,Policy = Allow + 你的邮箱。这样打开要先邮箱登录。

## 本地预览(不部署也能看)
```bash
uv sync --extra docs
uv run mkdocs serve     # http://127.0.0.1:8000
```

## 备注
- 不再用 GitHub Pages(私有仓 + 免费 plan 不支持),也不用 GitHub Action 部署 —— CF 原生构建直接搞定,零 secret。
- `site/`(构建产物)已 gitignore,不进仓库。
