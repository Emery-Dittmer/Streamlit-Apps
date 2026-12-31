"""Shared Streamlit UI for the bank statement and credit card statement import pages."""
import datetime
import hashlib

import pandas as pd
import streamlit as st

from common import (
    CATEGORY_OPTIONS, COLUMN_ORDER, CURRENCY_OPTIONS, MONTHS, PEOPLE,
    existing_expense_keys, get_llm_client, get_sheet_config, insert_expense_rows,
)
from statements import clean_transactions, extract_transactions, file_to_text


def render_statement_page(prefix: str, card: bool = False):
    """Render the import flow. `prefix` namespaces session state so the pages don't share caches."""
    k = lambda name: f"{prefix}_{name}"

    client = get_llm_client()
    sheet_url, sheet_gid = get_sheet_config()
    currency_codes = list(CURRENCY_OPTIONS.values())
    this_year = datetime.date.today().year
    month_options = [f"{m} {y}" for y in range(this_year - 5, this_year + 6) for m in MONTHS]

    if flash := st.session_state.pop(k("flash"), None):
        st.success(flash)

    # === Settings applied to the whole import ===
    col1, col2 = st.columns(2)
    with col1:
        who = st.pills("Who paid?", options=PEOPLE + ["➕ Other"], selection_mode="single", key=k("who"))
        if who == "➕ Other":
            who = st.text_input("Enter custom name", key=k("who_custom"))
    with col2:
        default_currency = st.selectbox("Default currency (when the statement doesn't say)", currency_codes,
                                        index=currency_codes.index("CAD"), key=k("currency"))

    files = st.file_uploader("Statements", type=["csv", "xlsx", "pdf"], accept_multiple_files=True,
                             key=k("files"))

    if not files:
        st.session_state.pop(k("sig"), None)
        st.stop()

    # === Extract (LLM calls are cached per file, so changing settings never re-bills) ===
    raw_cache = st.session_state.setdefault(k("raw"), {})
    for f in files:
        file_hash = hashlib.md5(f.getvalue()).hexdigest()
        if file_hash in raw_cache:
            continue
        with st.spinner(f"🧠 Reading {f.name}..."):
            try:
                text = file_to_text(f.name, f.getvalue())
                if not text.strip():
                    st.error(f"❌ No text found in {f.name}. Scanned PDFs aren't supported; export a CSV instead.")
                    continue
                raw_cache[file_hash] = extract_transactions(client, text, card=card)
            except Exception as e:
                st.error(f"❌ Could not read {f.name}: {e}")

    file_hashes = [hashlib.md5(f.getvalue()).hexdigest() for f in files]
    raw = [t for h in file_hashes for t in raw_cache.get(h, [])]
    sig = (tuple(file_hashes), default_currency)

    if st.session_state.get(k("sig")) != sig:
        transactions = clean_transactions(raw, default_currency, set(currency_codes))
        try:
            known = existing_expense_keys(sheet_url, sheet_gid)
        except Exception as e:
            known = set()
            st.warning(f"⚠️ Couldn't check the sheet for duplicates: {e}")

        rows = []
        for t in transactions:
            date_str = str(t["date"]) if t["date"] else ""
            duplicate = (date_str, f"{t['amount']:.2f}") in known
            rows.append({
                "Import": not duplicate and t["date"] is not None,
                "Date": t["date"],
                "Description": t["description"],
                "Amount": t["amount"],
                "Currency": t["currency"],
                "Category": t["category"],
                "Effective month": f"{MONTHS[t['date'].month - 1]} {t['date'].year}" if t["date"] else None,
                "Already in sheet?": duplicate,
            })
        st.session_state[k("df")] = pd.DataFrame(rows, columns=[
            "Import", "Date", "Description", "Amount", "Currency", "Category", "Effective month", "Already in sheet?"
        ])
        st.session_state[k("sig")] = sig
        st.session_state.pop(k("editor"), None)

    df = st.session_state[k("df")]
    if df.empty:
        st.info("No expenses were found in these files.")
        st.stop()

    skipped = "Payments, credits and refunds" if card else "Credits, refunds and card payments"
    st.markdown(
        f"Found **{len(df)}** expenses. Rows already in the sheet (same date and amount) are unticked. "
        f"{skipped} are skipped. Edit anything before importing."
    )

    edited = st.data_editor(
        df,
        key=k("editor"),
        hide_index=True,
        width="stretch",
        disabled=["Already in sheet?"],
        column_config={
            "Import": st.column_config.CheckboxColumn(width="small"),
            "Date": st.column_config.DateColumn(format="YYYY-MM-DD", required=False),
            "Amount": st.column_config.NumberColumn(format="%.2f", min_value=0.0),
            "Currency": st.column_config.SelectboxColumn(options=currency_codes, required=True),
            "Category": st.column_config.SelectboxColumn(options=CATEGORY_OPTIONS, required=True),
            "Effective month": st.column_config.SelectboxColumn(options=month_options),
            "Already in sheet?": st.column_config.CheckboxColumn(width="small"),
        },
    )

    selected = edited[edited["Import"]]
    totals = selected.groupby("Currency")["Amount"].sum()
    st.markdown(
        f"**{len(selected)}** selected"
        + (" · " + " · ".join(f"{cur} {amt:,.2f}" for cur, amt in totals.items()) if len(selected) else "")
    )

    if st.button("✅ Import selected", key=k("import")):
        problems = []
        if not who:
            problems.append("Please choose who paid.")
        if selected.empty:
            problems.append("No rows are selected.")
        if selected["Date"].isna().any():
            problems.append("Some selected rows have no date.")
        if selected["Effective month"].isna().any():
            problems.append("Some selected rows have no effective month.")
        if (selected["Amount"].fillna(0) <= 0).any():
            problems.append("Some selected rows have no amount.")
        for p in problems:
            st.error(f"❌ {p}")

        if not problems:
            rows = [{
                "Expense date": str(r["Date"]),
                "Effective month": r["Effective month"],
                "who": who,
                "amount": f"{r['Amount']:.2f}",
                "what": r["Description"],
                "category": r["Category"],
                "Currency": r["Currency"],
            } for _, r in selected.iterrows()]
            with st.spinner("📤 Uploading to Google Sheets..."):
                try:
                    first_row = insert_expense_rows(sheet_url, sheet_gid, rows, COLUMN_ORDER)
                except Exception as e:
                    st.error(f"❌ Error uploading to Google Sheets: {e}")
                else:
                    st.session_state[k("flash")] = (
                        f"✅ Imported {len(rows)} expenses to Google Sheets starting at row {first_row}."
                    )
                    st.session_state.pop(k("sig"), None)  # rebuild so imported rows show as duplicates
                    st.rerun()
