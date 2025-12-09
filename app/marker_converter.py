# marker_converter.py (fixed)
import json
import re
import sys
import os

from json import JSONDecoder

# Import the individual processor modules
from processors import hyundai_processor, tata_processor, mahindra_processor
# new bill processor (we will add this file)
from processors import kia_hyundai_bill_processor
from processors import mahindra_bill_processor
from processors import tata_bill_processor

# --- Processor Dispatcher ---
# Nested map: company -> document_type -> processor module
PROCESSOR_MAP = {
    'hyundai': {
        'estimate': hyundai_processor,
        'bill': kia_hyundai_bill_processor
    },
    'kia': {
        'estimate': hyundai_processor,
        'bill': kia_hyundai_bill_processor
    },
    'tata': {
        'estimate': tata_processor,
        'bill': tata_bill_processor
    },
    'mahindra': {
        'estimate': mahindra_processor,
        'bill': mahindra_bill_processor
    }
}


# --- Utilities for streaming large marker JSON files ---

def _stream_children_from_file(path, key='children', chunk_size=1 << 20):
    """
    Generator that yields each element of the top-level array under the given key.
    This avoids loading the entire file into memory.

    Assumptions:
      - The file is a JSON object containing a top-level array field named `key`.
      - The array contains JSON objects for pages/blocks.
    """
    decoder = JSONDecoder()
    with open(path, 'r', encoding='utf-8') as f:
        buf = ''
        # Read until we find the '"children"' key and the following '['
        found_array = False
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            buf += chunk
            if not found_array:
                # search for '"children"\s*:\s*\[' or "'children'\s*:\s*\["
                m = re.search(r'"' + re.escape(key) + r'"\s*:\s*\[', buf)
                if not m:
                    m = re.search(r"'" + re.escape(key) + r"'\s*:\s*\[", buf)
                if m:
                    # discard everything before the opening '['
                    idx = buf.find('[', m.end() - 1)
                    if idx != -1:
                        buf = buf[idx + 1:]
                        found_array = True
                    else:
                        # keep reading
                        continue
                else:
                    # keep reading until we find the key
                    # but guard against enormous preamble; if file is small, fallback to full load
                    if len(buf) > (chunk_size * 4):
                        raise ValueError("Could not locate children array in JSON (format mismatch).")
                    continue

            # Now buf starts after '[' and contains elements (or partial)
            pos = 0
            buf_len = len(buf)
            while True:
                # Skip whitespace and commas
                while pos < buf_len and buf[pos] in ' \r\n\t,':
                    pos += 1
                if pos >= buf_len:
                    break
                try:
                    obj, end = decoder.raw_decode(buf, pos)
                    yield obj
                    pos = end
                except ValueError:
                    # Need more data
                    break
            # keep remainder in buffer
            buf = buf[pos:]

        # If we exit loop without error, we're done. (We don't require explicit closing ']' parsing)


def _load_json_fallback(input_json):
    """Helper to load the whole JSON (used for small files or when streaming not possible)."""
    if isinstance(input_json, str) and os.path.isfile(input_json):
        with open(input_json, 'r', encoding='utf-8') as f:
            return json.load(f)
    elif isinstance(input_json, str):
        return json.loads(input_json)
    else:
        return input_json


def _is_large_file(path, threshold_bytes=20 * 1024 * 1024):
    """Return True if file size is above threshold (default 20 MB)."""
    try:
        return os.path.getsize(path) > threshold_bytes
    except Exception:
        return False


# --- Main table extraction function ---


def extract_tables(input_json, company_name=None, document_type="estimate", max_pages=None):
    """
    Extracts and formats tables from the input JSON.

    Args:
        input_json (str or dict): The raw JSON data, either as a file path
                                  or a loaded dictionary.
        company_name (str, optional): The name of the company to select the
                                      correct processing logic.
        document_type (str, optional): "estimate" or "bill". Defaults to "estimate".
        max_pages (int|None): If provided, stop after processing this many pages (useful for testing).

    Returns:
        list: A list of processed tables, formatted according to the
              specified company's rules.
    """
    # Decide whether to stream pages (to conserve memory) or load whole JSON
    pages_iter = None
    data_loaded = None
    try:
        if isinstance(input_json, str) and os.path.isfile(input_json) and _is_large_file(input_json):
            # stream pages one by one
            pages_iter = _stream_children_from_file(input_json)
        else:
            data_loaded = _load_json_fallback(input_json)
            pages_iter = iter(data_loaded.get('children', []))
    except Exception as e:
        print(f"Error loading JSON: {e}")
        return []

    raw_tables = []
    current_table = []
    processed_pages = 0

    for page in pages_iter:
        processed_pages += 1
        if max_pages and processed_pages > max_pages:
            break

        # page is expected to be a dict with 'children'
        for block in page.get('children', []):
            btype = block.get('block_type')
            if btype == 'Table':
                html_content = block.get('html', '')

                # Use the custom Tata parser for its unique HTML structure if applicable
                if company_name and company_name.lower() == 'tata':
                    table_data = parse_tata_html_table(html_content)
                else:
                    table_data = parse_html_table(html_content)

                if not table_data:
                    continue

                # drop fully-empty rows
                table_data = [row for row in table_data if any((v or '').strip() for v in row.values())]
                current_table = [row for row in current_table if any((v or '').strip() for v in row.values())]

                # continuation heuristic - if previous table's last row and this first row look sequential
                if current_table and table_data:
                    try:
                        if is_continuation(current_table[-1], table_data[0]):
                            current_table.extend(table_data)
                        else:
                            # push previous table then start a new one
                            raw_tables.append(list(current_table))
                            current_table = list(table_data)
                    except Exception:
                        # If continuation check raises, fall back to appending as a new table
                        raw_tables.append(list(current_table))
                        current_table = list(table_data)
                else:
                    # either there was no existing current_table, or no parsed rows
                    # if current_table has content, push it first
                    if current_table:
                        raw_tables.append(list(current_table))
                    current_table = list(table_data)

            elif btype == 'Text':
                text_content = extract_text_from_html(block.get('html', ''))
                # be tolerant: if 'labour detail' appears anywhere in the text, close table
                if 'labour detail' in text_content.strip().lower():
                    if current_table:
                        raw_tables.append(list(current_table))
                    # create a marker table for labour detail so downstream processors can detect it
                    current_table = [{'0': 'Labour Detail'}]

    if current_table:
        raw_tables.append(list(current_table))

    # --- Dispatch to Company-Specific Processor ---
    company_key = company_name.lower() if company_name else None
    doc_type = (document_type or "estimate").lower()

    processor = None
    if company_key:
        company_map = PROCESSOR_MAP.get(company_key)
        if isinstance(company_map, dict):
            processor = company_map.get(doc_type) or company_map.get('estimate')
        else:
            # legacy single-module mapping (defensive)
            processor = company_map

    # If processor is a module-like object with 'process', call it.
    if processor and hasattr(processor, 'process') and callable(getattr(processor, 'process')):
        try:
            return processor.process(raw_tables)
        except Exception as e:
            print(f"Processor {processor} raised an exception: {e}")
            # return raw tables to help debugging
            return raw_tables
    else:
        # No specific processor found; return raw parsed tables for debugging
        return raw_tables


