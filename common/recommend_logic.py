"""おすすめ銘柄の選定ロジックと価格計算のヘルパー。"""
from __future__ import annotations

import math

import pandas as pd

RSI_PERIOD = 14
RSI_OVERBOUGHT_THRESHOLD = 70.0
TREND_SHORT_WINDOW = 5
TREND_LONG_WINDOW = 20


def round_to_10_yen(price: float) -> int:
    """10円単位で四捨五入する。"""
    return int(math.floor(price / 10 + 0.5) * 10)


def compute_target_prices(prev_close: float, profit_pct: float, loss_pct: float) -> tuple[int, int]:
    """前日終値から利確ライン(+profit_pct%)と損切りライン(-loss_pct%)を10円単位で算出する。"""
    profit_price = round_to_10_yen(prev_close * (1 + profit_pct / 100))
    loss_price = round_to_10_yen(prev_close * (1 - loss_pct / 100))
    return profit_price, loss_price


def score_candidate(hist) -> float:
    """直近の値動きからおすすめ度をスコアリングする(第一版のシンプルなロジック)。

    - 直近5営業日の値上がり率(モメンタム)
    - 直近出来高が過去平均より多いか(出来高急増)
    の2つを合算しただけの単純なスコア。追加条件(業種分散・IPO除外等)を
    導入する場合はこの関数を拡張する。
    """
    if hist is None or len(hist) < 6:
        return float("-inf")

    closes = hist["Close"]
    volumes = hist["Volume"]

    momentum = (closes.iloc[-1] / closes.iloc[-6] - 1) * 100
    avg_volume = volumes.iloc[-6:-1].mean()
    latest_volume = volumes.iloc[-1]
    volume_ratio = (latest_volume / avg_volume) if avg_volume else 0

    return momentum + volume_ratio


def compute_rsi(closes: pd.Series, period: int = RSI_PERIOD) -> float:
    """RSI(相対力指数、0〜100)の簡易版を計算する。

    Wilderの厳密な平滑化ではなく単純移動平均ベースの近似だが、
    「買われすぎ」をスクリーニングする用途には十分な精度。
    """
    delta = closes.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(period).mean().iloc[-1]
    avg_loss = loss.rolling(period).mean().iloc[-1]
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def is_overbought(hist, threshold: float = RSI_OVERBOUGHT_THRESHOLD) -> bool:
    """RSIが閾値以上(=買われすぎ)ならTrue。データ不足時は除外しすぎないようFalseを返す。"""
    closes = hist["Close"]
    if len(closes) < RSI_PERIOD + 1:
        return False
    return compute_rsi(closes) >= threshold


def is_uptrend(hist, short: int = TREND_SHORT_WINDOW, long: int = TREND_LONG_WINDOW) -> bool:
    """短期移動平均が中期移動平均を上回っていれば「持続した上昇トレンド」とみなしTrueを返す。

    一日限りの急騰銘柄を弾き、地に足の着いた上昇基調の銘柄だけを残すためのフィルター。
    データ不足(上場直後等でlong本分の値動きが無い)の場合は安全側でFalse(=除外)にする。
    """
    closes = hist["Close"]
    if len(closes) < long:
        return False
    ma_short = closes.rolling(short).mean().iloc[-1]
    ma_long = closes.rolling(long).mean().iloc[-1]
    return ma_short > ma_long


def compute_signal_metrics(hist) -> dict:
    """score_candidateが合算する前の個別指標を、AIによる最終選定に渡すために計算する。

    score_candidate・is_uptrend・is_overboughtと同じ計算だが、1つのスコアに
    合算せず個別の値として返す(AIに「何を根拠にしたか」を数値で渡すため)。
    """
    closes = hist["Close"]
    volumes = hist["Volume"]

    momentum_pct = (closes.iloc[-1] / closes.iloc[-6] - 1) * 100 if len(closes) >= 6 else 0.0

    avg_volume = volumes.iloc[-6:-1].mean() if len(volumes) >= 6 else 0.0
    latest_volume = volumes.iloc[-1]
    volume_ratio = (latest_volume / avg_volume) if avg_volume else 0.0

    rsi = compute_rsi(closes) if len(closes) >= RSI_PERIOD + 1 else 50.0

    ma_trend_pct = 0.0
    if len(closes) >= TREND_LONG_WINDOW:
        ma_short = closes.rolling(TREND_SHORT_WINDOW).mean().iloc[-1]
        ma_long = closes.rolling(TREND_LONG_WINDOW).mean().iloc[-1]
        ma_trend_pct = (ma_short / ma_long - 1) * 100 if ma_long else 0.0

    return {
        "momentum_pct": float(momentum_pct),
        "volume_ratio": float(volume_ratio),
        "rsi": float(rsi),
        "ma_trend_pct": float(ma_trend_pct),
    }
