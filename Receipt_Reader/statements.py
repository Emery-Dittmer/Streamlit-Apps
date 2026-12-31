"""Turn bank statement files (CSV, XLSX, text-based PDF) into a list of expense transactions."""
import datetime
import io
import json
import re

import pandas as pd

from common import CATEGORY_OPTIONS, LLM_MODEL

CHUNK_LINES = 70  # statement lines per LLM call, keeps each reply well under the output limit

# Long digit runs (account / card numbers) are masked before anything is sent to the LLM
_ACCOUNT_NUMBER = re.compile(r"\b\d{12,19}\b|\b(?:\d{4}[ -]){3}\d{2,4}\b")


def file_to_text(name: str, data: bytes) -> str:
    ext = name.lower().rsplit(".", 1)[-1]
    if ext == "pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    if ext == "xlsx":
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=str)
        return "\n".join(df.dropna(how="all").to_csv(index=False, header=False) for df in sheets.values())
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return ""


def redact(text: str) -> str:
    return _ACCOUNT_NUMBER.sub("[ACCOUNT]", text)


def chunk_text(text: str, size: int = CHUNK_LINES) -> list[str]:
    lines = [line for line in text.splitlines() if line.strip()]
    header = "\n".join(lines[:4])
    chunks = []
    for start in range(0, len(lines), size):
        body = "\n".join(lines[start:start + size])
        if start:
            body = f"(Statement header, for column context only; do not extract from it)\n{header}\n\n(Lines to extract from)\n{body}"
        chunks.append(body)
    return chunks


def _to_amount(value) -> float | None:
    try:
        return abs(float(re.sub(r"[^\d.\-]", "", str(value).replace(",", ""))))
    except ValueError:
        return None


CARD_RULES = (
    "This is a CREDIT CARD statement: purchases and fees are charges (often shown as positive numbers), "
    "while payments, refunds and credits reduce the balance (often shown as negative numbers or with CR). "
    "Many statements list both a transaction date and a posting date; always use the TRANSACTION date "
    "(when the purchase was made), not the posting date. Dates often omit the year (e.g. 'Mar 14'); take the "
    "year from the statement period, and if the period spans New Year, December transactions belong to the "
    "earlier year. For foreign-currency purchases, use the amount charged in the card's billing currency, "
    "not the original foreign amount, and set currency to the billing currency. Treat interest charges, annual "
    "fees and foreign-transaction fees as expenses. Treat 'payment - thank you' style lines as transfers. "
)


def extract_transactions(client, text: str, card: bool = False) -> list[dict]:
    """Ask the LLM for every money-out transaction in the statement text."""
    system = (CARD_RULES if card else "") + (
        "You extract transactions from bank or credit card statements of any format or language. "
        "Return a strict JSON object: {\"transactions\": [...]}. Each transaction has: "
        "date (YYYY-MM-DD; infer a missing year from the statement period, else use the current year), "
        "description (merchant / payee, short and clean), "
        "amount (positive number, no currency symbols or thousands separators), "
        "currency (3-letter code if shown, else empty string), "
        "type (\"expense\" for purchases, fees and money spent; \"income\" for deposits, refunds and "
        "credits; \"transfer\" for card payments and moves between the person's own accounts), "
        "category (exactly one of: " + ", ".join(CATEGORY_OPTIONS) + "). "
        "Copy amounts exactly as printed. Do not invent, merge or skip transactions. "
        "Ignore balances, totals, headers and footers. If there are no transactions, return an empty list."
    )
    results = []
    for chunk in chunk_text(redact(text)):
        resp = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": f"Today is {datetime.date.today()}.\n\n{chunk}"},
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )
        results.extend(json.loads(resp.choices[0].message.content).get("transactions", []))
    return results


def clean_transactions(raw: list[dict], default_currency: str, known_currencies: set[str]) -> list[dict]:
    """Keep valid expenses only and normalise their fields."""
    cleaned = []
    for t in raw:
        if not isinstance(t, dict) or t.get("type") != "expense":
            continue
        amount = _to_amount(t.get("amount"))
        date = pd.to_datetime(t.get("date"), errors="coerce")
        if not amount:
            continue
        currency = str(t.get("currency", "")).upper()
        category = t.get("category")
        cleaned.append({
            "date": None if pd.isna(date) else date.date(),
            "description": str(t.get("description", "")).strip(),
            "amount": amount,
            "currency": currency if currency in known_currencies else default_currency,
            "category": category if category in CATEGORY_OPTIONS else "🧾 Miscellaneous",
        })
    return cleaned
