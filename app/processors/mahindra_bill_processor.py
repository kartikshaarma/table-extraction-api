# processors/mahindra_bill_processor_.py
"""
Mahindra bill processor.

Exposes:
    def process(tables: list) -> list

Return: a list (single element) containing a dict with keys:
    - document_type: "bill"
    - manufacturer: "Mahindra"
    - raw_text: str (joined cell texts)
    - header: normalized header metadata (dealer_gstin, dealer_name, dealer_address,
              customer_gstin, customer_name, sold_date, ro_no, ro_date,
              gst_invoice_no, gst_invoice_date)
    - rows: list of row dicts (preserves original_columns, row_index, part_no, description,
            quantity, unit_rate, amount, parsing_confidence)
    - summary: dict (subtotal, taxes list, round_off, grand_total, amount_in_words)
    - warnings: list of strings
Notes:
    This implementation uses heuristics and fallback line-based reconstruction if needed.
"""
from datetime import datetime
import re

# ----------------------------
# Helpers
# ----------------------------
def _join_all_text(tables):
    parts = []
    for table in tables:
        for row in table:
            for k, v in row.items():
                if v:
                    parts.append(str(v))
    return "\n".join(parts)

def _clean_num_token(s):
    """
    Remove currency symbols and thousands separators.
    Accepts Indian grouping where ambiguous: simply remove all commas then parse.
    Returns float or None.
    """
    if s is None:
        return None
    s = str(s).strip()
    if s == "":
        return None
    # Remove currency symbols and non-numeric trailing pieces
    s = s.replace("₹", "").replace("Rs.", "").replace("Rs", "")
    # Remove non-numeric except . and - and comma
    s = re.sub(r"[^\d,.\-]", "", s)
    # Remove all commas (handles Indian grouping as well)
    s = s.replace(",", "")
    # if empty now
    if s == "" or s == "-" or s == ".":
        return None
    try:
        return float(s)
    except Exception:
        # try to extract first numeric token
        m = re.search(r"-?\d+(\.\d+)?", s)
        if m:
            try:
                return float(m.group(0))
            except Exception:
                return None
    return None

# date parsing — try multiple formats, returns either date or datetime ISO
_DATE_FORMATS = [
    "%d-%b-%y %H:%M:%S",
    "%d-%b-%Y %H:%M:%S",
    "%d-%b-%y",
    "%d-%b-%Y",
    "%d/%m/%Y",
    "%d/%m/%y",
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d-%m-%y",
    "%d %b %Y %H:%M:%S",
    "%d.%m.%Y",
]

def _parse_date(s):
    if not s:
        return None
    s = str(s).strip()
    # Normalize common separators
    s = s.replace("/", "-").replace(".", "-")
    # Try removing trailing unwanted tokens
    s = re.sub(r"[^0-9A-Za-z :\-T]", "", s)
    # Try direct ISO parse
    try:
        # If already in ISO-ish with T
        if "T" in s and ":" in s:
            # attempt parse
            dt = datetime.fromisoformat(s)
            return dt.isoformat()
    except Exception:
        pass
    # Try known formats
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            if fmt.endswith("%H:%M:%S") or (" " in s and ":" in s):
                return dt.isoformat()
            else:
                return dt.strftime("%Y-%m-%d")
        except Exception:
            continue
    # Try to extract dd-mmm-yy pattern like 11-JUL-25 14:19:39
    m = re.search(r"(\d{1,2}-[A-Za-z]{3}-\d{2,4})(?:\s+(\d{1,2}:\d{2}:\d{2}))?", s)
    if m:
        date_part = m.group(1)
        time_part = m.group(2)
        for fmt in ("%d-%b-%y", "%d-%b-%Y"):
            try:
                dt = datetime.strptime(date_part, fmt)
                if time_part:
                    tm = datetime.strptime(time_part, "%H:%M:%S").time()
                    dt = datetime.combine(dt.date(), tm)
                    return dt.isoformat()
                else:
                    return dt.strftime("%Y-%m-%d")
            except Exception:
                continue
    return None

def _is_header_like(k, v):
    if not v:
        return False
    v_lower = str(v).lower()
    return any(tok in v_lower for tok in ("dealer", "gstin", "invoice", "invoice no", "gst inv", "ro no", "ro date", "sold date", "customer", "bill to", "bill"))

