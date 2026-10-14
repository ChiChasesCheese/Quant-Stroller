# fornax 上的两套 Python 环境 —— 用错那套,IB 全线 ModuleNotFoundError

fornax 上有**两套互不相干**的 Python 环境。它们服务不同的线,选错会得到一个看起来像
「代码坏了」的错误,实际上是「环境不对」。这一页把两者的边界写死,免得下一个人重走一遍。

实测日期 2026-08-13。

## 两套环境

| | `zc` conda 环境 | 仓库自带 `.venv` |
| --- | --- | --- |
| 位置 | `~/miniconda3/envs/zc` | `~/workspace/zc/quant/.venv` |
| Python | **3.12.13** | **3.11.15** |
| 怎么来的 | 手工搭的,**与本仓 `uv.lock` 无关** | `uv sync`,**逐包匹配 `uv.lock`** |
| `nautilus_trader` | 1.230.0(不在本仓锁的两个版本里) | 1.221.0(= 锁里的版本) |
| `ibapi` | **没有,而且装不上**(见下) | **有**(`nautilus-ibapi 10.30.1`) |
| torch / GPU | 有 | 没有 |
| 该用它跑什么 | A 股 / jqdata / GPU 训练 | **IB、Nautilus、以及任何要跟仓库锁一致的东西** |

### 为什么 `zc` 装不上 `ibapi`

`pyproject.toml` 的**基础**依赖里有 `nautilus_trader[ib,docker]>=1.220`,`ibapi` 由
`nautilus-ibapi` 提供。`uv.lock` 里 `nautilus-trader` 有**两条**记录:1.221.0(py<3.12)与
1.224.0(py>=3.12),两条的 `ib` extra 都会拉 `nautilus-ibapi`。

但 `zc` 里装的是 **1.230.0** —— 两条都不是。也就是说 `zc` 从来不是按本仓依赖装的,
它是独立搭的环境,所以 `ib` extra 那条链根本没走过。在 `zc` 里 `pip install ibapi` 能不能成
是另一回事,**但那样装出来的环境与 `uv.lock` 不一致,判决数字就失去可比性**——不要那么做。

## 怎么用(照抄)

```bash
# —— IB / Nautilus / 要与锁一致的任何东西 ——
cd ~/workspace/zc/quant
set -a; . ./.env; set +a          # TWS_USERNAME/TWS_PASSWORD/IB_ACCOUNT_ID 从这里来
./.venv/bin/python research/ib_smoke.py

# —— A 股 / GPU ——
cd ~/workspace/zc/quant
CN_DATASET=~/dataset/cn_stock PYTHONPATH=src \
  ~/miniconda3/envs/zc/bin/python research/<script>.py
```

首次或依赖变更后重建 `.venv`:

```bash
cd ~/workspace/zc/quant
export PATH="$HOME/.local/bin:$PATH"          # uv 装在这里,不在默认 PATH
uv sync --python 3.11 --extra dev --extra backtest --extra scheduler --extra nautilus --extra web
```

`--extra` 要给全:只给一部分(例如只给 `--extra web`)会把 dev 依赖剪掉,
`uv run pytest` 会静默退回系统 pytest 并报 "no tests collected"。
(`--extra nautilus` 自 qs-jao4 起是空壳:`nautilus_trader[ib,docker]` 已在基础依赖里,保留只为旧命令不报错。)

## 其它「装了但不在 PATH」的东西

非交互 SSH(`ssh host '<cmd>'`)不读 `.bashrc`,所以下面这些要显式加 PATH:

| 工具 | 实际位置 |
| --- | --- |
| `uv` | `~/.local/bin/uv` **和** `~/workspace/zc/bin/uv`(两份都在) |
| `bd` | `~/workspace/zc/bin/bd` |

> 2026-10-13 复核(`ssh chi-chenheng ls` 实测):两份 `uv` 都存在 —— `scripts/fornax-qlab` 用
> `~/.local/bin`(由 `scripts/fornax_qlib_setup` 装),`scripts/fornax_web` 用 `~/workspace/zc/bin/uv`。
> `scripts/pod_fleet.sh` 注释里的「fornax has NO uv」不对,但不影响它:pod 直接调
> `~/miniconda3/envs/zc/bin/python`,在 `~/workspace/zc/pods-run`(deploy 时才建)里跑。

`command -v bd` 在非交互 shell 里返回空**不代表没装**——本页作者就因此误判过一次,
以为 `qs-g2y` 记的「fornax AC PASS」失效了,实际它一直在 `~/workspace/zc/bin`。

## bd 的配置分两处,只看仓里那份会看漏

