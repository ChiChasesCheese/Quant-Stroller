# 部署文档站(GitHub Pages,公开)

文档用 MkDocs Material 构建,经 GitHub Actions(`.github/workflows/docs.yml`)自动部署到 **GitHub Pages**。

## 你要做的(只有一个开关)

GitHub repo → **Settings → Pages → Build and deployment → Source** 选 **GitHub Actions**。

就这样。下次推 `docs/` 或手动在 Actions 页 **Run workflow**,就会部署到:

```
https://chichasescheese.github.io/Quant-Stroller/
```

## 清理 Cloudflare(可选)
之前在 Cloudflare 连的那个 `quant-stroller-2-the-moon` 构建是误判成 Worker 的(没设 build command,跑不出文档站)。可以去 Cloudflare 仪表盘把那个项目删了,免得一直失败。

## 本地预览(不部署也能看)
```bash
uv sync --extra docs
uv run mkdocs serve     # http://127.0.0.1:8000
```

## 想要私有?
GitHub Pages 在普通仓库上是公开的。要"只给指定人看"得回到 Cloudflare Pages + Access(见 git 历史里的旧版本),或升级 GitHub Enterprise。当前选择:公开。
