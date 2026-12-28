"""Clean Streamlit entrypoint for ETF IBKR Trader."""

from __future__ import annotations

import streamlit as st

from views import backtest_view, execution, overview, portfolio_view, research, scanner, settings_view

st.set_page_config(
    page_title="ETF IBKR Trader",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

PAGES = {
    "Macro Overview": overview.render,
    "ETF Scanner": scanner.render,
    "ETF Research": research.render,
    "Order Desk": execution.render,
    "Portfolio & Journal": portfolio_view.render,
    "Backtest Lab": backtest_view.render,
    "Settings": settings_view.render,
}


def main() -> None:
    hint = st.session_state.pop("_nav_hint", None)
    if hint in PAGES:
        st.session_state["_active_page"] = hint

    page_names = list(PAGES.keys())
    cur = st.session_state.get("_active_page", page_names[0])
    if cur not in page_names:
        cur = page_names[0]

    with st.sidebar:
        st.markdown("## 📊 ETF IBKR Trader")
        st.caption("All-Category ETF Swing Engine")
        selected = st.radio("Workspace", page_names, index=page_names.index(cur))
        st.session_state["_active_page"] = selected

    PAGES[selected]()


if __name__ == "__main__":
    main()
