# Putting large data artifacts on Cloudflare R2

Why: each cloud routine run is an independent sandbox, so without this each one re-fetches and rebuilds the ~15MB PIT dataset. R2 (S3-compatible, **egress permanently free**) is the right home for data that every run must pull. Small things (constituent lists, the daily-bar baseline) go in git; large ones (PIT panel / intraday) go in R2.

The code is ready (`push_artifact` / `pull_artifact` in `quant.data.storage.r2_artifacts`). Below is the **CF-side setup only you can do**.

## 1. Create an R2 bucket
Cloudflare dashboard → **R2 → Create bucket**, with a name such as `quant-artifacts`. (The R2 free tier is 10GB, which is enough.)

## 2. Get S3-compatible credentials
R2 → **Manage R2 API Tokens → Create API Token**, with **Object Read & Write** permission. After creation you get:
- **Access Key ID**
- **Secret Access Key**(shown only once)
- **Endpoint**: of the form `https://<account_id>.r2.cloudflarestorage.com`

## 3. Set environment variables
In the local `.env` or in cloud secrets, set:
```bash
R2_ENDPOINT_URL=https://<account_id>.r2.cloudflarestorage.com
R2_BUCKET=quant-artifacts
R2_ACCESS_KEY_ID=<access key id>
R2_SECRET_ACCESS_KEY=<secret>
```

## 4. Install dependencies + upload the current canonical dataset
```bash
uv sync --extra cloud
uv run python -c "
from quant.data.storage.r2_artifacts import push_artifact
print(push_artifact('sp500_pit_adjusted', '9bea68f524e0ce91', local_root='data/artifacts'))
"
```

## 5. Cloud sandboxes pull on demand
```python
from quant.data.storage.r2_artifacts import pull_artifact
from quant.data.artifacts import load_artifact
pull_artifact('sp500_pit_adjusted', '9bea68f524e0ce91', local_root='data/artifacts')  # returns instantly if present locally
close = load_artifact('sp500_pit_adjusted', '9bea68f524e0ce91', root='data/artifacts')
```

## Notes
- It runs without R2: just rebuild locally with `build_pit_artifact.py`; R2 only saves the repeated fetching across sandboxes.
- Credentials are read from env only, never in code; `data/` stays gitignored.
