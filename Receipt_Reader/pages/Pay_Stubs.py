import hashlib

import pandas as pd
import streamlit as st

from common import (
    CURRENCY_OPTIONS, PEOPLE, append_to_tab, get_llm_client, get_sheet_config, read_tab,
)
from paystubs import IMAGE_TYPES, TAX_KINDS, clean_stubs, extract_stubs

TAB_TITLE = "Pay Stubs"
HEADER = [
    "Pay date", "Period start", "Period end", "Person", "Employer", "Currency", "Gross pay",
    "Income tax", "CPP / Social Security", "EI / Medicare", "Other taxes", "Total taxes",
    "Other deductions", "Net pay", "Tax rate",
]
TAX_COLS = ["Income tax", "CPP / Social Security", "EI / Medicare", "Other taxes"]
MONEY_COLS = ["Gross pay"] + TAX_COLS + ["Other deductions", "Net pay"]

def _stub_key(pay_date, currency, gross, net):
    """Identify a stub by date, currency and amounts, whether the values came from us or from the sheet."""
    def money(v):
        return f"{float(str(v).replace(',', '')):.2f}"
    return (str(pay_date).strip(), currency, money(gross), money(net))


st.set_page_config(page_title="Pay Stubs", page_icon="💵", layout="wide")
st.title("💵 Pay Stub Analyzer")
st.caption(
    "Upload pay stubs (PDF, CSV, XLSX, or a photo) to see what you earned and what went to taxes. "
    "SIN/SSN and account numbers are masked in text files, but a photo can't be masked, so the whole image "
    "is sent to Google's Gemini API."
)

client = get_llm_client()
sheet_url, sheet_gid = get_sheet_config()
currency_codes = list(CURRENCY_OPTIONS.values())

if flash := st.session_state.pop("pay_flash", None):
    st.success(flash)

col1, col2 = st.columns(2)
with col1:
    person = st.pills("Whose pay stub?", options=PEOPLE + ["➕ Other"], selection_mode="single", key="pay_who")
    if person == "➕ Other":
        person = st.text_input("Enter custom name", key="pay_who_custom")
with col2:
    default_currency = st.selectbox("Default currency (when the stub doesn't say)", currency_codes,
                                    index=currency_codes.index("CAD"), key="pay_currency")

files = st.file_uploader("Pay stubs", type=["pdf", "csv", "xlsx"] + sorted(IMAGE_TYPES),
                         accept_multiple_files=True, key="pay_files")
if not files:
    st.session_state.pop("pay_sig", None)
    st.stop()

# === Extract (cached per file, so changing settings never re-bills) ===
raw_cache = st.session_state.setdefault("pay_raw", {})
for f in files:
    file_hash = hashlib.md5(f.getvalue()).hexdigest()
    if file_hash in raw_cache:
        continue
    with st.spinner(f"🧠 Reading {f.name}..."):
        try:
            raw_cache[file_hash] = extract_stubs(client, f.name, f.getvalue())
        except Exception as e:
            st.error(f"❌ Could not read {f.name}: {e}")

file_hashes = [hashlib.md5(f.getvalue()).hexdigest() for f in files]
raw = [s for h in file_hashes for s in raw_cache.get(h, [])]
sig = (tuple(file_hashes), default_currency)

if st.session_state.get("pay_sig") != sig:
    stubs = clean_stubs(raw, default_currency, set(currency_codes))
    rows = []
    for s in stubs:
        k = s["by_kind"]
        rows.append({
            "Save": s["pay_date"] is not None,
            "Pay date": s["pay_date"],
            "Period start": s["period_start"],
            "Period end": s["period_end"],
            "Employer": s["employer"],
            "Currency": s["currency"],
            "Gross pay": s["gross"],
            "Income tax": k["income_tax"],
            "CPP / Social Security": k["pension"],
            "EI / Medicare": k["insurance"],
            "Other taxes": k["other_tax"],
            "Other deductions": k["deduction"],
            "Net pay": s["net"],
        })
    st.session_state["pay_lines"] = [s["lines"] for s in stubs]
    st.session_state["pay_df"] = pd.DataFrame(rows)
    st.session_state["pay_sig"] = sig
    st.session_state.pop("pay_editor", None)

df = st.session_state["pay_df"]
if df.empty:
    st.info("No pay stubs were found in these files.")
    st.stop()

st.markdown("Check the numbers below against your stub and fix anything that was misread before saving.")

edited = st.data_editor(
    df,
    key="pay_editor",
    hide_index=True,
    width="stretch",
    column_config={
        "Save": st.column_config.CheckboxColumn(width="small"),
        "Pay date": st.column_config.DateColumn(format="YYYY-MM-DD", required=False),
        "Currency": st.column_config.SelectboxColumn(options=currency_codes, required=True),
        **{c: st.column_config.NumberColumn(format="%.2f", min_value=0.0) for c in MONEY_COLS},
    },
)

