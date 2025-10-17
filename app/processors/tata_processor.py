# processors/tata_processor.py

def _is_valid_tata_row(row):
    """
    Checks if a row is a valid data row in a Tata table.

    A valid row is expected to have a numeric or period-separated numeric
    value in the first column ('SrNo').

    Args:
        row (dict): A dictionary representing a table row.

    Returns:
        bool: True if the row is a valid data row, False otherwise.
    """
    # Skip empty rows.
    if not any(row.values()):
        return False

    sr_no = str(row.get('0', '')).strip()

    # The 'SrNo' column must not be empty and must be a number (e.g., "15")
    # or a number with a period (e.g., "15.").
    if not sr_no or not (sr_no.isdigit() or (sr_no.endswith('.') and sr_no[:-1].isdigit())):
        return False

    return True


def _is_likely_continuation_table(table):
    """
    Heuristically checks if a table is a continuation of the main parts table.

    It assumes a table is a continuation if the first few rows appear to be
    valid data rows (i.e., they start with a serial number).

    Args:
        table (list): A list of row dictionaries.

    Returns:
        bool: True if the table is likely a continuation, False otherwise.
    """
    if not table:
        return False

    # Check the first 5 rows for evidence of being a continuation table.
    valid_row_count = 0
    for row in table[:5]:
        sr_no = str(row.get('0', '')).strip()
        # If it looks like a valid SrNo, increment the count.
        if sr_no and (sr_no.isdigit() or (sr_no.endswith('.') and sr_no[:-1].isdigit())):
            valid_row_count += 1

    # If at least two rows look like valid data rows, it's likely a continuation.
    return valid_row_count >= 2


def process(tables):
    """
    Processes tables for the Tata format.

    This processor identifies the main data table by searching for a 'SrNo'
    header. It then collects all data rows from that table and any subsequent
    continuation tables. Finally, it converts these rows to a key-value format
    using a hardcoded header map, which makes it robust against variations in
    the OCR'd header rows.

    Args:
        tables (list): A list of tables from the document.

    Returns:
        list: A list containing the single, processed Tata data table.
    """
    processed_tables = []

    # Hardcoded header map for consistent key-value conversion.
    header_map = {
        '0': 'SrNo', '1': 'HSN/SAC', '2': 'Part #', '3': 'Particulars',
        '4': 'Type', '5': 'UOM', '6': 'Qty', '7': 'Rate',
        '8': 'Total Amt (Base Price)', '9': 'Extra chrg', '10': 'Disc Amt',
        '11': 'Disc %', '12': 'Insurance Liability %', '13': 'Taxable Amt',
        '14': 'CGST Rate %', '15': 'CGST Amount', '16': 'SGST/UTGST Rate %',
        '17': 'SGST/UTGST Amount', '18': 'Total Amt (Incl. Taxes)'
    }

    # Find the table that starts with the 'SrNo' header.
    first_table_idx = -1
    for idx, table in enumerate(tables):
        for row in table:
            if row.get('0', '').strip() == 'SrNo':
                first_table_idx = idx
                break
        if first_table_idx != -1:
            break

    if first_table_idx == -1:
        return []  # No valid data table found.

    # Collect all valid data rows from the main table and its continuations.
    all_data_rows = []

    # Process the first table, skipping the two header rows.
    if len(tables[first_table_idx]) > 2:
        all_data_rows.extend([row for row in tables[first_table_idx][2:] if _is_valid_tata_row(row)])

    # Process subsequent tables that appear to be continuations.
    for table in tables[first_table_idx + 1:]:
        if _is_likely_continuation_table(table):
            all_data_rows.extend([row for row in table if _is_valid_tata_row(row)])
        else:
            # Stop processing if a table is clearly not a continuation.
            break

    # Convert all collected rows to key-value format using the header map.
    result_table = []
    for row in all_data_rows:
        new_row = {}
        for idx, value in row.items():
            if idx in header_map:
                new_row[header_map[idx]] = value
            else:
                # Keep unmapped columns with their original index as the key.
                new_row[idx] = value
        result_table.append(new_row)

    if result_table:
        processed_tables.append(result_table)

    return processed_tables