"""おすすめ銘柄の結果を確定させるスクリプト。

大引け直後(JST 15:35頃)にYahoo Financeへ問い合わせると、取引所の最終確定値が
まだ反映されておらず、実際の終値と数円〜数十円ずれることを確認した(特別気配等で
引け値の確定に時間がかかる銘柄があり、Yahoo側のデータ反映にはさらにタイムラグが出るため)。

そのため、このスクリプトは**翌営業日の朝**(次の`fetch_and_recommend.py`実行より前、
目安JST 6:50頃)に実行し、「まだ結果が確定していない最新のおすすめ日」を確定させる
方式にしている。土日を挟んでも `recommendations` テーブルの最新日付を見るだけなので、
曜日計算は不要。
"""
from __future__ import annotations

import sys
from pathlib import Path

import yfinance as yf
from dotenv import load_dotenv

sys.path.append(str(Path(__file__).resolve().parent.parent))

from common import db  # noqa: E402

load_dotenv()


def main():
    target_date = db.get_latest_recommendation_date()
    if not target_date:
        print("おすすめの履歴がありません。結果確定処理はスキップします。")
        return

    if db.has_results(target_date):
        print(f"{target_date} の結果は確定済みです。処理をスキップします。")
        return

    recommendations = db.get_recommendations(target_date)
    if not recommendations:
        print(f"{target_date} のおすすめはありませんでした。結果確定処理はスキップします。")
        return

    rows = []
    for rec in recommendations:
        ticker = rec["ticker"]
        hist = yf.Ticker(f"{ticker}.T").history(period="1d")
        if hist.empty:
            continue

        actual_close = float(hist["Close"].iloc[-1])
        prev_close = float(rec["prev_close"])
        result_pct = (actual_close / prev_close - 1) * 100
        if result_pct > 0:
            is_win = True
        elif result_pct < 0:
            is_win = False
        else:
            is_win = None  # 変化なし(引き分け)。勝敗にはカウントしない
        rows.append({
            "rec_date": target_date,
            "ticker": ticker,
            "actual_close": actual_close,
            "result_pct": result_pct,
            "is_win": is_win,
        })

    db.upsert_results(rows)
    print(f"{target_date} の結果を{len(rows)}件確定しました。")


if __name__ == "__main__":
    main()