# --- HTML Parsing and Helper Functions ---


def parse_html_table(html_content):
    """Parses generic HTML table content into a list of dictionaries."""
    rows = []
    tr_pattern = re.compile(r'<tr\b[^>]*>(.*?)</tr>', re.DOTALL | re.IGNORECASE)
    td_th_pattern = re.compile(r'<t[dh]\b[^>]*>(.*?)</t[dh]>', re.DOTALL | re.IGNORECASE)
    tr_matches = tr_pattern.findall(html_content)

    for tr in tr_matches:
        cells = td_th_pattern.findall(tr)
        if cells:
            row = {str(i): clean_cell_content(cell) for i, cell in enumerate(cells)}
            rows.append(row)
    return rows


def parse_tata_html_table(html_content):
    """Custom parser for Tata that handles <br> tags in the 'Particulars' column."""
    rows = []
    tr_pattern = re.compile(r'<tr\b[^>]*>(.*?)</tr>', re.DOTALL | re.IGNORECASE)
    td_th_pattern = re.compile(r'<t[dh]\b[^>]*>(.*?)</t[dh]>', re.DOTALL | re.IGNORECASE)
    tr_matches = tr_pattern.findall(html_content)

    for tr in tr_matches:
        cells = td_th_pattern.findall(tr)
        if cells:
            row_dict = {}
            for i, cell_html in enumerate(cells):
                if i == 3:  # 'Particulars' column (keeps original heuristic)
                    cell_html_with_spaces = re.sub(r'<br\s*/?>', ' ', cell_html, flags=re.IGNORECASE)
                    row_dict[str(i)] = clean_cell_content(cell_html_with_spaces)
                else:
                    row_dict[str(i)] = clean_cell_content(cell_html)
            rows.append(row_dict)
    return rows


def clean_cell_content(html_content):
    """Removes HTML tags and cleans up whitespace from cell content."""
    if html_content is None:
        return ''
    content = re.sub(r'<[^>]+>', '', html_content)
    content = re.sub(r'\s+', ' ', content).strip()
    return content


def extract_text_from_html(html_content):
    """Extracts all text from an HTML string."""
    return clean_cell_content(html_content)


def is_continuation(last_row, first_row):
    """Heuristically checks if a new table is a continuation of the previous one."""
    try:
        last_token = (last_row.get('0') or '').strip()
        new_token = (first_row.get('0') or '').strip()
        if not last_token or not new_token:
            return False
        last_seq = int(float(re.sub(r'[^\d.-]', '', last_token)))
        new_seq = int(float(re.sub(r'[^\d.-]', '', new_token)))
        return new_seq == last_seq + 1
    except Exception:
        return False


# --- Main Execution and Response Formatting ---


def create_response(tables):
    """Creates the final JSON response structure."""
    return {
        "state": "SUCCESS",
        "result": {
            "tables": tables
        }
    }


def main(input_file, company_name=None, document_type="estimate", output_file=None):
    """
    Main function to run the conversion process from a file.
    """
    if output_file is None:
        output_file = os.path.splitext(input_file)[0] + "_converted.json"

    tables = extract_tables(input_file, company_name, document_type)
    response = create_response(tables)

    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(response, f, indent=4)

    print(f"Conversion completed. Output saved to {output_file}")
    return response


if __name__ == "__main__":
    if len(sys.argv) > 1:
        input_file = sys.argv[1]
        company_name = sys.argv[2] if len(sys.argv) > 2 else None
        document_type = sys.argv[3] if len(sys.argv) > 3 else "estimate"
        output_file = sys.argv[4] if len(sys.argv) > 4 else None
        main(input_file, company_name, document_type, output_file)
    else:
        print("Usage: python marker_converter.py <input_json_file> [company_name] [document_type] [output_json_file]")
