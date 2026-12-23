"""Sales dashboard. Start it with `streamlit run app/dashboard.py`.

It only reads the warehouse built by `python -m retail_bi run`; every KPI comes from SQL.
"""

import os
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from retail_bi.config import Settings
from retail_bi.forecast import BASELINE
from retail_bi.segmentation import SEGMENT_ORDER
from retail_bi.warehouse import kpi

SETTINGS = Settings()
WAREHOUSE = Path(os.environ.get("RETAIL_BI_WAREHOUSE", SETTINGS.warehouse_path))
BLUE, ORANGE, GREY, GRID = "#257de0", "#f47230", "#9c9c9c", "#e6e6e6"
BLUES = [[0, "#eaf3fe"], [0.33, "#84b9f3"], [0.67, "#257de0"], [1, "#0e3d7e"]]

PERIODS = {
    "Year 2: Dec 2010 to Nov 2011": (SETTINGS.year_2_start, SETTINGS.year_2_end),
    "Year 1: Dec 2009 to Nov 2010": (SETTINGS.year_1_start, SETTINGS.year_2_start),
    "All data: Dec 2009 to 9 Dec 2011": (None, None),
}


@st.cache_resource
def connection() -> duckdb.DuckDBPyConnection:
    """One read-only connection for the whole app."""
    return duckdb.connect(str(WAREHOUSE), read_only=True)


@st.cache_data
def query(sql: str, values: tuple = ()) -> pd.DataFrame:
    """Result of a query, kept in memory."""
    return connection().cursor().execute(sql, list(values)).df()


def style(figure: go.Figure, height: int = 340) -> go.Figure:
    """Same look for every chart."""
    figure.update_layout(
        height=height,
        margin={"l": 10, "r": 20, "t": 20, "b": 10},
        plot_bgcolor="white",
        paper_bgcolor="white",
        font={"color": "#191919", "size": 13},
        legend={"orientation": "h", "y": 1.12, "x": 0},
        hoverlabel={"bgcolor": "white"},
    )
    figure.update_xaxes(gridcolor=GRID, zeroline=False, automargin=True)
    figure.update_yaxes(gridcolor=GRID, zeroline=False, automargin=True)
    return figure


def show(figure: go.Figure) -> None:
    """Draw a chart on the full width."""
    st.plotly_chart(figure, width="stretch", config={"displayModeBar": False}, theme=None)


def bars(names: list[str], values: list[float], label: str, text: list[str]) -> go.Figure:
    """Horizontal bars, first name at the top."""
    figure = go.Figure(
        go.Bar(
            x=values,
            y=names,
            orientation="h",
            marker_color=BLUE,
            text=text,
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{y}<br>" + label + ": %{text}<extra></extra>",
        )
    )
    style(figure)
    figure.update_yaxes(autorange="reversed", showgrid=False)
    figure.update_xaxes(showticklabels=False, showgrid=False, range=[0, max(values) * 1.2])
    return figure


def thousands(value: float) -> str:
    """12345 -> £12k, 2700000 -> £2.7M."""
    return f"£{value / 1e6:,.1f}M" if value >= 1e6 else f"£{value / 1000:,.0f}k"


