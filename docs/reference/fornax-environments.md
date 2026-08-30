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

## 其它「装了但不在 PATH」的东西

非交互 SSH(`ssh host '<cmd>'`)不读 `.bashrc`,所以下面这些要显式加 PATH:

| 工具 | 实际位置 |
| --- | --- |
| `uv` | `~/.local/bin/uv` |
| `bd` | `~/workspace/zc/bin/bd` |

`command -v bd` 在非交互 shell 里返回空**不代表没装**——本页作者就因此误判过一次,
以为 `qs-g2y` 记的「fornax AC PASS」失效了,实际它一直在 `~/workspace/zc/bin`。

## bd 的配置分两处,只看仓里那份会看漏

- 仓内 `.beads/config.yaml` —— export/import 路径、sync.remote 之类。
- **用户级 `~/.config/bd/config.yaml`** —— `bd config set` 写的是**这里**,且**不随仓库走、
  也不随 dolt 数据库重建而重置**。

查生效值要用 `bd config list`,**不要 grep 仓内的 yaml**——那份文件里根本没有这些键。
2026-08-13 就因此发现一处两机分歧:遥测在 Mac 上是关的(`metrics.disabled = true`)、
在 fornax 上是**开的**(`false`,端点 `https://gastownhall-eventsapi.com/mp/collect`)。
私有仓的票据元数据外发,已按 Mac 的既有选择把 fornax 也设成 `true`。
**新机器接手时记得查这一项**,它不会跟着仓库同步过来。

## IB Gateway 现状:环境已就绪,网络不通

`scripts/ib_gateway.sh up paper` 能起容器、宿主 4002 端口能 LISTEN,但**网关登录不了**:

```
GATEWAY
(!) Connection to server failed: Failed send NSMsg -
    javax.net.ssl.SSLHandshakeException: Remote host terminated the handshake
```

**这不是** `scripts/ib_gateway.sh` 头部记的 10141 免责声明,也不是单会话冲突
(脚本已设 `EXISTING_SESSION_DETECTED_ACTION=primary`)。是出口网络把 TLS 掐了:
fornax 所在内网的出口在做 **fake-ip 透明代理**,IBKR 域名全被解析到 `198.18.0.0/15`
(RFC 2544 保留测试网段),而**对不存在的域名也照发地址**——这是 catch-all fake-ip 的实锤。

诊断与修法候选见 `bd show qs-a1pi`。**在那条解决之前,fornax 上任何需要连 IBKR 的东西
都跑不了**(实盘、纸面、以及 `research/ib_archive.py` 的历史归档,全都要过网关)。

不受影响的:CN/A 股线(读本地 jqdata 归档,不出网)。