- 仓目录下的 `.beads/config.yaml`(`.beads/` 整个 gitignore,不入库)—— export/import 路径、sync.remote 之类。
- **用户级 `~/.config/bd/config.yaml`** —— `bd config set` 写的是**这里**,且**不随仓库走、
  也不随 dolt 数据库重建而重置**。

查生效值要用 `bd config list`,**不要 grep 仓内的 yaml**——那份文件里根本没有这些键。
2026-08-13 就因此发现一处两机分歧:遥测在 Mac 上是关的(`metrics.disabled = true`)、
在 fornax 上是**开的**(`false`,端点 `https://gastownhall-eventsapi.com/mp/collect`)。
私有仓的票据元数据外发,已按 Mac 的既有选择把 fornax 也设成 `true`。
**新机器接手时记得查这一项**,它不会跟着仓库同步过来。

## IB Gateway 现状:fornax 网络不通,IBKR 迁往 chi-mini(2026-08-17 重测)

`scripts/ib_gateway.sh up paper` 能起容器、宿主 4002 端口能 LISTEN,但**网关登录不了**:

```
GATEWAY
(!) Connection to server failed: Failed send NSMsg -
    javax.net.ssl.SSLHandshakeException: Remote host terminated the handshake
```

**这不是** `scripts/ib_gateway.sh` 头部记的 10141 免责声明,也不是单会话冲突
(脚本已设 `EXISTING_SESSION_DETECTED_ACTION=primary`),也**不是 IBKR 被针对**。
2026-08-17 用一个**有效探针**重测,根因比 8-13 那版更精确:

| 探针(`openssl s_client`,同一脚本) | Mac(可用的对照) | fornax |
| --- | --- | --- |
| `cdc1.ibllc.com:4001`(网关真实用的端口,TLS-on-connect,给 `*.ibllc.com` DigiCert 证书) | ✅ 证书 | ❌ 握手中被断 |
| `smtp.gmail.com:465` / `imap.gmail.com:993` / `github.com:22` | ✅ | ❌ |
| `www.interactivebrokers.com:443` / 任意境外 `:443` | ✅ | ✅ |
| `smtp.qq.com:465`(境内非 443) | — | ✅ |

⇒ fornax 的 LAN 出口(`192.168.202.1`,一台 Clash:7890/7891/7892 开着但**要鉴权**)
只放行**境外 443**;境外任何非 443 端口的连接都死在握手里,而 IB 网关必需
`cdc1/ndc1.ibllc.com:4000/4001`(从工作中的 Mac 网关 `/proc/net/tcp` 读出的真实连接)。
IB 香港机房 `hdc1.ibllc.com:4001` 同样死。fake-ip 劫持(8-13 记的)是真的,但不是致命项。

**8-13 那条「直连真实 IP 的 TLS 返回 no peer certificate」证据作废**:4000 端口不是
TLS-on-connect,能用的 Mac 上跑同一探针也是 `no peer certificate`。有效探针是 **4001**。

### 结论:IBKR 不在 fornax 上解决,执行迁到 chi-mini

不再给 fornax 搭出口(不加容器级出口挂钩、不买 VPS、不求 tailnet exit node)。
**IBKR 实盘/纸面执行迁到美国的 Mac mini(`chi-mini`)**——那里 `ndc1.ibllc.com:4001`
与 `api.ibkr.com:443` 直通。**fornax 只做研究/回测**:读已归档的 `raw/ib` 数据(见下),
不连 IB 网关;`scripts/ib_gateway.sh` 保持主线版本。

不受影响的:CN/A 股线(读本地 jqdata 归档,不出网);以及已落在 fornax 的 IB 归档
(约 1.1G `raw/ib`,经 `quant.data.raw_ib` 读取)。

## IB 外汇归档在 fornax 上的位置

Mac 侧 `uv run python research/ib_archive.py --tier fx` 产出
`.baseline_cache/ib/forex/<PAIR>/<1d|1h>/<MIDPOINT|BID|ASK>.parquet`(14 对 × 3 字段 × 日线+小时线,
2005-03 起),rsync 到 fornax raw 区 `~/workspace/zc/data_lake/raw/ib/forex/`,读法:

```python
from quant.data.raw_ib import ib_forex_bars, ib_forex_spread
ib_forex_bars("EURUSD", timeframe="1h")            # [ts, open, high, low, close, volume]
ib_forex_spread("EURUSD", timeframe="1d")          # [ts, bid, ask, spread_bps]
```

同名 14 对在 `raw/histdata/<PAIR>/tick`(tick)与 `raw/eodhd/eod/FOREX`(日线)也有,三源可对账。
