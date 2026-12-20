from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
COMPANIES_PATH = DATA_DIR / "us_companies.csv"
PRICES_PATH = DATA_DIR / "us_prices.parquet"

PAGE_SIZE = 20
TOP_N_DIVIDEND = 5
SP500_GROUP = "S&P 500"
GROWTH_GROUP = "Growth"


def file_stamp(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


@st.cache_data(show_spinner=False)
def read_companies(stamp: float) -> pd.DataFrame:
    if not COMPANIES_PATH.exists():
        return pd.DataFrame()
    table = pd.read_csv(COMPANIES_PATH)
    for column in ("S&P 500", "Growth"):
        if column in table.columns:
            table[column] = table[column].astype(str).str.lower().isin({"true", "1", "yes"})
    return table


@st.cache_data(show_spinner=False)
def read_prices(stamp: float) -> pd.DataFrame:
    if not PRICES_PATH.exists():
        return pd.DataFrame()
    prices = pd.read_parquet(PRICES_PATH)
    prices.index = pd.to_datetime(prices.index)
    return prices.sort_index()


def load_companies() -> pd.DataFrame:
    return read_companies(file_stamp(COMPANIES_PATH))


def load_prices() -> pd.DataFrame:
    return read_prices(file_stamp(PRICES_PATH))


def chart_companies(companies: pd.DataFrame, prices: pd.DataFrame) -> pd.DataFrame:
    if companies.empty or prices.empty:
        return pd.DataFrame()
    priced = set(prices.columns)
    return companies[companies["Ticker"].isin(priced)].copy()


def group_rows(companies: pd.DataFrame, prices: pd.DataFrame, group: str, sector: str | None = None) -> pd.DataFrame:
    """Companies of one list in page order: S&P 500 largest first, Growth newest listing first."""
    available = chart_companies(companies, prices)
    if available.empty:
        return available

    if group == SP500_GROUP:
        selected = available[available["S&P 500"]].sort_values("Market Cap", ascending=False)
    elif group == GROWTH_GROUP:
        selected = available[available["Growth"]].sort_values(["Listed", "Market Cap"], ascending=False)
    else:
        return pd.DataFrame()

    if sector and sector != "All":
        selected = selected[selected["Sector"] == sector]
    selected = selected.reset_index(drop=True)
    selected.insert(0, "Page", selected.index // PAGE_SIZE + 1)
    return selected


def build_hover(row: pd.Series, growth_details: bool = False) -> str:
    if pd.isna(row.get("Price")):
        eps_text = "n/a"
        dividend_text = "n/a"
    else:
        eps_text = f"{row['EPS']:.2f}" if pd.notna(row.get("EPS")) else "n/a"
        dividend = row.get("Dividend")
        if pd.notna(dividend) and dividend > 0:
            yield_pct = row.get("Dividend Yield %")
            yield_text = f"{yield_pct:.2f}% yield" if pd.notna(yield_pct) else "yield n/a"
            dividend_text = f"${dividend:.2f}/yr ({yield_text})"
        else:
            dividend_text = "none"

    lines = [
        f"<b>{row['Ticker']}</b> · {row['Company']}",
        "Date: %{x|%b %d, %Y}",
        "Price: $%{y:,.2f}",
        f"EPS (TTM): {eps_text}",
        f"Dividend: {dividend_text}",
        f"Sector: {row['Sector']}",
    ]
    if growth_details:
        growth = row.get("Revenue Growth %")
        listed = row.get("Listed") if pd.notna(row.get("Listed")) else "n/a"
        lines.append(f"Listed: {listed}")
        lines.append("Revenue growth: " + (f"{growth:+,.1f}%" if pd.notna(growth) else "n/a"))
    return "<br>".join(lines) + "<extra></extra>"


def draw_chart(selected: pd.DataFrame, prices: pd.DataFrame, title: str, growth_details: bool = False) -> go.Figure:
    figure = go.Figure()
    dates = []
    values = []
    for row in selected.to_dict("records"):
        ticker = row["Ticker"]
        if ticker not in prices.columns:
            continue
        series = prices[ticker].dropna()
        if series.empty:
            continue
        dates.extend([series.index.min(), series.index.max()])
        values.extend(series.tolist())
        figure.add_trace(
            go.Scatter(
                x=series.index.strftime("%Y-%m-%d"),
                y=series.round(2).values,
                name=f"{ticker} · {str(row['Company'])[:22]}",
                mode="lines",
                visible="legendonly",
                hovertemplate=build_hover(pd.Series(row), growth_details),
            )
        )
    figure.update_layout(
        title=title,
        xaxis_title="Date",
        yaxis_title="Price (USD)",
        legend_title_text="Click a ticker to show it",
        height=600,
        margin=dict(l=40, r=20, t=60, b=40),
    )
    # Hidden traces leave Plotly on its empty default range (around year 2000).
    if dates and values:
        low = min(values)
        high = max(values)
        pad = (high - low) * 0.05 or 1
        figure.update_xaxes(range=[min(dates).strftime("%Y-%m-%d"), max(dates).strftime("%Y-%m-%d")])
        figure.update_yaxes(range=[max(0, low - pad), high + pad])
    return figure


def page_slice(selected: pd.DataFrame, page: int) -> tuple[pd.DataFrame, int, int, int]:
    if selected.empty:
        return selected, 1, 0, 0
    total_pages = int(selected["Page"].max())
    page = min(max(int(page), 1), total_pages)
    page_rows = selected[selected["Page"] == page]
    first = int(page_rows.index[0]) + 1
    last = int(page_rows.index[-1]) + 1
    return page_rows, page, first, last


def company_list_table(selected: pd.DataFrame) -> pd.DataFrame:
    if selected.empty:
        return selected
    view = selected[
        ["Page", "Ticker", "Company", "Sector", "Listed", "Revenue Growth %", "Price", "EPS", "Dividend Yield %"]
    ].copy()
    view["Market Cap $B"] = selected["Market Cap"] / 1e9
    return view.round(2)


def top_dividend_table(companies: pd.DataFrame, top_n: int = TOP_N_DIVIDEND) -> pd.DataFrame:
    listed = companies[companies["S&P 500"] | companies["Growth"]]
    payers = listed[listed["Dividend Yield %"] > 0].copy()
    if payers.empty:
        return payers
    payers["Rank"] = (
        payers.groupby("Sector")["Dividend Yield %"].rank(method="first", ascending=False).astype(int)
    )
    top = payers[payers["Rank"] <= top_n].sort_values(["Sector", "Rank"])
    top = top.rename(columns={"Dividend": "Dividend $/yr"})
    columns = [
        "Sector",
        "Rank",
        "Ticker",
        "Company",
        "Dividend Yield %",
        "Dividend $/yr",
        "EPS",
        "Payout Ratio %",
        "P/E",
        "Price",
    ]
    return top[columns].set_index(["Sector", "Rank"]).round(2)


def render_page_controls(page_key: str, total_pages: int) -> int:
    if page_key not in st.session_state:
        st.session_state[page_key] = 1
    page = min(max(int(st.session_state[page_key]), 1), max(total_pages, 1))
    st.session_state[page_key] = page

    previous_col, label_col, next_col = st.columns([1, 2, 1])
    with previous_col:
        if st.button("Prev", key=f"{page_key}_prev", disabled=page <= 1):
            st.session_state[page_key] = page - 1
            st.rerun()
    with label_col:
        st.markdown(f"Page {page} of {total_pages}")
    with next_col:
        if st.button("Next", key=f"{page_key}_next", disabled=page >= total_pages):
            st.session_state[page_key] = page + 1
            st.rerun()
    return st.session_state[page_key]


def render_group_chart(group: str, companies: pd.DataFrame, prices: pd.DataFrame) -> None:
    sectors = ["All"] + sorted(companies.loc[
        companies["S&P 500"] if group == SP500_GROUP else companies["Growth"], "Sector"
    ].dropna().unique())
    sector = st.selectbox("Sector", sectors, key=f"us_{group}_sector")
    selected = group_rows(companies, prices, group, sector)
    if selected.empty:
        st.info("No companies match that selection.")
        return

    total_pages = int(selected["Page"].max())
    page_key = f"us_{group}_page"
    # Changing the sector starts that filtered list on page 1.
    sector_key = f"us_{group}_sector_seen"
    if st.session_state.get(sector_key) != sector:
        st.session_state[page_key] = 1
        st.session_state[sector_key] = sector

    page = render_page_controls(page_key, total_pages)
    page_rows, page, first, last = page_slice(selected, page)
    label = group if sector == "All" else f"{group} · {sector}"
    title = f"{label} · page {page} of {total_pages} (companies {first} to {last} of {len(selected)})"
    figure = draw_chart(page_rows, prices, title, growth_details=group == GROWTH_GROUP)
    st.plotly_chart(figure, width="stretch")

    if group == GROWTH_GROUP:
        st.markdown("#### Growth companies")
        st.caption("Newest listing first. The Page column matches the chart pages above.")
    else:
        st.markdown("#### S&P 500 companies")
        st.caption("Largest market cap first. The Page column matches the chart pages above.")
    st.dataframe(company_list_table(selected), width="stretch", hide_index=True)


def render_us_explore() -> None:
    st.markdown("### US Explore")
    st.caption(
        "S&P 500 companies and recently listed US growth companies. "
        "Lines start hidden: click a ticker in the legend to show it. "
        "Hover a line for EPS, dividend and sector. Charts use the saved data in the data folder."
    )

    companies = load_companies()
    prices = load_prices()
    if companies.empty:
        st.info("Saved US company list not found (data/us_companies.csv).")
        return
    if prices.empty:
        st.info("Saved US price history not found (data/us_prices.parquet).")
        return

    sp_count = int(companies["S&P 500"].sum())
    growth_count = int(companies["Growth"].sum())
    st.caption(f"{sp_count} S&P 500 companies, {growth_count} growth companies.")

    sp_tab, growth_tab = st.tabs(["S&P 500", "Growth"])
    with sp_tab:
        render_group_chart(SP500_GROUP, companies, prices)
    with growth_tab:
        render_group_chart(GROWTH_GROUP, companies, prices)


def render_us_dividend() -> None:
    st.markdown("### US Dividend")
    st.caption(
        "Top dividend-paying stocks in each sector, from the saved S&P 500 and growth lists. "
        "Ranked by dividend yield."
    )

    companies = load_companies()
    if companies.empty:
        st.info("Saved US company list not found (data/us_companies.csv).")
        return

    table = top_dividend_table(companies)
    if table.empty:
        st.info("No dividend-paying companies in the saved list.")
        return

    sectors = ["All"] + sorted(table.index.get_level_values("Sector").unique())
    sector = st.selectbox("Sector", sectors, key="us_dividend_sector")
    if sector != "All":
        table = table.loc[sector]
    st.dataframe(table, width="stretch")
