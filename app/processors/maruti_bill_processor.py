"""
maruti_bill_processor.py

Processor for Maruti bill PDFs. Extracts headers, multi-page parts tables,
summary blocks, normalizes numbers/dates, and returns JSON compatible with
existing API schema.

Usage: import maruti_bill_processor and call maruti_bill_processor.run(pdf_path)

Notes:
 - Primary extraction uses Camelot (lattice -> stream). Falls back to a
   line-based heuristic when tables cannot be reliably parsed.
 - Attempts to extract raw_text using pdfplumber/ PyPDF2 as available.
 - Produces warnings[] when fallbacks or heuristics are used.

"""
import camelot 
from collections import OrderedDict
import re
import json
from datetime import datetime

# Try optional libs — code will work if they are available, but will still
# return a helpful error if not.
try:
    import camelot
except Exception:
    camelot = None

try:
    import pdfplumber
except Exception:
    pdfplumber = None

# ---------- Helpers ----------

NUMBER_RE = re.compile(r"[-+]?\d{1,3}(?:,\d{2,3})*(?:\.\d+)?|[-+]?\d+(?:\.\d+)?")
DATE_TOKENS = [r"\d{1,2}[\-/]?[A-Za-z]{3,}[\-/]?\d{2,4}", r"\d{1,2}[\-/]\d{1,2}[\-/]\d{2,4}", r"\d{1,2}-[A-Za-z]{3}-\d{2,4}(?:\s+\d{2}:\d{2}(?::\d{2})?)?"]
DATE_RE = re.compile(r"(" + "|".join(DATE_TOKENS) + r")", re.IGNORECASE)


def normalize_number(s):
    """Normalize Indian-style numbers and plain numbers to float.
    Returns (float_or_none, confidence 0..1)
    """
    if s is None:
        return None, 0.0
    orig = str(s).strip()
    if orig == "":
        return None, 0.0
    # remove currency symbols and whitespace
    t = re.sub(r"[^0-9,\.\-+]", "", orig)
    # If multiple dots, fail
    if t.count('.') > 1:
        # remove commas then attempt
        t2 = t.replace(',', '')
    else:
        # remove Indian thousand separators: heuristic — if commas present and groups are 2/3
        parts = t.split('.')
        intpart = parts[0]
        # remove commas
        intpart_n = intpart.replace(',', '')
        t2 = intpart_n + ('.' + parts[1] if len(parts) > 1 else '')
    try:
        val = float(t2)
        return val, 1.0
    except Exception:
        # last attempt: strip commas and parse
        try:
            val = float(t.replace(',', ''))
            return val, 0.8
        except Exception:
            return None, 0.0


def parse_date(s):
    """Try to parse a date string into ISO format. Returns (string_or_none, confidence)
    Accepts times when present and returns YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS
    """
    if not s:
        return None, 0.0
    s = s.strip()
    # common patterns
    formats = [
        '%d-%b-%y %H:%M:%S', '%d-%b-%y %H:%M', '%d-%b-%Y %H:%M:%S', '%d-%b-%Y %H:%M',
        '%d-%b-%y', '%d-%b-%Y', '%d/%m/%Y', '%d/%m/%y', '%d-%m-%Y', '%d-%m-%y',
        '%Y-%m-%d'
    ]
    # Clean month separators (e.g., 11-JUL-25 14:19:39)
    s_clean = s.replace('.', ':').replace('/', '/').strip()
    for fmt in formats:
        try:
            dt = datetime.strptime(s_clean, fmt)
            if 'H' in fmt:
                return dt.isoformat(sep='T'), 1.0
            else:
                return dt.date().isoformat(), 1.0
        except Exception:
            continue
    # Fallback: regex find tokens and try parsing heuristically
    m = DATE_RE.search(s)
    if m:
        token = m.group(0)
        # try again with month name upper
        token_norm = token.replace('-', ' ').replace('/', ' ')
        parts = token_norm.split()
        # attempt manual
        try:
            # handle DD-MMM-YY or DD-MMM-YYYY
            dt = datetime.strptime(token.strip(), '%d-%b-%y')
            return dt.date().isoformat(), 0.8
        except Exception:
            pass
    return None, 0.0


# ---------- Extraction utilities ----------


def extract_raw_text(pdf_path):
    """Return concatenated raw text using pdfplumber if available, else empty string."""
    if pdfplumber is None:
        return "", ['pdfplumber_not_installed']
    texts = []
    warnings = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for p in pdf.pages:
                txt = p.extract_text() or ''
                texts.append(txt)
        return '\n'.join(texts), warnings
    except Exception as e:
        warnings.append(f'raw_text_extraction_failed: {str(e)}')
        return '', warnings


