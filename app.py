"""stock-app のメイン画面(一般ユーザー向け)。"""
import datetime as dt

import pandas as pd
import streamlit as st

from common import db
from common.auth import require_password

st.set_page_config(page_title="デイトレおすすめ株", page_icon="📈")

require_password("APP_PASSWORD_HASH", label="パスワード")

st.title("📈 本日のおすすめ株")

JST = dt.timezone(dt.timedelta(hours=9))
today = dt.datetime.now(JST).date()

recommendations = db.get_recommendations(today)

if not recommendations:
    st.info("本日のおすすめ: **おすすめなし**")
else:
    df = pd.DataFrame(recommendations).sort_values("rank")
    df["順位"] = df["rank"].apply(lambda r: f"{int(r)}位" if pd.notna(r) else "-")
    df["AIコメント"] = df.get("ai_reason", pd.Series(dtype=str)).fillna("-")
    df = df.rename(columns={
        "ticker": "証券コード",
        "name": "銘柄名",
        "market": "市場",
        "prev_close": "前日終値",
        "target_profit_price": "利確目安(+)",
        "target_loss_price": "損切り目安(-)",
    })
    st.dataframe(
        df[["順位", "証券コード", "銘柄名", "市場", "前日終値", "利確目安(+)", "損切り目安(-)", "AIコメント"]],
        hide_index=True,
        use_container_width=True,
    )

st.divider()
st.subheader("📊 結果履歴")

history = db.get_results_history()
if not history:
    st.write("まだ結果履歴がありません。")
else:
    hist_df = pd.DataFrame(history)
    hist_df["rec_date"] = pd.to_datetime(hist_df["rec_date"])
    hist_df["順位"] = hist_df["rank"].apply(lambda r: f"{int(r)}位" if pd.notna(r) else "-")
    hist_df = hist_df.rename(columns={
        "rec_date": "日付",
        "ticker": "証券コード",
        "name": "銘柄名",
        "market": "市場",
        "actual_close": "終値",
        "diff_amount": "変化額(円)",
        "result_pct": "変化率(%)",
        "is_win": "勝敗",
    })
    hist_df["勝敗"] = hist_df["勝敗"].map({True: "勝ち", False: "負け"}).fillna("-")
    hist_df["年月"] = hist_df["日付"].dt.strftime("%Y-%m")

    display_columns = [
        "日付", "順位", "証券コード", "銘柄名", "市場", "終値", "変化額(円)", "変化率(%)", "勝敗",
    ]
    # 「順位」は表示用に"1位"等へ整形済みの文字列のため、並び替えは元のrank(数値)で行う
    # (文字列のままだと"10位"が"2位"より前に来てしまう)。
    display_df = hist_df.sort_values(["日付", "rank"], ascending=[False, True]).reindex(
        columns=display_columns
    )
    display_df["日付"] = display_df["日付"].dt.strftime("%Y-%m-%d")
    display_df["変化率(%)"] = display_df["変化率(%)"].round(1)
    st.dataframe(
        display_df,
        hide_index=True,
        use_container_width=True,
    )

    def _win_rate(s: pd.Series) -> float | None:
        # 引き分け("-")は勝敗どちらにもカウントしない(分母からも除外)
        counted = s[s != "-"]
        if len(counted) == 0:
            return None
        return (counted == "勝ち").sum() / len(counted) * 100

    def _win_rate_table(df: pd.DataFrame, period_col: str) -> pd.DataFrame:
        """期間(年月 or 年)ごとに、全体(ALL)と市場別の勝率を並べた表を作る。"""
        periods = sorted(df[period_col].dropna().unique(), reverse=True)
        rows = []
        for period in periods:
            period_df = df[df[period_col] == period]
            rows.append({period_col: period, "市場": "ALL", "勝率(%)": _win_rate(period_df["勝敗"])})
            for market in ["プライム", "スタンダード", "グロース"]:
                sub = period_df[period_df["市場"] == market]
                rate = _win_rate(sub["勝敗"]) if len(sub) > 0 else None
                rows.append({period_col: period, "市場": market, "勝率(%)": rate})

        result = pd.DataFrame(rows)
        result["勝率(%)"] = pd.to_numeric(result["勝率(%)"], errors="coerce").round(1)
        # 見た目を期間でまとめるため、同じ期間の2行目以降は空欄にする(結合セル風の表示)
        result.loc[result[period_col].duplicated(), period_col] = ""
        return result

    hist_df["年"] = hist_df["日付"].dt.strftime("%Y")

    st.subheader("🏆 月次勝率")
    st.dataframe(
        _win_rate_table(hist_df, "年月"), hide_index=True, use_container_width=True
    )

    st.subheader("📅 年次勝率")
    st.dataframe(
        _win_rate_table(hist_df, "年"), hide_index=True, use_container_width=True
    )
