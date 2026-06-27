# 把大数据 artifact 放上 Cloudflare R2

为什么:云端每轮 routine 是独立沙箱,不管的话每个都要重抓重建 ~15MB 的 PIT 数据集。R2(S3 兼容、**出站永久免费**)是这种"每轮都要 pull"的数据的正确归处。小的(成分股名单、日线基线)进 git;大的(PIT panel / intraday)进 R2。

代码已就绪(`quant.data.storage.r2_artifacts` 的 `push_artifact` / `pull_artifact`)。下面是**只有你能做的 CF 侧设置**。

## 1. 建 R2 bucket
Cloudflare 仪表盘 → **R2 → Create bucket**,名字如 `quant-artifacts`。(R2 免费档 10GB,够用。)

## 2. 拿 S3 兼容凭证
R2 → **Manage R2 API Tokens → Create API Token**,权限 **Object Read & Write**。创建后给你:
- **Access Key ID**
- **Secret Access Key**(只显示一次)
- **Endpoint**:形如 `https://<account_id>.r2.cloudflarestorage.com`

## 3. 设环境变量
本地 `.env` 或云端 secret 里设:
```bash
R2_ENDPOINT_URL=https://<account_id>.r2.cloudflarestorage.com
R2_BUCKET=quant-artifacts
R2_ACCESS_KEY_ID=<access key id>
R2_SECRET_ACCESS_KEY=<secret>
```

## 4. 装依赖 + 上传当前 canonical 数据集
```bash
uv sync --extra cloud
uv run python -c "
from quant.data.storage.r2_artifacts import push_artifact
print(push_artifact('sp500_pit_adjusted', '9bea68f524e0ce91', local_root='data/artifacts'))
"
```

## 5. 云端沙箱按需 pull
```python
from quant.data.storage.r2_artifacts import pull_artifact
from quant.data.artifacts import load_artifact
pull_artifact('sp500_pit_adjusted', '9bea68f524e0ce91', local_root='data/artifacts')  # 本地有则秒返回
close = load_artifact('sp500_pit_adjusted', '9bea68f524e0ce91', root='data/artifacts')
```

## 备注
- 不配 R2 也能跑:`build_pit_artifact.py` 本地重建即可,R2 只是省掉跨沙箱重复抓取。
- 凭证只读 env,不进代码;`data/` 仍 gitignored。