def extract_tables_with_camelot(pdf_path, pages='all'):
    """Try Camelot lattice first, then stream. Returns list of table dicts and warnings."""
    warnings = []
    if camelot is None:
        warnings.append('camelot_not_installed')
        return [], warnings
    tables_out = []
    try:
        tables = camelot.read_pdf(pdf_path, flavor='lattice', pages=pages, line_scale=40)
        if tables and len(tables) > 0:
            for t in tables:
                tables_out.append(t.df)
            return tables_out, warnings
    except Exception as e:
        warnings.append(f'camelot_lattice_failed:{str(e)}')
    # try stream
    try:
        tables = camelot.read_pdf(pdf_path, flavor='stream', pages=pages)
        if tables and len(tables) > 0:
            for t in tables:
                tables_out.append(t.df)
            warnings.append('used_stream_mode')
            return tables_out, warnings
    except Exception as e:
        warnings.append(f'camelot_stream_failed:{str(e)}')
    return [], warnings


def fallback_line_table(raw_text):
    """Line-based heuristic to extract rows: groups lines that contain numbers and quantities.
    Returns list of rows as lists of tokens.
    Adds minimal structure: first token as seq/idx, last numeric tokens as qty/rate/amount if detectable.
    """
    rows = []
    lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
    for ln in lines:
        # require at least one number
        if NUMBER_RE.search(ln):
            # split by multiple spaces or tab
            tokens = re.split(r'\s{2,}|\t|\s\|\s', ln)
            if len(tokens) == 1:
                # try split by single spaces but keep quoted descriptions
                tokens = re.split(r'\s{1,}', ln)
            rows.append(tokens)
    return rows


# ---------- High-level maruti parser ----------


def normalize_row_from_table(df_row, header_cols):
    """Map a DataFrame row (pandas Series) into normalized part dict. header_cols is list of original column names."""
    # Best-effort mapping depending on header names
    row_texts = [str(x).strip() for x in df_row]
    joined = ' '.join(row_texts)

    # heuristics: find first token that looks like a quantity (integer) and last numeric is amount
    qty = None; qty_conf = 0.0
    amount = None; amount_conf = 0.0
    rate = None; rate_conf = 0.0

    nums = NUMBER_RE.findall(joined)
    # prefer groups that look like integer quantities (no decimals) near the left
    if nums:
        # last numeric token -> amount
        amt_raw = nums[-1]
        amount, amount_conf = normalize_number(amt_raw)
        if len(nums) >= 2:
            rate_raw = nums[-2]
            rate, rate_conf = normalize_number(rate_raw)
        # try first numeric as qty if small integer
        q_raw = nums[0]
        q_val, q_conf = normalize_number(q_raw)
        if q_val is not None and float(q_val).is_integer() and float(q_val) < 100000:
            qty = int(q_val)
            qty_conf = 0.9
    # description: remove numeric tokens from joined and collapse
    desc = re.sub(NUMBER_RE, '', joined).strip()
    part_no = None
    # try to pull an uppercase part code token (alnum with length 6+)
    m = re.search(r"\b([A-Z0-9\-]{5,})\b", joined)
    if m:
        part_no = m.group(1)
    return {
        'row_index': None,
        'original_columns': header_cols,
        'part_no': part_no,
        'description': desc,
        'quantity': qty,
        'quantity_confidence': qty_conf,
        'unit_rate': rate,
        'unit_rate_confidence': rate_conf,
        'amount': amount,
        'amount_confidence': amount_conf,
        'parsing_notes': ''
    }


def extract_summary_blocks(raw_text):
    """Extract subtotal, taxes, round_off, grand_total and amount_in_words heuristically from raw_text."""
    summary = {}
    warnings = []
    # Common labels
    patterns = {
        'subtotal': r'(sub ?total[:\s]*)([\d,\.]+)',
        'grand_total': r'(grand ?total|net bill amount|net amount|total amount|amount payable)[:\s]*([\d,\.]+)',
        'round_off': r'(round\s*off)[:\s]*([\d,\.-]+)',
        'amount_in_words': r'rupees\s+([a-z\s]+)only',
        'cgst': r'(cgst\s*@?\s*\d+\%?)\s*[:\s]*([\d,\.]+)',
        'sgst': r'(sgst\s*@?\s*\d+\%?)\s*[:\s]*([\d,\.]+)',
        'igst': r'(igst\s*@?\s*\d+\%?)\s*[:\s]*([\d,\.]+)'
    }
    txt = raw_text.lower()
    for k, pat in patterns.items():
        m = re.search(pat, txt, re.IGNORECASE)
        if m:
            if k in ['cgst', 'sgst', 'igst']:
                rate_part = m.group(1)
                amt_raw = m.group(2)
                amt, conf = normalize_number(amt_raw)
                summary.setdefault('taxes', []).append({'type': k.upper(), 'label': rate_part.strip(), 'amount': amt, 'confidence': conf})
            elif k == 'amount_in_words':
                summary['amount_in_words'] = m.group(1).strip()
            else:
                val_raw = m.group(2)
                val, conf = normalize_number(val_raw)
                summary[k] = {'value': val, 'confidence': conf}
    return summary, warnings


# ---------- Public run(pdf_path) ----------


