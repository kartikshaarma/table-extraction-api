"""
kia_hyundai_processor_fixed.py

Rewritten Kia / Hyundai bill processor.
Learns from hyundai_processor.txt and kia hyundai processor.txt:
- Robust parts/labour splitting
- Numeric cleaning
- Move labour % into tax_percent (fix)
- Re-sequence final rows (1..N)
- Output normalized canonical rows
"""

import re
from .utils import is_valid_row, convert_to_key_value_format

# ---------------- helpers ----------------
def _to_num(s):
    """Return float for numeric-like strings, else None."""
    if s is None:
        return None
    s = str(s).strip()
    if s == "":
        return None
    s = s.replace(",", "")
    # strip trailing repeated zeros/artifacts like " 0.00"
    s = re.sub(r"\s+0+(\.0+)?$", "", s)
    # percent handling left for caller (we may return float for "12%" as 12.0 if needed)
    # try direct float after removing trailing % only if caller expects percent
    m = re.search(r"[-+]?\d[\d,\.]*", s)
    if m:
        try:
            return float(m.group(0).replace(",", ""))
        except Exception:
            return None
    return None

def _looks_like_parts_header(row):
    """Detect parts header row by keywords (loose matching)."""
    first = (row.get("0") or "").lower()
    second = (row.get("1") or "").lower()
    if any(k in first for k in ("s.no", "sr.", "sno", "s.no", "sr no", "seq", "s no")) and any(
        k in second for k in ("part", "description", "part description", "particular", "part no", "part code")
    ):
        return True
    # sometimes header words are swapped
    if any(k in first for k in ("part", "part no", "part code")) and any(
        k in second for k in ("description", "part description")
    ):
        return True
    return False

def _looks_like_labour_header(row):
    first = (row.get("0") or "").lower()
    second = (row.get("1") or "").lower()
    return "labour" in first or "labour" in second or "labour description" in second or "labour detail" in first

# ---------------- main process ----------------
def process(tables):
    """
    Input: tables (list of tables; each table is list of row-dicts as produced by marker)
    Output: [normalized_table] where normalized_table is list of canonical dicts
    """
    parts_header = None
    parts_rows = []
    labour_header = None
    labour_rows = []

    # scan tables for parts / labour blocks (order may vary)
    for table in tables:
        for i, row in enumerate(table):
            # skip empty rows quickly
            if not any(row.values()):
                continue

            if not parts_header and _looks_like_parts_header(row):
                parts_header = row
                # collect subsequent valid rows until we hit labour or totals or blank
                for j in range(i + 1, len(table)):
                    rj = table[j]
                    if not any(rj.values()):
                        break
                    if _looks_like_labour_header(rj) or "total" in (rj.get("0") or "").lower():
                        break
                    if is_valid_row(rj):
                        parts_rows.append(rj)

            elif not labour_header and _looks_like_labour_header(row):
                labour_header = row
                # collect subsequent rows until totals/blank
                for j in range(i + 1, len(table)):
                    rj = table[j]
                    if not any(rj.values()) or "total" in (rj.get("0") or "").lower():
                        break
                    if is_valid_row(rj):
                        labour_rows.append(rj)

    combined = []

    # convert parts rows using parts_header (preserve original header mapping)
    if parts_header and parts_rows:
        modified_header = parts_header.copy()
        # add labour_cost placeholder so convert_to_key_value_format produces that column
        modified_header["labour_cost"] = "Labour Cost"
        parts_table = convert_to_key_value_format(modified_header, parts_rows)
        combined.extend(parts_table)

    # append labour rows re-mapped to part-like rows with Seq. continuation
    if labour_rows:
        # determine last sequence in combined if any
        last_seq = 0
        if combined:
            seq_nums = []
            for r in combined:
                seq_val = r.get("Seq.") or r.get("S.No.") or r.get("SNo") or r.get("Sr.") or r.get("Seq") or ""
                try:
                    seq_nums.append(int(str(seq_val).strip().strip(".")))
                except Exception:
                    continue
            if seq_nums:
                last_seq = max(seq_nums)

        for lr in labour_rows:
            last_seq += 1
            new_row = {}
            new_row["Seq."] = str(last_seq)
            # try to map common labour columns; keep as raw strings for normalization step
            # prefer columns 1/2/3/4 depending on extraction layout
            new_row["Part/OP code"] = lr.get("1") or lr.get("0") or lr.get("2") or ""
            new_row["Part Labor Description"] = lr.get("2") or lr.get("1") or lr.get("0") or "Labour"
            new_row["Qty"] = ""
            new_row["Rate/Unit"] = ""
            new_row["HSN/SAC"] = ""
            # labour raw value (may be percent "12%" or an amount)
            # choose likely columns (4,3,5,1) in order of preference
            new_row["labour_cost"] = (lr.get("4") or lr.get("3") or lr.get("5") or lr.get("1") or "").strip()
            combined.append(new_row)

    # If nothing found, return empty list
    if not combined:
        return []

    # normalize combined rows into canonical schema
    normalized = _normalize_combined(combined)
    return [normalized] if normalized else []

