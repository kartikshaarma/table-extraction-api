import json
import re
import sys
import os

# Import the individual processor modules
from processors import hyundai_processor, tata_processor, mahindra_processor

# --- Processor Dispatcher ---
# This map links the company name string to the correct processing module.
PROCESSOR_MAP = {
    'hyundai': hyundai_processor,
    'kia': hyundai_processor,  # Kia uses the same logic as Hyundai
    'tata': tata_processor,
    'mahindra': mahindra_processor,
}

def extract_tables(input_json, company_name=None):
    """
    Extracts and formats tables from the input JSON.

    This function acts as a dispatcher. It first performs generic parsing of
    the raw JSON from the 'marker' library to extract HTML tables. It then
    identifies the company and delegates the specific formatting logic to the
    appropriate processor module.

    Args:
        input_json (str or dict): The raw JSON data, either as a file path
                                  or a loaded dictionary.
        company_name (str, optional): The name of the company to select the
                                      correct processing logic.

    Returns:
        list: A list of processed tables, formatted according to the
              specified company's rules.
    """
    # Load the JSON data
    try:
        if isinstance(input_json, str):
            if os.path.isfile(input_json):
                with open(input_json, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            else:
                data = json.loads(input_json)
        else:
            data = input_json  # Already a Python dict
    except Exception as e:
        print(f"Error loading JSON: {e}")
        return []

    # --- Generic Table Extraction from Marker JSON ---
    raw_tables = []
    current_table = []
    for page in data.get('children', []):
        for block in page.get('children', []):
            if block.get('block_type') == 'Table':
                html_content = block.get('html', '')
                
                # Use the custom Tata parser for its unique HTML structure if applicable
                if company_name and company_name.lower() == 'tata':
                    table_data = parse_tata_html_table(html_content)
                else:
                    table_data = parse_html_table(html_content)
                
                if table_data:
                    table_data = [row for row in table_data if any(row.values())]
                    current_table = [row for row in current_table if any(row.values())]
                    
                    if current_table and is_continuation(current_table[-1], table_data[0]):
                        current_table.extend(table_data)
                    else:
                        if current_table:
                            raw_tables.append(current_table)
                        current_table = table_data

            # This logic is specific to Hyundai's format where 'Labour Detail' can
            # appear as a text block, signaling a new table section.
            elif block.get('block_type') == 'Text':
                text_content = extract_text_from_html(block.get('html', ''))
                if text_content.strip() == 'Labour Detail' and current_table:
                    raw_tables.append(current_table)
                    current_table = [{'0': 'Labour Detail'}]

    if current_table:
        raw_tables.append(current_table)

    # --- Dispatch to Company-Specific Processor ---
    company_key = company_name.lower() if company_name else None
    processor = PROCESSOR_MAP.get(company_key)

    if processor:
        # Call the process() function from the selected module
        return processor.process(raw_tables)
    else:
        # If no specific processor is found, return the raw tables
        return raw_tables

# --- HTML Parsing and Helper Functions ---

def parse_html_table(html_content):
    """Parses generic HTML table content into a list of dictionaries."""
    rows = []
    tr_pattern = re.compile(r'<tr>(.*?)</tr>', re.DOTALL)
    td_th_pattern = re.compile(r'<t[dh][^>]*>(.*?)</t[dh]>', re.DOTALL)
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
    tr_pattern = re.compile(r'<tr>(.*?)</tr>', re.DOTALL)
    td_th_pattern = re.compile(r'<t[dh][^>]*>(.*?)</t[dh]>', re.DOTALL)
    tr_matches = tr_pattern.findall(html_content)
    
    for tr in tr_matches:
        cells = td_th_pattern.findall(tr)
        if cells:
            row_dict = {}
            for i, cell_html in enumerate(cells):
                if i == 3:  # 'Particulars' column
                    cell_html_with_spaces = re.sub(r'<br\s*/?>', ' ', cell_html, flags=re.IGNORECASE)
                    row_dict[str(i)] = clean_cell_content(cell_html_with_spaces)
                else:
                    row_dict[str(i)] = clean_cell_content(cell_html)
            rows.append(row_dict)
    return rows

def clean_cell_content(html_content):
    """Removes HTML tags and cleans up whitespace from cell content."""
    content = re.sub(r'<[^>]+>', '', html_content)
    content = re.sub(r'\s+', ' ', content).strip()
    return content

def extract_text_from_html(html_content):
    """Extracts all text from an HTML string."""
    content = re.sub(r'<[^>]+>', '', html_content)
    content = re.sub(r'\s+', ' ', content).strip()
    return content

def is_continuation(last_row, first_row):
    """Heuristically checks if a new table is a continuation of the previous one."""
    try:
        last_seq = int(float(last_row.get('0', '0')))
        new_seq = int(float(first_row.get('0', '0')))
        return new_seq == last_seq + 1
    except (ValueError, TypeError):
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

def main(input_file, company_name=None, output_file=None):
    """
    Main function to run the conversion process from a file.
    """
    if output_file is None:
        output_file = os.path.splitext(input_file)[0] + "_converted.json"
    
    tables = extract_tables(input_file, company_name)
    response = create_response(tables)
    
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(response, f, indent=4)
    
    print(f"Conversion completed. Output saved to {output_file}")
    return response

if __name__ == "__main__":
    if len(sys.argv) > 1:
        input_file = sys.argv[1]
        company_name = sys.argv[2] if len(sys.argv) > 2 else None
        output_file = sys.argv[3] if len(sys.argv) > 3 else None
        main(input_file, company_name, output_file)
    else:
        print("Usage: python marker_converter.py <input_json_file> [company_name] [output_json_file]")
