"""毎朝実行するデータ取得・おすすめ銘柄選定スクリプト。

GitHub Actions から実行される想定(JST 7:00頃、8:30に余裕を持って反映)。

使い方:
    python scripts/fetch_and_recommend.py            # 実行してDBに保存
    python scripts/fetch_and_recommend.py --dry-run   # DBに書き込まず結果を表示するだけ
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from pathlib import Path

import pandas as pd
import yfinance as yf
from dotenv import load_dotenv

sys.path.append(str(Path(__file__).resolve().parent.parent))

from common import db  # noqa: E402
from common import recommend_logic  # noqa: E402
from common.ai_select import ai_select_recommendations  # noqa: E402
from common.jquants import get_listed_info  # noqa: E402
from common.recommend_logic import compute_target_prices, score_candidate  # noqa: E402

load_dotenv()

JST = dt.timezone(dt.timedelta(hours=9))

# Yahoo Financeのレート制限を避けるため、銘柄を小分けにしてバッチ間隔を空けて取得する。
# 対象市場を全て含める設定だと候補銘柄が4000件近くになるため、一括取得だと
# ほぼ確実にレート制限にかかる(実際に2477件失敗した実績あり)。
BATCH_SIZE = 50
BATCH_SLEEP_SECONDS = 2
RETRY_SLEEP_SECONDS = 15

# 前日・前々日と同じ銘柄が連続でおすすめされるのを防ぐため、直近何営業日分の
# おすすめ銘柄を除外対象にするか。
EXCLUDE_RECENT_DAYS = 2


def build_candidate_universe(settings: dict) -> pd.DataFrame:
    """J-Quantsの上場銘柄一覧を対象市場でフィルタしたDataFrameを返す。"""
    listed = get_listed_info()
    df = pd.DataFrame(listed)
    df = df.rename(columns={
        "Code": "ticker",
        "CoName": "name",
        "MktNm": "market",
    })
    # J-QuantsのCodeは5桁(例: "72030")だが、yfinanceの日本株ティッカーは
    # 従来の4桁コード(例: "7203")を使うため末尾1桁を落とす。
    df["ticker"] = df["ticker"].astype(str).str[:-1]
    target_markets = settings["markets"]
    return df[df["market"].isin(target_markets)][["ticker", "name", "market"]]


def fetch_price_data(tickers: list[str]) -> dict[str, pd.DataFrame]:
    """yfinanceで各銘柄の直近の価格・出来高履歴を取得する。

    レート制限を避けるため、BATCH_SIZE件ずつ・スレッド無効・バッチ間にスリープを
    挟んで取得する(全銘柄を一括かつ並列で取得するとYahoo Finance側にレート制限され、
    候補の大半が欠落してしまうため)。
    """
    if not tickers:
        return {}

    result: dict[str, pd.DataFrame] = {}

    for i in range(0, len(tickers), BATCH_SIZE):
        batch = tickers[i : i + BATCH_SIZE]
        result.update(_fetch_batch_with_retry(batch))

        if i + BATCH_SIZE < len(tickers):
            time.sleep(BATCH_SLEEP_SECONDS)

    return result


def _fetch_batch_with_retry(batch: list[str], max_attempts: int = 2) -> dict[str, pd.DataFrame]:
    """1バッチ分をダウンロードする。半分以上取得できない場合はレート制限を疑い、
    間隔を空けて1回だけ再試行する(上場廃止等で個別に取れないケースは再試行しても
    無駄なので、閾値以下の失敗は素直に諦める)。
    """
    yf_tickers = [f"{t}.T" for t in batch]

    for attempt in range(1, max_attempts + 1):
        data = yf.download(
            yf_tickers,
            period="3mo",  # 移動平均(20日)・RSI(14日)の計算に必要な営業日数を安定して確保するため
            interval="1d",
            group_by="ticker",
            progress=False,
            threads=False,
        )

        batch_result = {}
        for ticker, yf_ticker in zip(batch, yf_tickers):
            try:
                hist = data[yf_ticker].dropna()
            except (KeyError, IndexError):
                continue
            if not hist.empty:
                batch_result[ticker] = hist

        if len(batch_result) >= len(batch) * 0.5 or attempt == max_attempts:
            return batch_result

        time.sleep(RETRY_SLEEP_SECONDS)

    return {}


def select_candidates(settings: dict, rec_date) -> list[dict]:
    """条件(市場・株価範囲・除外銘柄)を満たす候補銘柄を、スコアの高い順に全件返す。

    直近EXCLUDE_RECENT_DAYS営業日におすすめ済みの銘柄も除外する(モメンタム型の
    スコアだと同じ銘柄が連日高スコアになりやすく、実際に連続で選ばれる問題が
    起きていたため)。
    """
    universe = build_candidate_universe(settings)
    price_data = fetch_price_data(universe["ticker"].tolist())

    excluded = set(settings.get("excluded_tickers") or [])
    excluded |= db.get_recent_recommended_tickers(rec_date, days=EXCLUDE_RECENT_DAYS)
    candidates = []
    for _, row in universe.iterrows():
        if row["ticker"] in excluded:
            continue

        hist = price_data.get(row["ticker"])
        if hist is None or hist.empty:
            continue

        prev_close = float(hist["Close"].iloc[-1])
        if not (settings["price_min"] <= prev_close <= settings["price_max"]):
            continue

        # 出来高が少ない銘柄はscore_candidateの出来高急増度が跳ねやすく、値動きも薄いため
        # 同じ銘柄が続けて選ばれがちになる。直近平均出来高が設定値未満の銘柄は除外する。
        avg_volume = float(hist["Volume"].iloc[-5:].mean())
        if avg_volume < (settings.get("min_volume") or 0):
            continue

        # 「すでに大きく上がった銘柄を追いかけて買う」リスクを減らすための2フィルター。
        # 短期MAが中期MAを上回る持続的な上昇トレンドの銘柄のみを対象にし、
        # そのうえでRSIが買われすぎ水準の銘柄は除外する(スコア自体は変更しない)。
        if not recommend_logic.is_uptrend(hist):
            continue
        if recommend_logic.is_overbought(hist):
            continue

        score = score_candidate(hist)
        if score == float("-inf"):
            continue
        candidates.append({
            "ticker": row["ticker"],
            "name": row["name"],
            "market": row["market"],
            "prev_close": prev_close,
            "score": score,
            **recommend_logic.compute_signal_metrics(hist),
        })

    candidates.sort(key=lambda c: c["score"], reverse=True)

    # J-QuantsのCodeは5桁で、末尾1桁を落として4桁化する際に別銘柄が同じticker値に
    # 衝突することがある。スコアの高い方を残して重複を除去する(スコア降順ソート後なので
    # 先に出てきた方を残せばよい)。重複したままだとSupabaseへのupsertでエラーになる。
    seen_tickers: set[str] = set()
    deduped = []
    for c in candidates:
        if c["ticker"] in seen_tickers:
            continue
        seen_tickers.add(c["ticker"])
        deduped.append(c)

    return deduped


def build_recommendation_rows(
    candidates: list[dict], settings: dict, rec_date, selection_method: str = "quant_only"
) -> list[dict]:
    rows = []
    for i, c in enumerate(candidates[: settings["recommend_count"]]):
        profit_price, loss_price = compute_target_prices(
            c["prev_close"], settings["profit_pct"], settings["loss_pct"]
        )
        rows.append({
            "rec_date": str(rec_date),
            "ticker": c["ticker"],
            "name": c["name"],
            "market": c["market"],
            "prev_close": c["prev_close"],
            "target_profit_price": profit_price,
            "target_loss_price": loss_price,
            "rank": i + 1,
            "selection_method": selection_method,
            "ai_reason": c.get("ai_reason"),
        })
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="DBに書き込まず結果を表示するだけ")
    args = parser.parse_args()

    settings = db.get_settings()
    rec_date = dt.datetime.now(JST).date()
    candidates = select_candidates(settings, rec_date)

    ai_picks = ai_select_recommendations(candidates, settings["recommend_count"])
    if ai_picks:
        rows = build_recommendation_rows(ai_picks, settings, rec_date, "ai_reranked")
    else:
        rows = build_recommendation_rows(candidates, settings, rec_date, "quant_only")

    if not rows:
        print("本日のおすすめ銘柄: なし")
    else:
        for row in rows:
            print(row)

    if not args.dry_run:
        db.upsert_recommendations(rows)
        print(f"{len(candidates)}件の候補のうち{len(rows)}件のおすすめをDBに保存しました。")
    else:
        print(f"(--dry-run のためDBへの書き込みはスキップしました。候補は{len(candidates)}件)")


if __name__ == "__main__":
    main()
