"""AIによるおすすめ銘柄の最終選定(オプション機能)。

量的フィルタ(recommend_logic.score_candidate等)で絞り込んだ候補の中から、
Claude(Sonnet 5.5)が数値データのみを根拠に最終的な順位・理由を生成する。

- 候補にないtickerが返ってきた場合、候補が1件も有効でなかった場合、API呼び出しに
  失敗した場合はNoneを返す。呼び出し側(scripts/fetch_and_recommend.py)はNoneのとき
  量的スコアのみのフォールバックに切り替える(ANTHROPIC_API_KEY未設定の場合も同様に
  Noneを返すため、キーを設定しなければ従来どおりの量的スコアのみの動作になる)。
- ニュース等の外部情報は意図的に使わない。将来の株価を予測する表現も避けさせる
  (「直近の値動き傾向の機械的な解釈」という位置づけを崩さないための方針。
  2026-11-26、社長と協議のうえ決定)。
"""
from __future__ import annotations

import json

from pydantic import BaseModel

from .config import get_config

MODEL = "claude-sonnet-5-5"

# AIに渡す候補数(量的スコア上位からこの件数まで)。全候補を渡すとコスト・ノイズが
# 増えるため、十分な選択肢が残る範囲に絞る。
MAX_CANDIDATES_TO_AI = 20

SYSTEM_PROMPT = """あなたは株式の日次スクリーニング結果を解釈するアシスタントです。
与えられた候補銘柄の数値データ(直近の値動き・出来高・移動平均トレンド・RSI等)のみをもとに、
「直近の値動きが持続しそうか」という順張りの観点で有望な順に並べ替えてください。

厳守事項:
- 必ず与えられた候補のtickerの中からのみ選ぶこと。存在しないtickerを作らない
- 与えられていない情報(ニュース・決算発表・一般知識など)を根拠に使わない
- 「上がります」「的中します」など将来の株価を断定的に予測する表現は使わず、
  観測された値動き傾向の解釈にとどめる
- reasonは日本語で1〜2文、簡潔に書く"""


class StockPick(BaseModel):
    ticker: str
    reason: str


class SelectionResult(BaseModel):
    picks: list[StockPick]


def ai_select_recommendations(candidates: list[dict], count: int) -> list[dict] | None:
    """量的スコア上位の候補からAIが最終選定する。失敗時はNoneを返す。"""
    if not candidates or count <= 0:
        return None

    api_key = get_config("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    try:
        import anthropic
    except ImportError:
        print("[ai_select] anthropicパッケージが未インストールのため量的スコアにフォールバックします。")
        return None

    pool = candidates[:MAX_CANDIDATES_TO_AI]
    payload = [
        {
            "ticker": c["ticker"],
            "name": c["name"],
            "quant_rank": i + 1,
            "momentum_pct": round(c.get("momentum_pct", 0.0), 2),
            "volume_ratio": round(c.get("volume_ratio", 0.0), 2),
            "rsi": round(c.get("rsi", 0.0), 1),
            "ma_trend_pct": round(c.get("ma_trend_pct", 0.0), 2),
        }
        for i, c in enumerate(pool)
    ]

    user_message = (
        f"以下は量的スコア上位{len(pool)}件の候補です(quant_rankは量的スコアでの順位、"
        f"小さいほど上位)。この中から最大{count}件を、有望と考える順に選んでください。\n\n"
        + json.dumps(payload, ensure_ascii=False)
    )

    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.parse(
            model=MODEL,
            max_tokens=2000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_message}],
            output_format=SelectionResult,
        )
    except Exception as exc:  # noqa: BLE001 API障害時は量的スコアにフォールバックする
        print(f"[ai_select] AI呼び出しに失敗したため量的スコアにフォールバックします: {exc}")
        return None

    by_ticker = {c["ticker"]: c for c in pool}
    selected: list[dict] = []
    seen: set[str] = set()
    for pick in response.parsed_output.picks:
        if pick.ticker not in by_ticker or pick.ticker in seen:
            continue
        seen.add(pick.ticker)
        row = dict(by_ticker[pick.ticker])
        row["ai_reason"] = pick.reason
        selected.append(row)
        if len(selected) >= count:
            break

    if not selected:
        print("[ai_select] AIの出力に候補内の有効なtickerが無かったため量的スコアにフォールバックします。")
        return None

    return selected
