"""管理画面(おすすめ条件の設定)。"""
import streamlit as st

from common import db
from common.auth import require_password

st.set_page_config(page_title="管理画面", page_icon="⚙️")

require_password("ADMIN_PASSWORD_HASH", label="管理者パスワード")

st.title("⚙️ 管理画面")

settings = db.get_settings()

recommend_count = st.selectbox(
    "おすすめ数",
    options=[1, 2, 3, 4, 5],
    index=[1, 2, 3, 4, 5].index(settings["recommend_count"]),
)

markets = st.multiselect(
    "対象市場",
    options=["プライム", "スタンダード", "グロース"],
    default=settings["markets"],
)

col1, col2 = st.columns(2)
with col1:
    price_min = st.number_input(
        "株価範囲(下限・円)", min_value=0, value=int(settings["price_min"]), step=100
    )
with col2:
    price_max = st.number_input(
        "株価範囲(上限・円)", min_value=0, value=int(settings["price_max"]), step=100
    )

min_volume = st.number_input(
    "最低出来高(直近平均、株)",
    min_value=0,
    value=int(settings.get("min_volume") or 50000),
    step=10000,
    help=(
        "直近の平均出来高がこれを下回る銘柄は候補から除外します。"
        "出来高が少ない銘柄は値動きが薄く、同じ銘柄が続けて選ばれやすくなるため設定しています。"
    ),
)

col3, col4 = st.columns(2)
with col3:
    profit_pct = st.number_input(
        "前日終値からの利確ライン(+%)",
        min_value=0.1,
        value=float(settings["profit_pct"]),
        step=0.1,
        help="この値で購入時の指値(利確)を決めます。",
    )
with col4:
    loss_pct = st.number_input(
        "前日終値からの損切りライン(-%)",
        min_value=0.1,
        value=float(settings["loss_pct"]),
        step=0.1,
        help="この値で購入時の逆指値(損切り)を決めます。",
    )

if st.button("保存"):
    if price_min > price_max:
        st.error("株価範囲の下限が上限を超えています。")
    elif not markets:
        st.error("対象市場を1つ以上選択してください。")
    else:
        db.update_settings({
            "recommend_count": recommend_count,
            "markets": markets,
            "price_min": price_min,
            "price_max": price_max,
            "profit_pct": profit_pct,
            "loss_pct": loss_pct,
            "min_volume": min_volume,
        })
        st.success("設定を保存しました。")
