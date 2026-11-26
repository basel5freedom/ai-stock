"""Supabase(Postgres)への読み書きをまとめたモジュール。"""
from __future__ import annotations

from functools import lru_cache

from supabase import Client, create_client

from .config import get_config


@lru_cache
def get_client() -> Client:
    url = get_config("SUPABASE_URL")
    key = get_config("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError("SUPABASE_URL / SUPABASE_KEY が設定されていません")
    return create_client(url, key)


def get_settings() -> dict:
    res = get_client().table("settings").select("*").eq("id", 1).single().execute()
    return res.data


def update_settings(values: dict) -> None:
    get_client().table("settings").update(values).eq("id", 1).execute()


def get_recommendations(rec_date) -> list[dict]:
    res = (
        get_client()
        .table("recommendations")
        .select("*")
        .eq("rec_date", str(rec_date))
        .execute()
    )
    return res.data


def upsert_recommendations(rows: list[dict]) -> None:
    if not rows:
        return
    get_client().table("recommendations").upsert(rows, on_conflict="rec_date,ticker").execute()


def get_recent_recommended_tickers(before_date, days: int = 2) -> set[str]:
    """指定日より前、直近days営業日分(recommendationsに実際に記録がある日)の
    おすすめ銘柄tickerの集合を返す。連日同じ銘柄が選ばれるのを防ぐ除外リスト用
    (土日・祝日を挟んでも「記録がある直近days日」を数えるので正しく機能する)。
    """
    res = (
        get_client()
        .table("recommendations")
        .select("rec_date,ticker")
        .lt("rec_date", str(before_date))
        .order("rec_date", desc=True)
        .limit(200)
        .execute()
    )
    tickers: set[str] = set()
    seen_dates: list[str] = []
    for row in res.data:
        d = row["rec_date"]
        if d not in seen_dates:
            if len(seen_dates) >= days:
                break
            seen_dates.append(d)
        tickers.add(row["ticker"])
    return tickers


def get_results_history() -> list[dict]:
    results = (
        get_client()
        .table("results")
        .select("*")
        .order("rec_date", desc=True)
        .execute()
    ).data

    # resultsテーブルには銘柄名・市場・前日終値が無いため、recommendationsテーブルから
    # (rec_date, ticker)をキーに引いて付加する。
    recs = (
        get_client()
        .table("recommendations")
        .select("rec_date,ticker,name,market,prev_close,rank")
        .execute()
        .data
    )
    info_map = {(r["rec_date"], r["ticker"]): r for r in recs}

    for row in results:
        info = info_map.get((row["rec_date"], row["ticker"]), {})
        row["name"] = info.get("name")
        row["market"] = info.get("market")
        row["rank"] = info.get("rank")

        prev_close = info.get("prev_close")
        actual_close = row.get("actual_close")
        if prev_close is not None and actual_close is not None:
            row["diff_amount"] = actual_close - prev_close
        else:
            row["diff_amount"] = None

    return results


def upsert_results(rows: list[dict]) -> None:
    if not rows:
        return
    get_client().table("results").upsert(rows, on_conflict="rec_date,ticker").execute()


def get_latest_recommendation_date() -> str | None:
    """recommendationsテーブルにある最新のrec_dateを返す(結果未確定の日を判定するため)。"""
    res = (
        get_client()
        .table("recommendations")
        .select("rec_date")
        .order("rec_date", desc=True)
        .limit(1)
        .execute()
    )
    return res.data[0]["rec_date"] if res.data else None


def has_results(rec_date) -> bool:
    res = (
        get_client()
        .table("results")
        .select("id")
        .eq("rec_date", str(rec_date))
        .limit(1)
        .execute()
    )
    return len(res.data) > 0
