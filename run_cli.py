#!/usr/bin/env python3
"""命令行入口：一次性完成 拉数 -> 算因子 -> 训练/加载模型 -> 输出 Top N。

用法:
    python run_cli.py                 # 全主板选前 30
    python run_cli.py --top 50        # 改数量
    python run_cli.py --backfill      # 只回补历史数据（首次建议先跑）
    python run_cli.py --limit 200     # 只扫前 200 只，用于自测
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import pandas as pd

from screener import data as D
from screener.config import CACHE_DIR, SETTINGS
from screener.engine import run_screen


def backfill(limit: int | None = None) -> None:
    log = print
    spot = D.fetch_spot()
    uni = D.apply_filters(spot)
    if limit:
        uni = uni.head(limit)
    log(f"主板可交易标的 {len(uni)} 只，开始回补 {SETTINGS.history_days} 个交易日")
    t = time.time()
    D.load_panel(uni["symbol"].tolist(), log=log)
    log(f"回补完成，耗时 {time.time()-t:.0f}s")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=SETTINGS.top_n)
    ap.add_argument("--limit", type=int, default=None, help="只扫前 N 只（自测）")
    ap.add_argument("--backfill", action="store_true")
    ap.add_argument("--rebuild", action="store_true", help="清空日线缓存后全量重拉（处理除权导致的前复权漂移）")
    ap.add_argument("--json", action="store_true", help="同时输出 JSON")
    args = ap.parse_args()

    SETTINGS.top_n = args.top
    if args.rebuild:
        for f in CACHE_DIR.glob("panel*.parquet"):
            f.unlink()
        print("已清空日线缓存")
    if args.backfill or args.rebuild:
        backfill(args.limit)
        return

    res = run_screen(limit=args.limit)
    df = pd.DataFrame(res["rows"])
    pd.set_option("display.unicode.east_asian_width", True)
    print()
    print(f"数据日期 {res['data_date']}  快照时间 {res['as_of']}  池子 {res['universe']} 只  "
          f"模型 {'LightGBM' if res['model']['valid_ic'] is not None else '规则'}")
    if res["model"].get("valid_ic"):
        print(f"验证集 IC {res['model']['valid_ic']} / ICIR {res['model']['valid_icir']}")
    print(df.to_string(index=False))

    out = CACHE_DIR / "top.csv"
    df.to_csv(out, index=False)
    if args.json:
        (CACHE_DIR / "top.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(f"\n已保存 {out}")


if __name__ == "__main__":
    main()
