"""
tata_bill_processor.py

Processor for TATA bill PDFs. Designed to be drop-in compatible with the
existing project processors (exports a `process(tables, raw_text=None)` function).

Behavior:
 - Detects the main parts table by looking for a header row containing 'SrNo' or 'S No'.
 - Supports continuation tables (tables that continue the parts list across pages).
 - Normalizes each row into a consistent schema with keys:
     row_index, part_no, description, hsn_sac, qty, unit_rate, amount, original_columns
 - Adds per-row parsing_confidence (0..1) and an overall warnings list when fallbacks are used.
 - Returns a list of processed tables (usually a single list containing the parts table).

This implementation is conservative and robust: it accepts OCR noise and uses
heuristics to reconstruct rows when column boundaries are unreliable.

Author: generated for integration
"""

import re
from decimal import Decimal, InvalidOperation
from typing import List, Dict, Any, Tuple


def _clean_number(tok: str) -> Tuple[float, float]:
    """Normalize Indian-style numbers to float and return (value, confidence).

    Confidence heuristic:
      - 1.0 exact parse without suspicious commas
      - 0.9 parsed after removing commas
      - 0.6 parsed after replacing uncommon separators
      - 0.2 if forced fallback via regexp
    """
    if tok is None:
        return None, 0.0
    s = str(tok).strip()
    if not s:
        return None, 0.0
    # Remove currency symbols and whitespace
    s = re.sub(r"[₹$€]", "", s)
    s = s.replace('\xa0', '').strip()
    # If parentheses negative like (1,234.00)
    negative = False
    if s.startswith('(') and s.endswith(')'):
        negative = True
        s = s[1:-1]
    # Common thousand separators in India: 12,34,567.89 or 1,234,567.89
    try:
        # First try direct Decimal conversion after removing commas
        s1 = s.replace(',', '')
        val = float(Decimal(s1))
        if negative:
            val = -val
        return val, 0.95
    except Exception:
        pass
    # Try to repair common OCR issues (commas as dots or vice versa)
    s2 = s.replace(' ', '').replace(',', '').replace('‚', ',')
    s2 = s2.replace('O', '0').replace('o', '0')
    s2 = re.sub(r'[^0-9.\-]', '', s2)
    try:
        val = float(Decimal(s2))
        if negative:
            val = -val
        return val, 0.75
    except Exception:
        pass
    # Last resort: extract first numeric substring
    m = re.search(r"-?[0-9]+(?:\.[0-9]+)?", s)
    if m:
        try:
            val = float(Decimal(m.group(0)))
            return val, 0.5
        except Exception:
            return None, 0.0
    return None, 0.0


def _is_header_row(row: Dict[str, str]) -> bool:
    """Return True if row looks like the parts table header."""
    combined = ' '.join([str(v).lower() for v in row.values() if v])
    return ('srno' in combined or 's no' in combined or 's.no' in combined or 'sr no' in combined or 's no' in combined or 'sr.' in combined or 'sr ' in combined) and ('part' in combined or 'part#' in combined or 'part #' in combined or 'part/' in combined or 'partno' in combined)


def _is_valid_data_row(row: Dict[str, str]) -> bool:
    # Heuristic: first column contains a serial number or visible digits
    first = str(row.get('0', '')).strip()
    if not first:
        # try other columns
        for k in sorted(row.keys())[:3]:
            if str(row.get(k, '')).strip().isdigit():
                return True
        return False
    # allow '1', '1.' '01' etc
    first_clean = first.rstrip('.').strip()
    return bool(re.match(r'^\d+$', first_clean))


