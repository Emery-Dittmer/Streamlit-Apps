"""Read pay stubs (PDF, CSV, XLSX, or a photo) into gross pay, net pay, taxes and deductions."""
import base64
import datetime
import io
import json
import re

import pandas as pd
from PIL import Image, ImageOps

from common import LLM_MODEL
from statements import file_to_text

IMAGE_TYPES = {"png", "jpg", "jpeg"}

# Buckets every pay stub line is sorted into. The first four are taxes; "deduction" is everything else.
TAX_KINDS = {
    "income_tax": "Income tax",
    "pension": "CPP / QPP / Social Security",
    "insurance": "EI / Medicare",
    "other_tax": "Other taxes",
}
KINDS = list(TAX_KINDS) + ["deduction"]

# Government ID and bank numbers are masked before anything is sent to the LLM
_SENSITIVE = re.compile(r"\b\d{3}[ -]\d{3}[ -]\d{3}\b|\b\d{3}-\d{2}-\d{4}\b|\b\d{9}\b|\b\d{12,19}\b")

SYSTEM = (
    "You extract data from pay stubs / pay slips / earnings statements of any format. "
    "Return a strict JSON object: {\"stubs\": [...]}, one entry per pay period shown. Each stub has: "
    "employer (string), pay_date (YYYY-MM-DD), period_start (YYYY-MM-DD or empty), period_end (YYYY-MM-DD or empty), "
    "currency (3-letter code if shown, else empty string), "
    "gross_pay (total earnings for THIS pay period, before anything is taken off), "
    "net_pay (take-home pay for THIS pay period), "
    "ytd_gross (year-to-date gross, or null), "
    "lines: a list of every tax and deduction taken off, each {name (as printed), amount (this period, positive number), "
    "ytd (year-to-date amount or null), kind}. "
    "kind is exactly one of: "
    "\"income_tax\" (federal, provincial, state or local income tax withheld), "
    "\"pension\" (CPP, QPP, Social Security / OASDI), "
    "\"insurance\" (EI, Medicare, state disability or unemployment insurance), "
    "\"other_tax\" (any other government levy), "
    "\"deduction\" (anything that is not a tax: benefits, retirement or RRSP/401k contributions, union dues, "
    "garnishments, employer pension plan, etc.). "
    "Use current-period amounts, never year-to-date, for gross_pay, net_pay and amount. "
    "Copy numbers exactly as printed, with no currency symbols or thousands separators. Do not invent lines. "
    "Employer-paid contributions that are not taken from the employee's pay are not deductions; skip them. "
    "If a value is unknown use null (numbers) or an empty string."
)


def redact(text: str) -> str:
    return _SENSITIVE.sub("[ID]", text)


def _image_data_url(data: bytes, max_side: int = 2000) -> str:
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    image.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def extract_stubs(client, name: str, data: bytes) -> list[dict]:
    """Ask the LLM to read every pay stub in the file."""
    ext = name.lower().rsplit(".", 1)[-1]
    today = f"Today is {datetime.date.today()}."
    if ext in IMAGE_TYPES:
        # A photo can't be redacted; the page warns about this
        user = [
            {"type": "text", "text": f"{today} Read the pay stub in this image."},
            {"type": "image_url", "image_url": {"url": _image_data_url(data)}},
        ]
    else:
        text = redact(file_to_text(name, data))
        if not text.strip():
            raise ValueError("no text found (scanned PDFs aren't supported; upload a photo or a text PDF instead)")
        user = f"{today}\n\n{text}"

    resp = client.chat.completions.create(
        model=LLM_MODEL,
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        temperature=0,
        response_format={"type": "json_object"},
    )
    return json.loads(resp.choices[0].message.content).get("stubs", [])


def _num(value) -> float | None:
    try:
        return float(re.sub(r"[^\d.\-]", "", str(value).replace(",", "")))
    except ValueError:
        return None


def clean_stubs(raw: list[dict], default_currency: str, known_currencies: set[str]) -> list[dict]:
    """Normalise each stub and total its lines by kind."""
    stubs = []
    for s in raw:
        if not isinstance(s, dict):
            continue
        gross = _num(s.get("gross_pay"))
        net = _num(s.get("net_pay"))
        if gross is None and net is None:
            continue
        by_kind = {kind: 0.0 for kind in KINDS}
        lines = []
        for line in s.get("lines") or []:
            if not isinstance(line, dict):
                continue
            amount = _num(line.get("amount"))
            if amount is None or amount == 0:
                continue
            kind = line.get("kind") if line.get("kind") in KINDS else "deduction"
            by_kind[kind] += abs(amount)
            lines.append({
                "Line": str(line.get("name", "")).strip(),
                "Type": TAX_KINDS.get(kind, "Deduction (not a tax)"),
                "This period": abs(amount),
                "Year to date": _num(line.get("ytd")),
            })
        pay_date = pd.to_datetime(s.get("pay_date"), errors="coerce")
        currency = str(s.get("currency", "")).upper()
        stubs.append({
            "employer": str(s.get("employer", "")).strip(),
            "pay_date": None if pd.isna(pay_date) else pay_date.date(),
            "period_start": str(s.get("period_start") or ""),
            "period_end": str(s.get("period_end") or ""),
            "currency": currency if currency in known_currencies else default_currency,
            "gross": gross or 0.0,
            "net": net or 0.0,
            "by_kind": by_kind,
            "lines": lines,
        })
    return stubs