# ---------------- normalization ----------------
def _normalize_combined(rows):
    """
    Normalize messy combined rows into canonical keys:
    seq, part_code, part_description, hsn, qty, rate, amount, tax_percent, labour_cost
    """
    out = []
    for r in rows:
        nr = {}
        # seq detection: prefer common names
        seq_raw = (
            r.get("Seq.")
            or r.get("S.No.")
            or r.get("Seq")
            or r.get("Sr.")
            or r.get("SNo")
            or ""
        )
        nr["seq_raw"] = seq_raw

        nr["part_code"] = r.get("Part/OP code") or r.get("Part No") or r.get("Part Code") or r.get("PartCode") or ""
        nr["part_description"] = r.get("Part Labor Description") or r.get("Part Description") or r.get("Description") or ""
        nr["hsn"] = r.get("HSN/SAC") or r.get("HSN") or ""

        nr["qty"] = _to_num(r.get("Qty") or r.get("QTY") or "")
        nr["rate"] = _to_num(r.get("Rate/Unit") or r.get("Rate") or r.get("Unit Price") or "")

        # amount could be in many columns - try common fallbacks
        amt_candidate = (
            r.get("Amount")
            or r.get("Line Amount")
            or r.get("Total")
            or r.get("9")
            or r.get("11")
            or r.get("amount")
            or ""
        )
        nr["amount"] = _to_num(amt_candidate)

        # TAX and labour handling:
        # If labour_cost raw ends with '%' -> treat as tax_percent if tax missing, and set labour_cost None
        raw_lab = (r.get("labour_cost") or r.get("Labour Cost") or "").strip()
        tax_candidate = r.get("Tax%") or r.get("Tax %") or r.get("Tax") or ""
        tax_val = None
        if isinstance(tax_candidate, str) and tax_candidate.strip().endswith("%"):
            tax_val = _to_num(tax_candidate.strip().rstrip("%"))
        elif tax_candidate:
            tax_val = _to_num(tax_candidate)

        nr["tax_percent"] = tax_val

        if raw_lab.endswith("%"):
            # Move percent to tax_percent if missing or blank (fix from original bug)
            lab_pct = _to_num(raw_lab.rstrip("%"))
            if nr["tax_percent"] is None:
                nr["tax_percent"] = lab_pct
            nr["labour_cost"] = None
        else:
            nr["labour_cost"] = _to_num(raw_lab)

        # If tax_percent still None, try to parse other tax-like columns (fallback)
        if nr["tax_percent"] is None:
            other_tax = r.get("Tax%") or r.get("Tax %") or r.get("Tax") or ""
            if isinstance(other_tax, str) and other_tax.strip().endswith("%"):
                nr["tax_percent"] = _to_num(other_tax.rstrip("%"))
            else:
                nr["tax_percent"] = _to_num(other_tax) if other_tax else None

        # Heuristic: if amount empty but labour_cost present, move labour_cost to amount for labour rows
        if nr["amount"] is None and nr["labour_cost"] is not None:
            nr["amount"] = nr["labour_cost"]

        # Filter out obvious metadata/noise rows
        text_all = " ".join([str(v) for v in r.values() if v])
        if not any([nr["part_code"], nr["part_description"], nr["amount"], nr["labour_cost"]]):
            if re.search(r"(invoice|bill|gst|part invoice|ka\d{3,})", text_all, re.IGNORECASE):
                continue
            # if no digits at all, skip
            if not any(ch.isdigit() for ch in text_all):
                continue

        out.append(nr)

    # Reassign sequential unique seq numbers 1..N
    for i, row in enumerate(out, start=1):
        row["seq"] = i
        # drop raw helper if present
        if "seq_raw" in row:
            del row["seq_raw"]

    return out

# ---------------- CLI quick test ----------------
if __name__ == "__main__":
    import json, sys
    if len(sys.argv) < 2:
        print("Usage: python kia_hyundai_processor_fixed.py <tables_json>")
        sys.exit(0)
    with open(sys.argv[1], "r", encoding="utf-8") as f:
        data = json.load(f)
    # support a few possible input shapes
    if isinstance(data, dict) and "result" in data and "tables" in data["result"]:
        tables = data["result"]["tables"]
    elif isinstance(data, dict) and "tables" in data:
        tables = data["tables"]
    else:
        tables = data
    out = process(tables)
    print(json.dumps(out, indent=2))
