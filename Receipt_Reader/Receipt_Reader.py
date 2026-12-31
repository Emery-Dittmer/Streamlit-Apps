import streamlit as st
import base64
import io
from PIL import Image, ImageOps
import datetime
from zoneinfo import ZoneInfo
import json
import uuid
import hashlib

from common import (
    CATEGORY_OPTIONS, COLUMN_ORDER, CURRENCY_OPTIONS, MONTHS, PEOPLE,
    LLM_MODEL, get_llm_client, get_sheet_config, insert_expense_data,
)

# === CONFIGURATION ===
client = get_llm_client()
sheet_url, sheet_gid = get_sheet_config()
column_order = COLUMN_ORDER
currency_options = CURRENCY_OPTIONS

# === Gemini receipt interpreter ===
def image_to_data_url(image: Image.Image, max_side: int = 1600) -> str:
    """Downscale (to keep token cost low) and encode as a JPEG data URL."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def interpret_receipt_image(image: Image.Image) -> dict:
    """
    Sends the receipt image to a vision-capable Gemini model to extract structured data.
    Forces JSON output so we can parse reliably.
    """
    system = (
        "You extract structured data from receipts. "
        "Return a strict JSON object with keys: "
        "store_name (string), address (string), "
        "items (object mapping arbitrary keys to {name: string, price: string}), "
        "total (string or number), currency (string like 'USD','EUR','CAD'). "
        "Do NOT invent items or totals; if unknown, use an empty string or empty object. "
        "Do NOT wrap the JSON in markdown fences."
    )

    user = (
        "Read the receipt in the image and extract fields. "
        "If multiple numeric totals appear, set 'total' to the final amount charged. "
        "Keep prices as strings or plain numbers without currency symbols."
    )

    try:
        resp = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": [
                    {"type": "text", "text": user},
                    {"type": "image_url", "image_url": {"url": image_to_data_url(image)}},
                ]},
            ],
            temperature=0.2,
            # Force valid JSON
            response_format={"type": "json_object"}
        )
        content = resp.choices[0].message.content
        return json.loads(content)
    except Exception as e:
        # Bubble up a safe default so the UI doesn't crash
        st.error(f"❌ Gemini API error: {e}")
        return {"store_name": "", "address": "", "items": {}, "total": "", "currency": ""}

def validate_submission_data(submission_data, match_amount: int):
    # Check if all required fields are filled
    missing_fields = [field for field, value in submission_data.items() if not value]
    if missing_fields:
        for field in missing_fields:
            st.error(f"❌ Please fill in '{field}'")
        return False

    # Ensure itemised total matches provided total if itemisation is shown
    if match_amount != 1:
        st.error("❌ Amounts do not match! Please ensure itemisation total equals the provided total.")
        return False

    return True

# ------------------------------
# Streamlit App
# ------------------------------
st.set_page_config(page_title="Receipt Parser", page_icon="📸", layout="centered")
st.title("📸 Receipt Parser and Logger")

input_method = st.radio("Provide the receipt via", ["Upload a file", "Use camera", "Manual Entry"])
uploaded_file = captured_image = None

if input_method != "Manual Entry":
    with st.expander("📂 File Upload", expanded=True):
        if input_method == "Upload a file":
            uploaded_file = st.file_uploader("Upload receipt image", type=["png", "jpg", "jpeg"])
        elif input_method == "Use camera":
            captured_image = st.camera_input("Take a picture")

        if uploaded_file or captured_image:
            image_file = uploaded_file if uploaded_file else captured_image
            image = Image.open(image_file)
            st.image(image, caption="Receipt", width="stretch")

            # Extract once per distinct file to avoid re-billing
            file_sig = hashlib.md5(image_file.getvalue()).hexdigest()
            if st.session_state.get("file_sig") != file_sig:
                with st.spinner("🧠 Reading receipt with Gemini..."):
                    extracted = interpret_receipt_image(image)

                st.session_state["file_sig"] = file_sig
                st.session_state["data"] = extracted if isinstance(extracted, dict) else {"items": {}, "total": 0.0}
                st.session_state["model_output"] = json.dumps(st.session_state["data"], indent=2)
                st.session_state["items"] = []  # re-populate from the new receipt

            st.success("✅ Receipt data extracted successfully!")
else:
    # Manual entry: drop anything left over from a previous receipt
    for key in ("file_sig", "data", "model_output"):
        st.session_state.pop(key, None)

# === Shared Fields ===
with st.expander("🧾 Receipt Details", expanded=True):
    selected_person = st.pills(
        "Who paid?",
        options=PEOPLE + ["➕ Other"],
        help="Choose the person who made the purchase",
        selection_mode="single"
    )
    if selected_person == "➕ Other":
        selected_person = st.text_input("Enter custom name")

    category_options = st.pills(
        "Category",
        options=CATEGORY_OPTIONS + ["➕ Other"],
        help="Select or enter a category",
        selection_mode="single"
    )
    category = st.text_input("Enter custom category") if category_options == "➕ Other" else category_options

    # Prefer extracted total/currency if present
    extracted_total = 0.0
    extracted_currency = ""
    if isinstance(st.session_state.get("data"), dict):
        try:
            extracted_total = float(str(st.session_state["data"].get("total", 0) or 0).replace(",", ""))
        except ValueError:
            extracted_total = 0.0
        extracted_currency = st.session_state["data"].get("currency", "")

    total = st.number_input("Total Amount", value=float(extracted_total), format="%.2f")

    today = datetime.datetime.now(ZoneInfo("America/Toronto")).date()
    purchase_date = st.date_input("Date of Purchase", today)

    col1, col2 = st.columns([2, 1])
    with col1:
        selected_month = st.selectbox("Effective Month", MONTHS, index=today.month - 1)
    with col2:
        selected_year = st.selectbox("Effective Year", list(range(today.year - 5, today.year + 6)), index=5)
    effective_month = f"{selected_month} {selected_year}"

    default_currency_key = next((k for k, v in currency_options.items() if v == extracted_currency), "CAD - Canadian Dollar")
    selected_currency_label = st.pills(
        "Currency",
        options=list(currency_options.keys()),
        default=default_currency_key,
        help="Choose the currency of the purchase",
        selection_mode="single"
    ) or default_currency_key
    selected_currency = currency_options[selected_currency_label]

# === Itemisation ===
if "show_itemisation" not in st.session_state:
    st.session_state["show_itemisation"] = False
if "items" not in st.session_state:
    st.session_state["items"] = []

st.markdown("---")

col1, col2 , col3 = st.columns(3)
with col1:
    if st.button("➕ Add Itemisation"):
        st.session_state["show_itemisation"] = True
with col2:
    if st.button("🗑️ Remove Itemisation"):
        st.session_state["show_itemisation"] = False
        st.session_state["items"] = []

match_amount = 1  # default

if st.session_state["show_itemisation"]:
    with st.expander("🛒 Itemised Purchases", expanded=True):
        extracted_items = {}
        if isinstance(st.session_state.get("data"), dict):
            extracted_items = st.session_state["data"].get("items", {}) or {}

        def safe_float(value):
            try:
                return float("".join(c for c in str(value) if c.isdigit() or c == "." or c == "-"))
            except ValueError:
                return 0.0

        def new_item(name, price):
            return {"id": uuid.uuid4().hex, "name": name, "price": price}

        # only populate once
        if not st.session_state["items"]:
            if isinstance(extracted_items, dict) and len(extracted_items) > 0:
                try:
                    st.session_state["items"] = [
                        new_item(
                            (item.get("name") if isinstance(item, dict) else str(item)) or "",
                            safe_float(item.get("price") if isinstance(item, dict) else 0.0),
                        )
                        for item in extracted_items.values()
                    ]
                except Exception as e:
                    st.warning(f"⚠️ Could not parse extracted items: {e}")
                    st.session_state["items"] = [new_item("Item 1", 0.0)]
            else:
                st.session_state["items"] = [new_item("Item 1", 0.0)]

        # Add / Remove buttons
        c1, c2, c3 = st.columns([1, 1, 1])
        with c1:
            if st.button("➕ Add Item"):
                st.session_state["items"].append(new_item("", 0.0))
        with c2:
            if st.button("➖ Remove Last Item") and st.session_state["items"]:
                st.session_state["items"].pop()

        # Editable Inputs with delete buttons
        itemised_total = 0.0
        new_items = []

        any_deleted = False
        for i, item in enumerate(st.session_state["items"]):
            c1, c2, c3 = st.columns([3, 1, 0.5], vertical_alignment="bottom")
            new_name = c1.text_input(f"Item {i+1}", value=item["name"], key=f"item_{item['id']}")
            new_price = c2.number_input("Price", value=float(item["price"]), key=f"price_{item['id']}",
                                        format="%.2f", label_visibility="collapsed")
            if c3.button("🗑️", key=f"delete_{item['id']}"):
                any_deleted = True
            else:
                new_items.append({"id": item["id"], "name": new_name, "price": new_price})
                itemised_total += new_price

        # Update after deletes
        st.session_state["items"] = new_items
        if any_deleted:
            st.rerun()

        # Total check
        if abs(itemised_total - float(total)) > 0.005:
            st.error(f"❌ The itemisation total ({itemised_total:.2f}) does not match the provided total ({float(total):.2f}).")
            match_amount = 0
        else:
            st.success(f"✅ The itemisation total matches the provided total: {itemised_total:.2f}")
            match_amount = 1

# === Submission ===
st.markdown("---")
if st.button("✅ Submit"):
    what_text = ", ".join([f"{it['name']} ({it['price']:.2f})" for it in st.session_state.get("items", [])]) if st.session_state.get("show_itemisation", False) else ""
    expense_data = {
        "Expense date": str(purchase_date),
        "Effective month": effective_month,
        "who": selected_person,
        "amount": str(total),
        "what": what_text,
        "category": category,
        "Currency": selected_currency
    }

    submission_data = {
        "person": selected_person,
        "category": category,
        "total": total,
        "purchase_date": str(purchase_date),
        "effective_date": str(effective_month),
    }
    if st.session_state.get("show_itemisation", False):
        submission_data["items"] = {it["name"]: it["price"] for it in st.session_state["items"]}

    if validate_submission_data(submission_data, match_amount):
        with st.spinner("📤 Uploading to Google Sheets..."):
            try:
                row_num = insert_expense_data(sheet_url, sheet_gid, expense_data, column_order)
                st.success(f"✅ Uploaded to Google Sheets at row {row_num}.")
            except Exception as e:
                st.error(f"❌ Error uploading to Google Sheets: {e}")
        st.json(submission_data)
    else:
        st.warning("Please fill in all required fields and ensure itemisation matches")
