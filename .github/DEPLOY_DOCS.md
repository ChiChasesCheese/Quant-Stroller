# Deploying the docs site (Cloudflare, private repo, no secrets needed)

The docs are built with MkDocs Material and deployed through the **Cloudflare build you have already connected**. `wrangler.jsonc` in the repo tells Cloudflare to deploy `./site` (the MkDocs output) as a static site.

## What you need to do (one step: set the Build command in the CF dashboard)

Cloudflare dashboard → **Workers & Pages → `quant-stroller-2-the-moon` → Settings → Build**:

- Set the **Build command** to (**set-and-forget version**; the CF build environment already ships `uv`):
  ```
  uv run --extra docs mkdocs build
  ```
  This installs `mkdocs-material` + `mkdocs-drawio` + any future plugin from the `[docs]` extra in `pyproject.toml` -- **adding a plugin only changes `pyproject.toml`; the CF dashboard command never needs touching again**. It is the same command as the CI docs job, so a green CI means this builds.
  (Fallback: if CF's environment ever lacks uv, use `pip install mkdocs-material mkdocs-drawio && mkdocs build`. But then every added plugin must also be added to this command as a pip package, or mkdocs reports an "unknown plugin" and the **whole site deploy fails**.)
- Keep the **Deploy command** as `npx wrangler deploy` (it already is)
- After saving, **Retry / Create deployment** to run it once.

The build will: (1) install mkdocs, (2) run `mkdocs build` to generate `./site`, (3) run `npx wrangler deploy`, which reads `wrangler.jsonc` and publishes `./site` as static assets. On success you get a `*.workers.dev` address.

## Want it private (visible only to specific people)?
The published `*.workers.dev` site is publicly reachable by default. To admit people by identity, add **Cloudflare Access**:
dashboard → **Zero Trust → Access → Applications → Add → Self-hosted**, set the domain to that workers.dev address, Policy = Allow + your email. Opening the site then requires an email login first.

## Local preview (view without deploying)
```bash
uv run --extra docs mkdocs serve     # http://127.0.0.1:8000
```
> ⚠ `--extra docs` syncs the local `.venv` to "base + docs" and **uninstalls the dev/backtest/scheduler extras**. To run tests after previewing, restore them: `uv sync --extra dev --extra backtest --extra scheduler`.

## Notes
- GitHub Pages is no longer used (a private repo on the free plan does not support it), and no GitHub Action deploys either; CF's native build handles it directly, with zero secrets.
- `site/` (the build output) is gitignored and not in the repo.