edited = edited.copy()
edited[MONEY_COLS] = edited[MONEY_COLS].fillna(0.0)
edited["Total taxes"] = edited[TAX_COLS].sum(axis=1)
edited["Unexplained"] = (edited["Gross pay"] - edited["Total taxes"] - edited["Other deductions"]
                         - edited["Net pay"]).round(2)

# === Summary ===
st.subheader("Summary")
chosen = edited[edited["Save"]]
if chosen.empty:
    st.info("Tick at least one stub to see its totals.")
else:
    for currency, grp in chosen.groupby("Currency"):
        gross, taxes, net = grp["Gross pay"].sum(), grp["Total taxes"].sum(), grp["Net pay"].sum()
        c1, c2, c3, c4 = st.columns(4)
        c1.metric(f"Gross pay ({currency})", f"{gross:,.2f}")
        c2.metric("Total taxes", f"{taxes:,.2f}")
        c3.metric("Net pay", f"{net:,.2f}")
        c4.metric("Tax rate", f"{taxes / gross:.1%}" if gross else "n/a")
        breakdown = pd.DataFrame({
            "Tax": TAX_COLS,
            "Paid": [grp[c].sum() for c in TAX_COLS],
            "% of gross": [grp[c].sum() / gross if gross else 0.0 for c in TAX_COLS],
        })
        st.dataframe(
            breakdown, hide_index=True, width="stretch",
            column_config={
                "Paid": st.column_config.NumberColumn(format="%.2f"),
                "% of gross": st.column_config.NumberColumn(format="percent"),
            },
        )

    for _, r in chosen[chosen["Unexplained"].abs() > 0.05].iterrows():
        st.warning(
            f"⚠️ {r['Pay date']}: gross − taxes − deductions − net is off by {r['Unexplained']:,.2f}. "
            "A tax or deduction may have been missed or misread."
        )

with st.expander("🔍 Every tax and deduction line, as read from each stub"):
    for i, lines in enumerate(st.session_state["pay_lines"]):
        label = f"{df.iloc[i]['Pay date']} · {df.iloc[i]['Employer'] or 'Unknown employer'}"
        st.markdown(f"**{label}**")
        st.dataframe(
            pd.DataFrame(lines, columns=["Line", "Type", "This period", "Year to date"]),
            hide_index=True, width="stretch",
            column_config={
                "This period": st.column_config.NumberColumn(format="%.2f"),
                "Year to date": st.column_config.NumberColumn(format="%.2f"),
            },
        )

# === Save ===
st.markdown("---")
st.caption(f"Saving adds one row per stub to a “{TAB_TITLE}” tab in your Google Sheet (created if missing).")
if st.button("💾 Save selected to Google Sheets"):
    problems = []
    if not person:
        problems.append("Please choose whose pay stub this is.")
    if chosen.empty:
        problems.append("No stubs are selected.")
    if chosen["Pay date"].isna().any():
        problems.append("Some selected stubs have no pay date.")
    if not sheet_url:
        problems.append("SHEET_URL is not set in secrets.")
    for p in problems:
        st.error(f"❌ {p}")

    if not problems:
        existing = {_stub_key(r[0], r[5], r[6], r[13]) for r in read_tab(sheet_url, TAB_TITLE)[1:] if len(r) > 13}
        out, dupes = [], 0
        for _, r in chosen.iterrows():
            rate = r["Total taxes"] / r["Gross pay"] if r["Gross pay"] else 0.0
            row = [
                str(r["Pay date"]), r["Period start"], r["Period end"], person, r["Employer"], r["Currency"],
                round(r["Gross pay"], 2), round(r["Income tax"], 2), round(r["CPP / Social Security"], 2),
                round(r["EI / Medicare"], 2), round(r["Other taxes"], 2), round(r["Total taxes"], 2),
                round(r["Other deductions"], 2), round(r["Net pay"], 2), round(rate, 4),
            ]
            if _stub_key(row[0], row[5], row[6], row[13]) in existing:
                dupes += 1
                continue
            out.append(row)
        if not out:
            st.warning("⚠️ Those stubs are already in the sheet, so nothing was added.")
        else:
            with st.spinner("📤 Uploading to Google Sheets..."):
                try:
                    append_to_tab(sheet_url, TAB_TITLE, HEADER, out)
                except Exception as e:
                    st.error(f"❌ Error uploading to Google Sheets: {e}")
                else:
                    note = f" Skipped {dupes} already in the sheet." if dupes else ""
                    st.session_state["pay_flash"] = f"✅ Saved {len(out)} pay stub(s) to the “{TAB_TITLE}” tab.{note}"
                    st.rerun()
