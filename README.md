# A股主板 · Alpha158 实时选股

把 Microsoft [qlib](https://github.com/microsoft/qlib) 的 **Alpha158** 因子搬到 A 股主板实盘场景：
启动即拉全市场实时快照 → 算 158 个因子 → LightGBM 打分 → 输出得分最高的 30 只。

> ⚠️ 仅供研究与学习，不构成投资建议。

---

## 1. 快速开始

**日常打开（推荐）**——只需一条命令：

```bash
cd ashare-alpha158
./start.sh
```

脚本会自动检查端口（已在跑就直接给地址）、检查依赖、缺缓存时提醒，然后启动服务。
浏览器打开即可。页面先显示上一轮名单和开盘标记；
**距上次筛选不超过 15 分钟就直接复用**，超过才自动重跑（避免每次打开都等 20 多秒）。

**首次部署**（换机器或删过缓存时）：

```bash
cd ashare-alpha158
pip install -r requirements.txt
python run_cli.py --backfill   # 回补约 500 个交易日全主板日线（约 2.5 分钟）
./start.sh                     # 启动看板 -> http://127.0.0.1:8000
```

**停止服务**：终端里 `Ctrl+C`；若在后台启动，用 `pkill -f "python3 app.py"`。

打开页面即显示上一轮名单与开盘标记；右上角「立即筛选」重新取实时行情，勾选「每 60s 自动刷新」可盯盘。
服务重启后不会空白——上一轮结果存在 `data_cache/last_result.json`，打开即先显示旧榜再刷新。

### 开盘检查（自动完成）

名单是收盘后算的，次日开盘价当时还不知道，所以「高开过滤」放在执行环节。
现在这一步**不用手动点**：每轮筛选末尾会直接用同一份快照算好开盘涨幅，
结果随接口一起返回并缓存在服务端，页面打开、刷新、换设备都能看到标记。

1. 收盘后跑出名单（或次日 9:25 后再跑一次）；
2. 工具用 `今开 / 昨收` 算每只的开盘涨幅：
   - ≤ +3% → 标「可买」（名称下方青绿小字）
   - > +3% → 标「跳过」（橙色小字 + 行首橙色竖条）
   - 停牌/无行情 → 「无行情」
3. 顶部横条显示「可买 X / 跳过 Y / 无行情 Z」，按可买的那些等权分配资金即可。

9:25 之前不会算（那时快照还是上一交易日的，开盘价未定），顶栏会提示「尚未开盘」。
想强制重取一次最新开盘价，点顶部「开盘检查」即可；名单重算时旧标记自动作废。

阈值在 `screener/config.py` 的 `max_open_gap`（默认 3.0，单位 %）。
9:25 之前点会提示「尚未开盘」——那时快照还是上一交易日的，算出来的涨幅没有意义。
每次重新筛选会清空旧的检查标记，避免名单和标记错配。

命令行用法：

```bash
python run_cli.py                 # 全主板，输出 Top 30 到终端并保存 data_cache/top.csv
python run_cli.py --top 50        # 改数量
python run_cli.py --json          # 额外输出完整 JSON
python run_cli.py --limit 200     # 只扫前 200 只，用于调试
python run_cli.py --rebuild       # 清空日线缓存后全量重拉（每周跑一次，见 §6）
```

---

## 2. 它到底做了什么

| 环节 | 实现 |
|---|---|
| 股票池 | 沪 600/601/603/605 + 深 000/001/002/003，剔除 ST/退市、停牌、现价 < 2、成交额 < 3000 万、已涨停 |
| 行情 | 新浪财经公开接口：`stock_zh_a_spot`（全市场快照 ~9s）+ `stock_zh_a_daily`（前复权日线，本地 parquet 增量缓存） |
| 因子 | qlib 官方 Alpha158：9 个 K 线形态 + 4 个价格位置 + 29 类 × 5 窗口（5/10/20/30/60）滚动统计 = 158 个 |
| 标准化 | 逐日横截面百分位排名，映射到 [-0.5, 0.5]，缺失填 0 |
| 标签 | 未来 5 个交易日收益，同样做横截面排名后再训练（抗极值） |
| 模型 | LightGBM 回归，时间序列切分：最近 40 个交易日做验证、不参与训练 |
| 打分 | 用当日（盘中快照拼出的）因子向量预测，全池降序取前 30 |
| 兜底 | 验证 IC < 0.005 或训练失败时，改用 7 个规则因子的等权合成分 |

### 因子定义的来源

`build_factors.py` 从 **pyqlib 0.9.7 官方 wheel** 中解出 `qlib/contrib/data/loader.py`，
用 `ast` 取出 `Alpha158DL.get_feature_config()` 的返回值，落成 `screener/alpha_factors.json`（158 条，逐字对齐上游）。

qlib 自带的 `cn_data` 只更新到 2020 年，无法用于实盘，所以这里只复用它的**因子定义**，
求值器 `screener/expr.py` 是自实现的向量化版本（支持 Ref/Mean/Std/Max/Min/Sum/Quantile/Rank/
IdxMax/IdxMin/Corr/Slope/Rsquare/Resi/Greater/Less/Abs/Log/Sign/Power），
数值已与 `np.polyfit` 暴力实现逐点对拍（误差 ~1e-11）。

---

## 3. 目录结构

```
ashare-alpha158/
├── app.py                    # FastAPI 看板入口
├── run_cli.py                # 命令行入口
├── start.sh                  # 一键启动（自检依赖 + 端口）
├── build_factors.py          # 从 qlib 源码抽取因子定义
├── screener/                 # 引擎
│   ├── config.py             # 参数（TopN、过滤阈值、训练窗口…）
│   ├── data.py               # 快照 + 日线增量缓存
│   ├── expr.py               # qlib 表达式求值器
│   ├── factors.py            # 158 因子 -> 截面张量
│   ├── model.py              # LightGBM 训练 / 缓存 / IC 评估
│   └── engine.py             # 选股主流程
├── static/index.html         # 前端看板
├── vendor/                   # pyqlib wheel（仅 build_factors.py 用）
├── docs/                     # 实验归档（T+1 对照图、复现脚本）与界面截图
└── data_cache/               # 运行缓存与上一轮结果（可整目录删，会自动重建）
```

### data_cache 里都有什么

| 文件 | 大小 | 作用 | 删了会怎样 |
|---|---|---|---|
| `panel.parquet` | 32 MB | 全主板 520 个交易日的前复权日线 | 下次全量回补，约 2.5 分钟 |
| `trade_dates.parquet` | 23 KB | 交易日历 | 自动重建 |
| `model.txt` + `model_meta.json` | 258 KB | 训练好的 LightGBM 与 IC 指标 | 自动重训，约 1 分钟 |
| `last_result.json` | 7 KB | 上一轮的 30 只名单 | 首屏空白，点「立即筛选」即可 |
| `top.csv` | 2 KB | 命令行导出的名单 | 无关，重新跑 CLI 生成 |

其余都是一次性产物，2026-12-01 已清掉 1.0 GB 的 `F_full.npy`（T+1 实验的因子中间缓存），
项目体积从 994 MB 降回 33 MB。

---

## 4. 参数

改 `screener/config.py` 里的 `Settings`：

| 参数 | 默认 | 说明 |
|---|---|---|
| `top_n` | 30 | 输出数量 |
| `min_amount` | 3e7 | 当日成交额下限（元） |
| `min_price` | 2.0 | 低价股剔除 |
| `exclude_limit_up` | True | 剔除已涨停（买不进） |
| `history_days` | 520 | 缓存交易日数 |
| `label_horizon` | 5 | 预测未来几日收益 |
| `train_days` / `valid_days` | 300 / 40 | 训练与验证窗口 |
| `retrain_hours` | 72 | 模型缓存有效期，超时自动重训 |
| `max_open_gap` | 3.0 | 开盘检查的跳过阈值（%），高开超过则不建议追 |

模型缓存文件是 `data_cache/model.txt`。想强制重训：删掉它和 `model_meta.json` 再跑。

---

## 5. 已知局限（务必看）

1. **不是 tick 级实时**。所谓"实时"= 每次筛选取一次全市场快照（约 10 秒延迟），把盘中价拼成当日 K 线。
   因子仍是日频口径，做不到 3 秒级全市场重算。
2. **VWAP 是近似值**。免费源只有不复权的成交额/成交量，与复权价口径不一致，因此 `vwap ≈ (H+L+C)/3`，
   影响 158 个因子里的 4 个（VWAP0 及其相关）。
3. **IC 不高是正常的**。Alpha158 + GBDT 在 A 股的日频 IC 通常 0.03~0.06，
   而且本工具训练样本只有约 1 年多，远少于研报的 10 年。看 IC 的符号与稳定性，别指望高收益。
4. **没有行业/市值中性**。全市场直接截面排序，结果容易偏向小市值、高波动风格。
   要做行业中性，需自行在 `factors.py` 的 `cs_rank` 前后加分组。
5. **T+1 与交易成本未建模**。排序不等于可成交收益，实盘还要考虑冲击成本、涨跌停、停牌。
   「开盘检查」只做了高开过滤，没有建模滑点；名单本身偏低换手（换手率中位数约 0.7%，
   处于全市场第 8 百分位），这类股票买卖价差更大，短线频繁交易的成本会显著高于 0.3%/次。
6. **前复权会漂移**。日线用前复权（qfq），个股除权后历史价格口径会整体变化，
   而增量缓存不会自动回溯。建议每周跑一次 `python run_cli.py --rebuild` 全量重拉。
7. **数据源稳定性**。新浪接口无 SLA，偶尔限流；失败会自动重试 3 次并跳过该股，
   所以极端情况下当日池子可能少几十只。

---

## 6. 数据回补与稳定性

**日线缓存只存到「最近已收盘交易日」**，当天的 K 线由实时快照临时拼接，不写缓存。
因此正常情况下，每个交易日开盘时缓存已经是最新，打开页面 0.1 秒出名单。

| 机制 | 做法 |
|---|---|
| 收盘后自动落盘 | 工作日 15:35 后跑一次，把当日收盘数据写进 `panel.parquet` |
| 判断是否已完成 | 读 parquet 里真正的最后日期，**不用**上一轮结果的 `data_date`（盘中拼出来的 K 线也会让 `data_date` 显示今天，会误判成已完成） |
| 启动预热 | 服务起来 6 秒后检查缓存是否落后，落后就在后台补，不阻塞页面 |
| 请求超时 | 所有 HTTP 请求默认 12 秒，单轮回补 10 分钟总时限，个别卡死的连接直接丢弃 |
| 并发 | 16 线程，全量回补约 5~6 分钟 |

只有**隔了多日没开**（或机器重启后缓存丢失）才会触发一次全量回补。多日缺口的成本
与缺几天无关——新浪接口一次就返回整段区间，2900 只仍是 5~6 分钟。

---

## 7. 下一步可以怎么改

- 换数据源：把 `data.py` 的 `_fetch_daily` 换成 Tushare / RiceQuant / 迅投，接口签名不变即可
- 加因子：在 `alpha_factors.json` 里加 `{"name": "...", "expr": "..."}`，求值器支持就能直接生效
- 加中性化：在 `cs_rank` 前按行业分组去均值
- 换成 qlib 的模型：把 `model.py` 的 LightGBM 换成 `qlib.contrib.model.gbdt`，标签/切分逻辑可直接复用

–––

## 🔮 Future Plan with Grok (Grok Builders Application)
I am applying for early access to the Grok API to upgrade this quantitative project:
- **Explainable AI**: Integrate Grok to analyze the LightGBM feature importances and explain *why* a specific stock is ranked in the top 30.
- **Natural Language Factor Generation**: Use Grok to translate plain trading ideas into executable Alpha158 Python code.
- **Smart Screener**: Allow users to ask Grok for custom stock filters (e.g., "Find tech stocks with low volatility") and automatically apply them.