def run(pdf_path):
    """Main entry. Returns dict matching API schema for a Maruti bill.
    """
    result = {
        'document_type': 'bill',
        'manufacturer': 'Maruti',
        'state': 'FAIL',
        'warnings': [],
        'parsing_confidence': 0.0,
        'raw_text': '',
        'result': {
            'header': {},
            'tables': [],
            'summary': {}
        }
    }

    raw_text, raw_warnings = extract_raw_text(pdf_path)
    result['raw_text'] = raw_text
    result['warnings'].extend(raw_warnings)

    # Try table extraction
    tables, tbl_warnings = extract_tables_with_camelot(pdf_path)
    result['warnings'].extend(tbl_warnings)

    rows_out = []
    header_cols = []
    used_fallback = False

    if tables:
        # each table is a pandas DataFrame (camelot)
        try:
            for df in tables:
                # use first row as headers when plausible
                header = [str(x).strip() for x in df.iloc[0]]
                header_cols = header
                for idx in range(1, len(df)):
                    row = df.iloc[idx]
                    mapped = normalize_row_from_table(row, header_cols)
                    mapped['row_index'] = len(rows_out) + 1
                    rows_out.append(mapped)
        except Exception as e:
            result['warnings'].append(f'table_parsing_error:{str(e)}')

    if not rows_out:
        # fallback line heuristic
        used_fallback = True
        result['warnings'].append('used_line_fallback_for_table_extraction')
        heuristic_rows = fallback_line_table(raw_text)
        for i, tokens in enumerate(heuristic_rows):
            mapped = normalize_row_from_table(tokens, header_cols)
            mapped['row_index'] = i + 1
            mapped['parsing_notes'] = 'heuristic_line_fallback'
            # reduce confidence
            if mapped['amount_confidence']:
                mapped['amount_confidence'] *= 0.6
            rows_out.append(mapped)

    # Extract header metadata heuristically from raw text
    header = {}
    txt = raw_text
    # Dealer GSTIN
    m = re.search(r'(dealer\s*gstin|dealer gstin|gstin\s*[:\-])[:\s]*([A-Z0-9]{10,15})', txt, re.IGNORECASE)
    if m:
        header['dealer_gstin'] = m.group(2).strip()
    else:
        # try find any GST-like token
        m2 = re.search(r'([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[A-Z0-9]{3})', txt)
        if m2:
            header['dealer_gstin'] = m2.group(1).strip()

    # dealer name/address
    m = re.search(r'dealer\s*name[:\s]*([A-Za-z0-9\-&,\./\n ]{5,200})', txt, re.IGNORECASE)
    if m:
        header['dealer_name'] = m.group(1).strip()
    else:
        # fallback: look for line preceding 'invoice' or 'gstin'
        m = re.search(r'([A-Z][A-Z0-9 &,\-]{3,80})\n.*?invoice', txt, re.IGNORECASE)
        if m:
            header['dealer_name'] = m.group(1).strip()

    # customer name and gstin
    m = re.search(r'customer name\s*&?\s*address\s*[:\s]*([A-Za-z0-9\-,\n ]{3,200})', txt, re.IGNORECASE)
    if m:
        header['customer_name'] = m.group(1).split('\n')[0].strip()
    m = re.search(r'cust(?:omer)? gstin[:\s]*([A-Z0-9]{10,15})', txt, re.IGNORECASE)
    if m:
        header['customer_gstin'] = m.group(1).strip()

    # sold_date / invoice date / ro_no / ro_date
    m = re.search(r'(invoice date|bill date|bill\.date|date)[:\s]*([0-9A-Za-z\-\/: ]{6,30})', txt, re.IGNORECASE)
    if m:
        dstr = m.group(2).strip()
        val, conf = parse_date(dstr)
        if val:
            header['sold_date'] = val
    # jobcard/ro
    m = re.search(r'(job card no|ro no|ro)[:\s]*([A-Z0-9\-]{3,40})', txt, re.IGNORECASE)
    if m:
        header['ro_no'] = m.group(2).strip()
    # try invoice number
    m = re.search(r'(invoice\s*no\.?|bill no\.?|tax invoice no)[:\s]*([A-Z0-9\-/]{3,60})', txt, re.IGNORECASE)
    if m:
        header['gst_invoice_no'] = m.group(2).strip()

    result['result']['header'] = header

    # summary
    summary, sum_warnings = extract_summary_blocks(raw_text)
    result['warnings'].extend(sum_warnings)
    result['result']['summary'] = summary

    # final assembly of tables
    result['result']['tables'] = [rows_out]

    # parsing_confidence: simple heuristic
    cnt_amounts = sum(1 for r in rows_out if r.get('amount') is not None)
    total_rows = max(1, len(rows_out))
    confidence = cnt_amounts / total_rows
    if used_fallback:
        confidence *= 0.6
    result['parsing_confidence'] = round(min(1.0, confidence), 2)
    result['state'] = 'SUCCESS'
    return result


if __name__ == '__main__':
    import sys
    if len(sys.argv) < 2:
        print('Usage: python maruti_bill_processor.py <pdf_path>')
        sys.exit(1)
    out = run(sys.argv[1])
    print(json.dumps(out, indent=2))
