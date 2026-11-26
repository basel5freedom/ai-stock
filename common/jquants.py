"""J-Quants API V2(Freeプラン)から上場銘柄一覧・市場区分を取得するモジュール。

株価・出来高はJ-Quants Freeプランでは遅延があるため使わず、
市場区分(プライム/スタンダード/グロース)の取得のみに用いる。

V2では認証方式がリフレッシュトークン/IDトークン方式からAPIキー方式に変更された
(2026年6月にV1が終了)。ダッシュボードの「設定 > APIキー」で発行したキーを
`x-api-key` ヘッダーで送る。
"""
from __future__ import annotations

import datetime as dt

import requests

from .config import get_config

JQUANTS_BASE = "https://api.jquants.com/v2"

# Freeプランは直近12週間のデータにアクセスできないため、余裕を持って13週間前を指定する。
# 市場区分は日次で頻繁に変わる情報ではないため、この程度の遅延は実用上問題ない。
FREE_PLAN_DELAY_WEEKS = 13


def _headers() -> dict:
    api_key = get_config("JQUANTS_API_KEY")
    if not api_key:
        raise RuntimeError("JQUANTS_API_KEY が設定されていません")
    return {"x-api-key": api_key}


def get_listed_info(as_of: dt.date | None = None) -> list[dict]:
    """上場銘柄一覧(証券コード・銘柄名・市場区分)を取得する。

    Freeプランはデータ範囲に制限があるため、明示的に過去の日付を指定する。
    """
    if as_of is None:
        as_of = dt.date.today() - dt.timedelta(weeks=FREE_PLAN_DELAY_WEEKS)

    all_rows: list[dict] = []
    params: dict = {"date": as_of.strftime("%Y%m%d")}
    headers = _headers()

    while True:
        res = requests.get(
            f"{JQUANTS_BASE}/equities/master",
            headers=headers,
            params=params,
            timeout=30,
        )
        if res.status_code >= 400:
            print("=== J-Quants APIエラーレスポンス ===")
            print("status:", res.status_code)
            print("body:", res.text)
        res.raise_for_status()
        body = res.json()
        all_rows.extend(body.get("data", []))

        pagination_key = body.get("pagination_key")
        if not pagination_key:
            break
        params["pagination_key"] = pagination_key

    return all_rows