# ----------------------------
# Core processor
# ----------------------------
def process(tables):
    """
    tables: list of tables (each table is list of dicts mapping column index -> cell text)
    returns list with one dict per document (single doc)
    """
    warnings = []
    raw_text = _join_all_text(tables)

    # Combine all rows preserving order and page-breaks
    all_rows = []
    for t in tables:
        all_rows.extend(t if isinstance(t, list) else [])

    # Quick guard
    if not all_rows:
        warnings.append("No table rows found in marker output.")
        return [{"document_type": "bill", "manufacturer": "Mahindra", "raw_text": raw_text, "header": {}, "rows": [], "summary": {}, "warnings": warnings}]

    # 1) Scan for header metadata heuristically
    header = {
        "dealer_gstin": None,
        "dealer_name": None,
        "dealer_address": None,
        "customer_gstin": None,
        "customer_name": None,
        "sold_date": None,
        "ro_no": None,
        "ro_date": None,
        "gst_invoice_no": None,
        "gst_invoice_date": None,
    }

    # Flatten textual cells to search for patterns (keep neighbor context)
    flattened = []
    for r in all_rows:
        # join row values
        row_text = " ".join([str(v) for v in r.values() if v is not None])
        flattened.append(row_text)

    joined_text = "\n".join(flattened)

    # Dealer GSTIN
    m = re.search(r"(Dealer GSTIN[:\s]*)([0-9A-Z]{15})", joined_text, re.IGNORECASE)
    if m:
        header["dealer_gstin"] = m.group(2).strip()
    else:
        # alternative: any GSTIN-like token near 'Dealer'
        m2 = re.search(r"Dealer\s+GSTIN\s*[:\s]*([0-9A-Z]{3,}[\dA-Z]+)", joined_text, re.IGNORECASE)
        if m2:
            header["dealer_gstin"] = m2.group(1).strip()

    # Customer GSTIN
    m = re.search(r"(Cust\.?\s*GSTIN[:\s]*)([0-9A-Z]{15})", joined_text, re.IGNORECASE)
    if m:
        header["customer_gstin"] = m.group(2).strip()
    else:
        m2 = re.search(r"Customer\s*GSTIN[:\s]*([0-9A-Z]{15})", joined_text, re.IGNORECASE)
        if m2:
            header["customer_gstin"] = m2.group(1).strip()

    # GST Invoice No and date
    m = re.search(r"(GST Invc No\.?\s*[:\s]*)(\S+)", joined_text, re.IGNORECASE)
    if m:
        header["gst_invoice_no"] = m.group(2).strip()
    m = re.search(r"(GST Invc Dt[:\s]*)([\d\w\-\:/ ]+)", joined_text, re.IGNORECASE)
    if m:
        parsed = _parse_date(m.group(2).strip())
        if parsed:
            header["gst_invoice_date"] = parsed

    # RO No and RO Date
    m = re.search(r"RO No\.?\s*[:\s]*([A-Za-z0-9\-]+)", joined_text, re.IGNORECASE)
    if m:
        header["ro_no"] = m.group(1).strip()
    m = re.search(r"RO Date[:\s]*([\d\w\-\:/ ]+)", joined_text, re.IGNORECASE)
    if m:
        parsed = _parse_date(m.group(1).strip())
        if parsed:
            header["ro_date"] = parsed

    # Sold Date / Sale Date
    m = re.search(r"(Sold Date[:\s]*)([\d\w\-\:/ ]+)", joined_text, re.IGNORECASE)
    if m:
        header["sold_date"] = _parse_date(m.group(2).strip())

    # Dealer name & address: try to extract first occurrence of company-looking block
    # Look for lines near top that include all-caps company name or "SKS INDIA PRIVATE LIMITED" sample
    # We'll heuristically take first few lines from joined_text that contain "PRIVATE" or "LIMITED" etc.
    top_lines = joined_text.splitlines()[:30]
    dealer_candidates = [ln.strip() for ln in top_lines if re.search(r"(private limited|pvt ltd|limited|ltd|dealer)", ln, re.IGNORECASE)]
    if dealer_candidates:
        header["dealer_name"] = dealer_candidates[0]
        # attempt to create address from subsequent lines
        idx = top_lines.index(dealer_candidates[0])
        addr_lines = []
        for ln in top_lines[idx+1: idx+6]:
            if ln.strip():
                addr_lines.append(ln.strip())
        header["dealer_address"] = ", ".join(addr_lines) if addr_lines else None
    else:
        # fallback: first non-empty top line
        for ln in top_lines:
            if ln.strip():
                header["dealer_name"] = ln.strip()
                break

    # Customer name: look for "M/S." or "Customer Name" tokens
    m = re.search(r"M/S\.\s*([A-Za-z0-9 &\-\,\.]+)", joined_text)
    if m:
        header["customer_name"] = m.group(1).strip()
    else:
        m = re.search(r"Customer\s+Name[:\s]*([A-Za-z0-9 &\-\.\,]+)", joined_text, re.IGNORECASE)
        if m:
            header["customer_name"] = m.group(1).strip()

    # ----------------------------
    # 2) Extract the multi-page parts table
    # ----------------------------
    rows_out = []
    warnings_used_fallback = False

    # Heuristic: find the row index where the header like "Sr.No." and "Part No/Lab code" appears
    data_start = None
    for idx, row in enumerate(all_rows):
        v0 = str(row.get("0", "")).lower()
        v1 = str(row.get("1", "")).lower()
        if ("sr" in v0 or "sr.no" in v0 or "sr.n" in v0) and ("part" in v1 and "part no" in v1 or "part no" in v1 or "part/lab" in v1):
            data_start = idx + 1  # data usually starts next line (some PDFs 2 lines later)
            break

    # If not found, try any row that contains 'Part No' anywhere
    if data_start is None:
        for idx, row in enumerate(all_rows):
            joined = " ".join([str(v) for v in row.values() if v])
            if re.search(r"part\s*no", joined, re.IGNORECASE) or re.search(r"part details", joined, re.IGNORECASE):
                data_start = idx + 1
                break

    if data_start is None:
        # fallback to start of document (warn)
        data_start = 0
        warnings.append("Could not find explicit table header — starting from first row (fallback).")
        warnings_used_fallback = True

    # Iterate from data_start and capture numeric-containing rows until summary markers like "Total" "Part Total" "Labour Details" etc.
    summary_markers = ["total", "part total", "labour details", "grand total", "subtotal", "optional services", "round of amount", "round off"]
    row_index = 0
    for i in range(data_start, len(all_rows)):
        row = all_rows[i]
        # join row values to single string for checks
        row_text = " ".join([str(v) for v in row.values() if v is not None]).strip()
        low = row_text.lower()

        # break if we hit summary area
        if any(marker in low for marker in summary_markers):
            # stop capturing parts table once summary begins, but allow multiple summary blocks capture later
            break

        # Attempt to detect data row: presence of a part code token (alphanumeric) and numeric token(s)
        tokens = [str(v).strip() for v in row.values() if v is not None and str(v).strip() != ""]
        numeric_tokens = [t for t in tokens if re.search(r"\d", t) and _clean_num_token(t) is not None]
        # Look for tokens that look like part codes (mix of letters+digits) or standard part patterns
        has_part_like = any(re.search(r"[A-Za-z]+\d+|\d+[A-Za-z]+", t) for t in tokens)

        # Many rows in sample have a numeric serial in column '0'
        sr = str(row.get("0", "")).strip()
        is_sr_digit = sr.isdigit()

        if is_sr_digit or (has_part_like and numeric_tokens):
            # Build normalized row
            row_index += 1
            original_columns = {k: (v if v is not None else "") for k, v in row.items()}
            # Heuristics to pick part_no, description, qty, rate, amount
            # Common Mahindra layout: col0=sr, col1=part_no, col2=Qty/Unit maybe, but sample shows various layouts.
            part_no = row.get("1") or row.get("2") or ""
            # description: try adjacent columns that look textual
            desc_candidates = []
            # gather textual cells excluding part_no and numeric-only cells
            for k, v in row.items():
                if not v:
                    continue
                s = str(v).strip()
                # skip columns that equal part_no
                if s == part_no:
                    continue
                # if not predominantly numeric, consider for description
                if re.search(r"[A-Za-z]", s):
                    desc_candidates.append(s)
            description = desc_candidates[0] if desc_candidates else ""
            # quantity: look for small integers
            qty = None
            possible_qty = None
            for k, v in row.items():
                if not v:
                    continue
                s = str(v).strip()
                # skip part no & description candidates
                if s == part_no or s == description:
                    continue
                # heuristics: quantities are small ints (1,2,4,10,50)
                n = _clean_num_token(s)
                if n is not None and n == int(n) and 0 < n <= 1000 and (possible_qty is None or abs(n - round(n)) < abs(possible_qty - round(possible_qty))):
                    possible_qty = n
            if possible_qty is not None:
                qty = int(round(possible_qty))

            # unit_rate and amount: pick last numeric tokens in the row (Mahindra sample uses rate then taxable/total)
            numeric_values_in_row = []
            for k in row:
                v = row.get(k)
                if v is None:
                    continue
                n = _clean_num_token(v)
                if n is not None:
                    numeric_values_in_row.append((k, n, str(v).strip()))
            # heuristic: last numeric is total/taxable value, penultimate is rate
            unit_rate = None
            amount = None
            if numeric_values_in_row:
                # choose last as amount
                amount = numeric_values_in_row[-1][1]
                if len(numeric_values_in_row) >= 2:
                    unit_rate = numeric_values_in_row[-2][1]
                # if rate looks huge and qty exists, and amount is smaller, swap
                if unit_rate is not None and qty and unit_rate < amount and abs(unit_rate * (qty or 1) - amount) > abs(amount - unit_rate):
                    # keep as is; otherwise heuristics may try to recompute
                    pass
            # parsing confidence: if we found part_no and amount, high; else lower
            confidence = 0.9
            if not part_no or amount is None:
                confidence = 0.5
            if warnings_used_fallback:
                confidence -= 0.1

            row_dict = {
                "row_index": row_index,
                "original_columns": original_columns,
                "part_no": (part_no or "").strip(),
                "description": (description or "").strip(),
                "quantity": qty,
                "unit_rate": unit_rate,
                "amount": amount,
                "parsing_confidence": max(0.0, round(confidence, 2)),
            }
            rows_out.append(row_dict)
        else:
            # Not recognized as data row — skip
            continue

    # If we captured zero rows, attempt fallback line-based grouping across flattened text
    if not rows_out:
        warnings.append("No rows parsed with table heuristics; applying line-based fallback reconstruction.")
        warnings_used_fallback = True
        lines = joined_text.splitlines()
        # Attempt to reconstruct rows where a line starts with a serial number
        row_index = 0
        for ln in lines:
            m = re.match(r"^\s*(\d{1,3})\s+([A-Za-z0-9\-/]+)\s+(.+)$", ln)
            if m:
                row_index += 1
                part_no = m.group(2).strip()
                rest = m.group(3).strip()
                # find numeric tokens at end
                num_tokens = re.findall(r"[\d\.,]+(?:\s*%?)", rest)
                amount = None
                unit_rate = None
                qty = None
                if num_tokens:
                    amount = _clean_num_token(num_tokens[-1])
                    if len(num_tokens) >= 2:
                        unit_rate = _clean_num_token(num_tokens[-2])
                    if len(num_tokens) >= 3:
                        qty = _clean_num_token(num_tokens[-3])
                        if qty is not None:
                            qty = int(round(qty))
                description = re.sub(r"[\d\.,\s%]+$", "", rest).strip()
                rows_out.append({
                    "row_index": row_index,
                    "original_columns": {"fallback_line": ln},
                    "part_no": part_no,
                    "description": description,
                    "quantity": qty,
                    "unit_rate": unit_rate,
                    "amount": amount,
                    "parsing_confidence": 0.4,
                })

    # ----------------------------
    # 3) Extract summary blocks (subtotal, taxes, round_off, grand_total, amount in words)
    # ----------------------------
    summary = {
        "parts_subtotal": None,
        "labour_subtotal": None,
        "optional_services": None,
        "taxes": [],  # list of {type: CGST/SGST/IGST, rate: x, amount: y}
        "round_off": None,
        "grand_total": None,
        "amount_in_words": None,
    }
    # Search joined_text for lines indicating totals
    # Grand total: look for "Grand Total" or "Grand Total " followed by numbers
    m = re.search(r"Grand Total\s*[:\s]*([0-9\.,]+)", joined_text, re.IGNORECASE)
    if m:
        summary["grand_total"] = _clean_num_token(m.group(1))
    else:
        # sample uses "Grand Total  5,29,076.00"
        m2 = re.search(r"Grand Total\s*([0-9\.,]+)", joined_text, re.IGNORECASE)
        if m2:
            summary["grand_total"] = _clean_num_token(m2.group(1))

    # Part total in sample "Total  5,29,075.64" and rounded "Grand Total  5,29,076.00"
    m = re.search(r"Total\s*([0-9\.,]+)", joined_text, re.IGNORECASE)
    if m:
        val = _clean_num_token(m.group(1))
        # if grand_total already equal or close, place as parts_subtotal else fallback
        if summary["grand_total"] is None or (val is not None and abs((summary["grand_total"] or 0) - val) > 0.5):
            summary["parts_subtotal"] = val

    # Round off or Round of Amount
    m = re.search(r"Round\s*(of|off)?\s*Amount\s*[:\s]*([0-9\.,\-]+)", joined_text, re.IGNORECASE)
    if m:
        summary["round_off"] = _clean_num_token(m.group(2))

    # Amount in words (Rupees ... Only)
    m = re.search(r"Rupees\s+([A-Za-z0-9 \-,]+)\s+Only", joined_text, re.IGNORECASE)
    if m:
        summary["amount_in_words"] = m.group(1).strip()

    # Taxes: look for CGST/SGST/IGST lines; capture rate & amount occurrences
    tax_matches = re.findall(r"(CGST|SGST|IGST|Central GST|State GST)[^\d\n]*?([0-9]{1,2}(?:\.[0-9]+)?)%[^\d\n]*?([0-9\.,\-]+)", joined_text, re.IGNORECASE)
    if tax_matches:
        for tm in tax_matches:
            ttype = tm[0].strip()
            rate = float(tm[1])
            amt = _clean_num_token(tm[2])
            summary["taxes"].append({"type": ttype, "rate": rate, "amount": amt})
    else:
        # Some PDFs list taxes as "Central GST 14% ... 24,978.26" etc.
        alt = re.findall(r"(Central GST|State GST|CGST|SGST|IGST)\s*([0-9]{1,2}(?:\.[0-9]+)?)%\s*([0-9\.,]+)", joined_text, re.IGNORECASE)
        for a in alt:
            summary["taxes"].append({"type": a[0].strip(), "rate": float(a[1]), "amount": _clean_num_token(a[2])})

    # If still empty, try to extract totals by looking for large numeric tokens near keywords
    if summary["grand_total"] is None:
        m = re.search(r"Grand Total\s*([0-9\.,]+)", joined_text, re.IGNORECASE)
        if m:
            summary["grand_total"] = _clean_num_token(m.group(1))

    # ----------------------------
    # 4) Enrich rows with parsing confidence per numeric field
    # ----------------------------
    for r in rows_out:
        # per-field confidence: 1.0 if numeric parsed directly, else <1
        r_conf = r.get("parsing_confidence", 0.5)
        r["_field_confidence"] = {
            "quantity": 1.0 if isinstance(r.get("quantity"), int) else 0.3,
            "unit_rate": 0.9 if isinstance(r.get("unit_rate"), float) else 0.3,
            "amount": 0.95 if isinstance(r.get("amount"), float) else 0.2,
        }
        # adjust row confidence as min of field confidences and earlier value
        min_field = min(r["_field_confidence"].values())
        r["parsing_confidence"] = round(max(0.0, min(r_conf, 0.9 + min_field/10)), 2)

    # ----------------------------
    # 5) Final packaging
    # ----------------------------
    result = {
        "document_type": "bill",
        "manufacturer": "Mahindra",
        "raw_text": raw_text,
        "header": header,
        "rows": rows_out,
        "summary": summary,
        "warnings": warnings,
    }

    return [result]
