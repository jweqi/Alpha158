"""启动入口：python app.py  ->  http://127.0.0.1:8000"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import threading
import time

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import pandas as pd

from screener.config import CACHE_DIR, SETTINGS
from screener.engine import STATE, log, precheck_open, restore_last, run_screen

BASE = pathlib.Path(__file__).resolve().parent

restore_last()                                   # 重启后先展示上一轮结果


def _panel_last_date():
    """日线缓存里真正落盘的最后交易日。

    不能拿 result 的 data_date 判断「今天已更新」—— 盘中用快照拼出来的那根 K 线
    也会让 data_date 显示今天，收盘后就会误判成已完成，导致次日开盘要全量回补。
    """
    try:
        return pd.read_parquet(CACHE_DIR / "panel.parquet", columns=["date"])["date"].max()
    except Exception:
        return None


def _close_loop() -> None:
    """工作日 15:35 后自动跑一次，把当日收盘数据写进缓存，次日启动就不用全量回补。"""
    while True:
        try:
            now = dt.datetime.now()
            after_close = now.hour * 60 + now.minute >= 15 * 60 + 35
            last = _panel_last_date()
            done_today = last is not None and pd.Timestamp(last) >= pd.Timestamp(now).normalize()
            if now.weekday() < 5 and after_close and not done_today and not STATE["running"]:
                log("[auto] 收盘后自动更新当日数据")
                run_screen()
        except Exception as e:
            log(f"[auto] 自动更新失败：{e}")
        time.sleep(300)


threading.Thread(target=_close_loop, daemon=True).start()


def _warmup() -> None:
    """启动后先补数据：别让用户打开页面时干等几分钟全量回补。"""
    time.sleep(6)
    try:
        from screener.data import target_trade_date
        last = _panel_last_date()
        tgt = target_trade_date()
        if last is None or pd.Timestamp(last) < tgt:
            if STATE["running"]:
                return
            log(f"[warm] 日线缓存停在 {last if last is not None else '空'}，后台补到 {tgt:%Y-%m-%d}")
            threading.Thread(target=_job, daemon=True).start()
        elif not STATE["running"]:
            # 数据已就绪：顺手把开盘标记算好，用户打开页面不用再等一次快照
            try:
                precheck_open()
            except Exception:
                pass
    except Exception as e:
        log(f"[warm] 预热失败：{e}")


threading.Thread(target=_warmup, daemon=True).start()

app = FastAPI(title="A股主板 Alpha158 选股")
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")


@app.get("/")
def index():
    # 手机上很容易拿到缓存旧页（没有「开盘检查」按钮），强制每次校验
    return FileResponse(BASE / "static/index.html",
                        headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@app.post("/api/screen")
def start():
    if STATE["running"]:
        return {"started": False, "message": "正在筛选中"}
    threading.Thread(target=_job, daemon=True).start()
    return {"started": True}


def _job():
    try:
        run_screen()
    except Exception as e:                       # 错误在 status 接口里回传
        log(f"[fatal] {e}")


@app.post("/api/precheck")
def precheck():
    """用实时快照核对名单的开盘涨幅，标记高开超过阈值的标的。"""
    if STATE["running"]:
        return {"ok": False, "message": "正在重新筛选，等这轮跑完再检查——否则核对的是上一份名单。"}
    try:
        return precheck_open()
    except Exception as e:
        log(f"[check] 失败：{e}")
        return {"ok": False, "message": f"检查失败：{e}"}


@app.get("/api/status")
def status():
    return {
        "running": STATE["running"],
        "log": STATE["log"][-12:],
        "result": STATE["last"],
        "check": STATE["check"],
        "error": STATE["last_error"],
        "config": {
            "top_n": SETTINGS.top_n,
            "min_amount_yi": round(SETTINGS.min_amount / 1e8, 2),
            "min_price": SETTINGS.min_price,
            "horizon": SETTINGS.label_horizon,
            "max_open_gap": SETTINGS.max_open_gap,
        },
    }


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))     # 本地默认 8000，托管平台注入 PORT
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info", access_log=False)