def sales_page() -> None:
    """KPIs, season, countries and products for a period and a country."""
    st.title("Sales")
    left, right = st.columns(2)
    period = left.selectbox("Period", list(PERIODS))
    countries = query("""
        SELECT country FROM fact_sales JOIN dim_country USING (country_key)
        GROUP BY country ORDER BY sum(amount) DESC""")["country"]
    choice = right.selectbox("Country", ["All countries", *countries])
    country = None if choice == "All countries" else choice
    date_from, date_to = PERIODS[period]
    now = kpi(connection().cursor(), date_from, date_to, country)
    before = None
    if date_from == SETTINGS.year_2_start:
        before = kpi(connection().cursor(), SETTINGS.year_1_start, SETTINGS.year_2_start, country)

    def metric(column, label: str, name: str, form: str, *, points: bool = False) -> None:
        change = None
        if before and before[name]:
            gap = now[name] - before[name] if points else now[name] / before[name] - 1
            change = f"{gap * 100:+.1f} {'points' if points else '%'} on year 1"
        colour = "inverse" if name == "return_rate" else "normal"
        value = "n/a" if pd.isna(now[name]) else form.format(now[name])
        column.metric(label, value, change, delta_color=colour)

    columns = [*st.columns(3), *st.columns(3)]
    metric(columns[0], "Net revenue", "net_revenue", "£{:,.0f}")
    metric(columns[1], "Orders", "orders", "{:,.0f}")
    metric(columns[2], "Average order", "average_order_value", "£{:,.0f}")
    metric(columns[3], "Active customers", "active_customers", "{:,.0f}")
    metric(columns[4], "Repeat rate", "repeat_rate", "{:.1%}", points=True)
    metric(columns[5], "Return rate", "return_rate", "{:.1%}", points=True)

    st.subheader("Net revenue by month")
    months = query(
        """
        SELECT comparison_year, month_start, CAST(sum(amount) AS DOUBLE) AS net_revenue
        FROM fact_sales
        JOIN dim_date ON dim_date.date = fact_sales.sale_date
        JOIN dim_country USING (country_key)
        WHERE comparison_year <> 'Outside' AND (?::VARCHAR IS NULL OR country = ?)
        GROUP BY ALL ORDER BY month_start""",
        (country, country),
    )
    figure = go.Figure()
    for year, colour in (("Year 1", GREY), ("Year 2", BLUE)):
        part = months[months["comparison_year"] == year]
        figure.add_scatter(
            x=part["month_start"].dt.strftime("%b"),
            y=part["net_revenue"],
            name=year,
            line={"color": colour, "width": 2.5},
            hovertemplate="%{x}: £%{y:,.0f}",
        )
    style(figure)
    order = ["Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov"]
    figure.update_xaxes(categoryorder="array", categoryarray=order, showgrid=False)
    figure.update_yaxes(tickprefix="£", rangemode="tozero")
    figure.update_layout(hovermode="x unified")
    show(figure)
    st.caption("Always the two full years. December 2011 is left out: the data stops on the 9th.")

    values = (date_from, date_from, date_to, date_to, country, country)
    where = """
        WHERE (?::DATE IS NULL OR sale_date >= ?) AND (?::DATE IS NULL OR sale_date < ?)
          AND (?::VARCHAR IS NULL OR country = ?)"""
    left, right = st.columns(2)
    with left:
        st.subheader("Top products")
        top = query(
            f"""
            SELECT product, CAST(sum(amount) AS DOUBLE) AS net_revenue
            FROM fact_sales
            JOIN dim_product USING (product_key)
            JOIN dim_country USING (country_key)
            {where} GROUP BY product ORDER BY net_revenue DESC LIMIT 10""",
            values,
        )
        amounts = top["net_revenue"].tolist()
        names = top["product"].str.capitalize().tolist()
        show(bars(names, amounts, "Net revenue", [thousands(v) for v in amounts]))
    with right:
        st.subheader("Top countries outside the UK")
        top = query(
            f"""
            SELECT country, CAST(sum(amount) AS DOUBLE) AS net_revenue
            FROM fact_sales JOIN dim_country USING (country_key)
            {where} AND country <> 'United Kingdom'
            GROUP BY country ORDER BY net_revenue DESC LIMIT 10""",
            values,
        )
        if top.empty:
            st.info("The selection only contains the United Kingdom.")
        else:
            amounts = top["net_revenue"].tolist()
            show(
                bars(
                    top["country"].tolist(), amounts, "Net revenue", [thousands(v) for v in amounts]
                )
            )


def customers_page() -> None:
    """Segments, retention and the list of customers to call."""
    st.title("Customers")
    st.caption(
        "Situation on 10 December 2011. Segments come from the last order date, the number of "
        "orders and the amount spent."
    )
    table = (
        query("""
        SELECT segment, count(*) AS customers, CAST(sum(net_revenue) AS DOUBLE) AS net_revenue,
               median(recency_days) AS days
        FROM customer_rfm GROUP BY segment""")
        .set_index("segment")
        .reindex(SEGMENT_ORDER)
    )
    left, right = st.columns(2)
    with left:
        st.subheader("Customers by segment")
        show(
            bars(
                SEGMENT_ORDER,
                table["customers"].tolist(),
                "Customers",
                [f"{v:,.0f}" for v in table["customers"]],
            )
        )
    with right:
        st.subheader("Net revenue since December 2009")
        show(
            bars(
                SEGMENT_ORDER,
                table["net_revenue"].tolist(),
                "Net revenue",
                [thousands(v) for v in table["net_revenue"]],
            )
        )

    st.subheader("Retention by month of first order")
    cohorts = query("SELECT * FROM v_cohort_retention WHERE months_since_first_order > 0")
    grid = cohorts.pivot(
        index="cohort_month", columns="months_since_first_order", values="retention"
    )
    figure = go.Figure(
        go.Heatmap(
            z=grid.to_numpy(),
            x=grid.columns,
            y=[month.strftime("%b %Y") for month in grid.index],
            colorscale=BLUES,
            zmin=0,
            zmax=0.45,
            xgap=2,
            ygap=2,
            colorbar={"tickformat": ".0%", "thickness": 12},
            hovertemplate="First order %{y}<br>%{x} months later: %{z:.1%}<extra></extra>",
        )
    )
    style(figure, 520)
    figure.update_yaxes(autorange="reversed", showgrid=False)
    figure.update_xaxes(title="Months since the first order", showgrid=False, dtick=1)
    show(figure)
    st.caption(
        "Share of customers who order again in that month. December 2009 is the start of the "
        "file, so its customers are not really new."
    )

    st.subheader("Customer list")
    segment = st.selectbox("Segment", SEGMENT_ORDER, index=SEGMENT_ORDER.index("At risk"))
    people = query(
        """
        SELECT customer, main_country, recency_days, orders,
               CAST(round(net_revenue) AS BIGINT) AS net_revenue, 100 * probability AS probability
        FROM customer_rfm
        JOIN dim_customer USING (customer_key)
        LEFT JOIN customer_probability USING (customer_key)
        WHERE customer_rfm.segment = ? ORDER BY net_revenue DESC""",
        (segment,),
    )
    st.dataframe(
        people,
        hide_index=True,
        width="stretch",
        height=320,
        column_config={
            "customer": "Customer",
            "main_country": "Country",
            "recency_days": "Days since last order",
            "orders": "Orders",
            "net_revenue": st.column_config.NumberColumn("Net revenue (£)", format="localized"),
            "probability": st.column_config.NumberColumn(
                "Chance to order in 90 days", format="%.0f%%"
            ),
        },
    )
    st.caption(
        "The chance to order serves to rank customers: its level depends on the season. "
        "No estimate when the last order is more than 270 days old."
    )


