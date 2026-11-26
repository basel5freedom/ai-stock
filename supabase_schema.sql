-- stock-app 用 Supabase テーブル定義
-- Supabase の SQL Editor に貼り付けて実行してください

-- 管理画面で設定するおすすめ条件(1行のみ運用)
create table if not exists settings (
    id int primary key default 1,
    recommend_count int not null default 3,           -- おすすめ数(1〜5)
    markets text[] not null default array['プライム','スタンダード','グロース'],  -- 対象市場
    price_min int not null default 3000,              -- 株価範囲下限(円)
    price_max int not null default 5000,               -- 株価範囲上限(円)
    profit_pct numeric(5,2) not null default 3.0,       -- 利確ライン(+X%)
    loss_pct numeric(5,2) not null default 2.0,         -- 損切りライン(-Y%)
    min_volume bigint default 50000,                    -- 出来高フィルタ下限(直近平均出来高、株)
    excluded_tickers text[],                            -- (将来拡張)除外銘柄リスト
    constraint settings_single_row check (id = 1)
);

insert into settings (id) values (1) on conflict (id) do nothing;

-- 日次のおすすめ銘柄
create table if not exists recommendations (
    id bigserial primary key,
    rec_date date not null,             -- おすすめを出した日(当日)
    ticker text not null,                -- 証券コード(例: 7203)
    name text,                           -- 銘柄名
    market text,                         -- プライム/スタンダード/グロース
    prev_close numeric(10,2) not null,   -- 前日終値
    target_profit_price int not null,    -- 前日終値+X%(10円単位で四捨五入)
    target_loss_price int not null,      -- 前日終値-Y%(10円単位で四捨五入)
    rank int,                            -- 当日のおすすめ内での順位(1位〜。スコア降順)
    selection_method text,               -- 'quant_only' または 'ai_reranked'
    ai_reason text,                      -- AIによる選定理由(ai_rerankedの場合のみ)
    created_at timestamptz not null default now(),
    unique (rec_date, ticker)
);

-- 結果履歴(終値確定後に更新)
create table if not exists results (
    id bigserial primary key,
    rec_date date not null,
    ticker text not null,
    actual_close numeric(10,2),
    result_pct numeric(6,2),             -- 前日終値からの変化率(%)
    is_win boolean,                       -- 値上がりしたか
    updated_at timestamptz not null default now(),
    unique (rec_date, ticker)
);

-- 既存テーブルへの追加カラム(Supabase SQL Editorで手動実行すること)
-- alter table recommendations add column if not exists rank int;
-- 2026-11-26: AIによる最終選定(common/ai_select.py)の追加に伴い、以下を実行すること
alter table recommendations add column if not exists selection_method text;
alter table recommendations add column if not exists ai_reason text;
