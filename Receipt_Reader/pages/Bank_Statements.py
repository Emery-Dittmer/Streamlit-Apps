import streamlit as st

from statement_ui import render_statement_page

st.set_page_config(page_title="Bank Statements", page_icon="🏦", layout="wide")
st.title("🏦 Bank Statement Import")
st.caption(
    "Upload one or more statements (CSV, XLSX, or text-based PDF) in any format. "
    "Account/card numbers are masked, but the rest of the statement text is sent to Google's Gemini API."
)

render_statement_page("stmt")