def forecast_page() -> None:
    """The next eight weeks, and how wrong such a forecast usually is."""
    st.title("Next eight weeks")
    weeks = query("SELECT * FROM forecast_weeks ORDER BY week_start")
    future = weeks[weeks["forecast"].notna()]
    columns = st.columns(3)
    columns[0].metric("Expected net revenue, 8 weeks", f"£{future['forecast'].sum():,.0f}")
    columns[1].metric("First week", f"£{future['forecast'].iloc[0]:,.0f}")
    columns[2].metric(
        "80% interval, first week",
        f"{thousands(future['low'].iloc[0])} to {thousands(future['high'].iloc[0])}",
    )
    known = weeks[weeks["actual"].notna()]
    figure = go.Figure()
    figure.add_scatter(
        x=known["week_start"],
        y=known["actual"],
        name="Actual",
        line={"color": BLUE, "width": 2},
        hovertemplate="Week of %{x|%d %b %Y}: £%{y:,.0f}<extra></extra>",
    )
    figure.add_scatter(
        x=future["week_start"],
        y=future["high"],
        mode="lines",
        line={"width": 0},
        showlegend=False,
        hoverinfo="skip",
    )
    figure.add_scatter(
        x=future["week_start"],
        y=future["low"],
        mode="lines",
        line={"width": 0},
        fill="tonexty",
        fillcolor="rgba(244,114,48,0.2)",
        name="80% interval",
        hoverinfo="skip",
    )
    figure.add_scatter(
        x=future["week_start"],
        y=future["forecast"],
        name="Forecast",
        mode="lines",
        line={"color": ORANGE, "width": 2.5},
        hovertemplate="Week of %{x|%d %b %Y}: £%{y:,.0f}<extra></extra>",
    )
    style(figure, 420)
    figure.update_yaxes(tickprefix="£", rangemode="tozero")
    show(figure)
    scores = query("""
        SELECT model, wape FROM forecast_scores WHERE period = 'test'""").set_index("model")["wape"]
    st.markdown(
        "The forecast is the net revenue of the same week last year. Three other methods were "
        "tested. The best one on the first test period did worse than this simple rule on the "
        "second one, so the simple rule was kept. Over the last 24 weeks, the average "
        f"error was {scores[BASELINE]:.0%} of weekly revenue."
    )
    st.dataframe(
        future[["week_start", "forecast", "low", "high"]].round(
            {"forecast": 0, "low": 0, "high": 0}
        ),
        hide_index=True,
        width="stretch",
        column_config={
            "week_start": st.column_config.DateColumn("Week starting", format="D MMM YYYY"),
            "forecast": st.column_config.NumberColumn("Forecast (£)", format="localized"),
            "low": st.column_config.NumberColumn("Low (£)", format="localized"),
            "high": st.column_config.NumberColumn("High (£)", format="localized"),
        },
    )


def quality_page() -> None:
    """From the total of the source file to the net revenue of the reports."""
    st.title("Data quality")
    st.markdown("Every line of the source file is either in the reports or in one step below.")
    steps = query("""
        SELECT label, CAST(lines AS BIGINT) AS lines, CAST(amount AS DOUBLE) AS amount
        FROM v_reconciliation ORDER BY step""")
    st.dataframe(
        steps,
        hide_index=True,
        width="stretch",
        height=35 * (len(steps) + 1) + 3,
        column_config={
            "label": st.column_config.TextColumn("Step", width="large"),
            "lines": st.column_config.NumberColumn("Lines", format="localized"),
            "amount": st.column_config.NumberColumn("Amount (£)", format="accounting"),
        },
    )
    share = kpi(connection().cursor())["unidentified_share"]
    st.markdown(
        f"**{share:.1%} of net revenue has no customer number.** It is counted in sales and left "
        "out of every customer figure."
    )


PAGES = {
    "Sales": sales_page,
    "Customers": customers_page,
    "Forecast": forecast_page,
    "Data quality": quality_page,
}


def main() -> None:
    """Menu and page."""
    st.set_page_config(page_title="Retail sales", layout="wide")
    if not WAREHOUSE.exists():
        st.error("The warehouse is missing. Run `python -m retail_bi run` first.")
        st.stop()
    st.sidebar.title("Retail sales")
    page = st.sidebar.radio("Page", list(PAGES))
    st.sidebar.caption(
        f"UK online gift retailer, public data (UCI). Last order: {date(2011, 12, 9):%d %B %Y}."
    )
    PAGES[page]()


main()