def _map_row_to_schema(row: Dict[str, Any], row_index: int, header_map: Dict[str, str]) -> Dict[str, Any]:
    """Convert an OCR row dict (index->text) to normalized schema."""
    original_columns = dict(row)
    # Attempt to find part_no and description heuristically
    part_no = None
    description = None
    hsn = None
    qty = None
    unit_rate = None
    amount = None
    confidences = []

    # Try header_map first
    for k, v in row.items():
        key = header_map.get(k, '').lower() if header_map else ''
        val = (v or '').strip()
        if not val:
            continue
        if 'part' in key and not part_no:
            part_no = val
        elif 'hsn' in key and not hsn:
            hsn = val
        elif 'qty' in key and not qty:
            qty, c = _clean_number(val)
            confidences.append(c)
        elif 'rate' in key and 'unit' in key or (key == 'rate' and not unit_rate):
            unit_rate, c = _clean_number(val)
            confidences.append(c)
        elif 'amount' in key and not amount:
            amount, c = _clean_number(val)
            confidences.append(c)
        elif 'description' in key or 'particulars' in key or 'part #' in key:
            # may be description or part_no depending on OCR
            if not description:
                description = val

    # If still missing, use positional heuristics
    cols = [str(original_columns.get(i, '')).strip() for i in sorted(original_columns.keys(), key=lambda x: int(x) if str(x).isdigit() else 999)]
    # strip empty
    cols = [c for c in cols if c]
    if not part_no and cols:
        # assume first non-numeric short token is part no
        for c in cols[:4]:
            if len(c) <= 30 and re.search(r'[A-Za-z0-9\-_/]', c):
                part_no = c
                break
    if not description and len(cols) >= 2:
        # prefer longer token
        cand = max(cols, key=lambda x: len(x))
        description = cand
    # Find numeric tokens from right side for amount and qty
    for c in reversed(cols[-4:]):
        if amount is None:
            val, conf = _clean_number(c)
            if val is not None:
                amount = val
                confidences.append(conf)
                continue
    # qty and rate from remaining right tokens
    right_candidates = cols[-4:]
    for c in right_candidates:
        if qty is None:
            v, conf = _clean_number(c)
            if v is not None and v != 0:
                # likely qty if integer small
                if float(v).is_integer() and abs(v) < 10000:
                    qty = int(v)
                    confidences.append(conf)
                    continue
        if unit_rate is None:
            v, conf = _clean_number(c)
            if v is not None:
                unit_rate = v
                confidences.append(conf)
    # Build parsing confidence for this row
    if confidences:
        parsing_confidence = min(1.0, sum(confidences) / len(confidences))
    else:
        parsing_confidence = 0.0

    normalized = {
        'row_index': row_index,
        'part_no': part_no,
        'description': description,
        'hsn_sac': hsn,
        'quantity': qty,
        'unit_rate': unit_rate,
        'amount': amount,
        'original_columns': original_columns,
        'parsing_confidence': round(parsing_confidence, 2),
    }
    return normalized


def process(tables: List[List[Dict[str, str]]], raw_text: str = None) -> Dict[str, Any]:
    """Main entry point for Tata bill processing.

    Args:
      tables: list of tables. Each table is a list of row dicts mapping column index->cell text.
      raw_text: optional full OCR'd text for header extraction (not used heavily here).

    Returns:
      A dictionary matching the project's expected processor output: {
        'tables': [ [ normalized rows... ] ],
        'warnings': [...],
        'raw_text': raw_text or '',
        'document_type': 'bill',
        'manufacturer': 'Tata',
      }
    """
    warnings = []
    # Find main table index by header
    first_table_idx = -1
    header_map = {}
    for idx, table in enumerate(tables):
        if not table:
            continue
        # check first 2 rows for header
        if any(_is_header_row(row) for row in table[:3]):
            first_table_idx = idx
            # Attempt to create a header map from the header row(s)
            header_row = table[0]
            # when header row has column names, map their textual label
            for col_idx, cell in header_row.items():
                label = (cell or '').strip()
                if label:
                    header_map[col_idx] = label
            break
    if first_table_idx == -1:
        # fallback: try to find table with many numeric cells
        for idx, table in enumerate(tables):
            numeric_cells = 0
            total = 0
            for row in table:
                for v in row.values():
                    total += 1
                    if v and re.search(r'\d', str(v)):
                        numeric_cells += 1
            if total and numeric_cells / total > 0.25:
                first_table_idx = idx
                warnings.append(f'No explicit header found; selected table {idx} by numeric density')
                break
    if first_table_idx == -1:
        return {
            'tables': [],
            'warnings': ['No suitable data table found for Tata bill.'],
            'raw_text': raw_text or '',
            'document_type': 'bill',
            'manufacturer': 'Tata'
        }

    # Collect rows from table and potential continuations
    collected_rows = []
    base_table = tables[first_table_idx]
    # if header rows present, skip them conservatively
    start_idx = 2 if len(base_table) > 2 and _is_header_row(base_table[0]) else 0
    for r in base_table[start_idx:]:
        if _is_valid_data_row(r):
            collected_rows.append(r)
    # continuations
    for table in tables[first_table_idx + 1:]:
        # if continuation heuristics match, append
        if any(_is_valid_data_row(row) for row in table[:5]):
            for r in table:
                if _is_valid_data_row(r):
                    collected_rows.append(r)
        else:
            break

    if not collected_rows:
        warnings.append('No data rows extracted from selected Tata table; returning header-only result')

    # Map rows
    normalized_rows = []
    for i, row in enumerate(collected_rows, start=1):
        norm = _map_row_to_schema(row, i, header_map)
        normalized_rows.append(norm)

    result = {
        'tables': [normalized_rows],
        'warnings': warnings,
        'raw_text': raw_text or '',
        'document_type': 'bill',
        'manufacturer': 'Tata'
    }
    return result
