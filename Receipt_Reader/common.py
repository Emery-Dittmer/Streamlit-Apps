"""Shared configuration and helpers used by the receipt page and the bank statement page."""
import gspread
import streamlit as st
from openai import OpenAI

START_ROW = 18  # first row of the expense table in the sheet

COLUMN_ORDER = [
    "Expense date", "Effective month", "who",
    "amount", "what", "category", "Currency"
]

CURRENCY_OPTIONS = {
    "EUR - Euro": "EUR",
    "USD - US Dollar": "USD",
    "GBP - British Pound": "GBP",
    "CAD - Canadian Dollar": "CAD",
    "CHF - Swiss Franc": "CHF",
    "JPY - Japanese Yen": "JPY",
    "AUD - Australian Dollar": "AUD",
    "CNY - Chinese Yuan": "CNY"
}

CATEGORY_OPTIONS = [
    "🍽️ Meals", "🥫 Groceries", "✈️ Vacation Travel", "🛌 Vacation Accomodation",
    "🖇️ Office Supplies", "🧾 Miscellaneous",
]

PEOPLE = ["Julie", "Emery"]

MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
]


# Gemini is called through its OpenAI-compatible endpoint, so the openai SDK is all we need.
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
LLM_MODEL = st.secrets.get("LLM_MODEL", "gemini-2.5-flash")


def get_llm_client() -> OpenAI:
    api_key = st.secrets.get("GEMINI_API_KEY", None)
    if not api_key:
        st.error("GEMINI_API_KEY is missing. Add it to .streamlit/secrets.toml (or the Streamlit Cloud Secrets panel).")
        st.stop()
    return OpenAI(api_key=api_key, base_url=GEMINI_BASE_URL)


def get_sheet_config():
    """Google Sheets config lives in .streamlit/secrets.toml (see secrets.toml.example)."""
    return st.secrets.get("SHEET_URL", ""), int(st.secrets.get("SHEET_GID", 0))


def get_worksheet(sheet_url, sheet_gid):
    client_gs = gspread.service_account_from_dict(dict(st.secrets["gcp_service_account"]))
    spreadsheet = client_gs.open_by_url(sheet_url)
    return spreadsheet.get_worksheet_by_id(sheet_gid)


def next_available_row(worksheet, start_row=START_ROW):
    # Row after the last non-empty cell in column A (at or below start_row)
    column = worksheet.col_values(1)
    last_filled = start_row - 1
    for idx, value in enumerate(column, start=1):
        if idx >= start_row and value:
            last_filled = idx
    return last_filled + 1


def insert_expense_data(sheet_url, sheet_gid, data, order):
    worksheet = get_worksheet(sheet_url, sheet_gid)
    row = next_available_row(worksheet)
    row_data = [data.get(col, "") for col in order]
    worksheet.insert_row(row_data, row)
    return row


def insert_expense_rows(sheet_url, sheet_gid, rows, order):
    """Insert many expenses with one API call. Returns the first row number used."""
    worksheet = get_worksheet(sheet_url, sheet_gid)
    row = next_available_row(worksheet)
    worksheet.insert_rows([[data.get(col, "") for col in order] for data in rows], row)
    return row


def append_to_tab(sheet_url, tab_title, header, rows):
    """Append rows to a worksheet in the same spreadsheet, creating the tab (with a header) if needed."""
    client_gs = gspread.service_account_from_dict(dict(st.secrets["gcp_service_account"]))
    spreadsheet = client_gs.open_by_url(sheet_url)
    try:
        worksheet = spreadsheet.worksheet(tab_title)
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(title=tab_title, rows=200, cols=len(header))
        worksheet.append_row(header)
    worksheet.append_rows(rows, value_input_option="USER_ENTERED")


def read_tab(sheet_url, tab_title):
    """All rows of a worksheet tab, or [] if the tab doesn't exist yet."""
    client_gs = gspread.service_account_from_dict(dict(st.secrets["gcp_service_account"]))
    try:
        return client_gs.open_by_url(sheet_url).worksheet(tab_title).get_all_values()
    except gspread.WorksheetNotFound:
        return []


def existing_expense_keys(sheet_url, sheet_gid):
    """(date, amount) pairs already in the sheet, used to flag likely duplicate imports."""
    worksheet = get_worksheet(sheet_url, sheet_gid)
    keys = set()
    for row in worksheet.get_all_values()[START_ROW - 1:]:
        if len(row) > 3 and row[0]:
            try:
                keys.add((row[0].strip(), f"{float(row[3].replace(',', '')):.2f}"))
            except ValueError:
                continue
    return keys
