# processors/mahindra_processor.py

def process(tables):
    """
    Processes tables for the Mahindra format.

    This function first concatenates all tables from the document into a single
    list of rows to handle page breaks. It then identifies the main data table
    by searching for a specific two-line header. It uses a hardcoded header map
    for robust key-value conversion and adds a 'Type' column to distinguish
    between 'Part' and 'Labour' line items.

    Args:
        tables (list): A list of tables from the document.

    Returns:
        list: A list containing the single, processed Mahindra data table.
              Returns an empty list if no valid table is found.
    """
    processed_tables = []

    # 1. Combine all rows from all tables into a single list for unified processing.
    all_rows = []
    for table in tables:
        all_rows.extend(table)

    if not all_rows:
        return []

    # 2. Define a hardcoded header map for consistent column naming.
    HEADER_MAP = {
        '0': 'Sr. No.', '1': 'Part No/Lab code', '2': 'Part/Lab Description',
        '3': 'HSN/SAC', '4': 'Qty', '5': 'Unit', '6': 'Rate(per item)',
        '7': 'Total', '8': 'Disc.', '9': 'Taxable value',
        '10': 'CGST Rate%', '11': 'CGST Amnt.', '12': 'SGST Rate%',
        '13': 'SGST Amnt.',
    }

    final_table = []
    current_type = 'Part'  # Default section is 'Part'

    # 3. Find the start of the data rows by locating the specific header.
    data_start_index = -1
    for i, row in enumerate(all_rows):
        val0 = row.get('0', '').strip()
        val1 = row.get('1', '').strip()
        # The header is identified by 'Sr.' and 'Part No/Lab' in the first two cells.
        if ('Sr.' in val0 or 'Sr.No.' in val0) and 'Part No/Lab' in val1:
            # Data rows begin two lines after this header.
            data_start_index = i + 2
            break

    if data_start_index == -1:
        # No valid Mahindra table header found.
        return []

    # 4. Process all subsequent rows from the identified starting point.
    for i in range(data_start_index, len(all_rows)):
        row = all_rows[i]

        # Detect the start of the 'Labour' section.
        if 'Labour :' in str(row.get('1', '')):
            current_type = 'Labour'
            continue  # Skip the "Labour :" line itself.

        # Stop processing at the end of the table (summary rows).
        if 'Sub Total' in str(row.get('1', '')):
            break

        # 5. Identify and validate a row as a data row.
        sr_no_raw = row.get('0', '').strip()
        sr_no_cleaned = ''
        is_data_row = False

        if sr_no_raw:
            if sr_no_raw.isdigit():
                is_data_row = True
                sr_no_cleaned = sr_no_raw
            # Handle OCR errors where "Part :1" is merged in the first cell.
            elif sr_no_raw.lower().startswith('part') and ':' in sr_no_raw:
                potential_num = sr_no_raw.split(':')[-1].strip()
                if potential_num.isdigit():
                    is_data_row = True
                    sr_no_cleaned = potential_num

        # 6. If it's a valid data row, convert it to the key-value format.
        if is_data_row:
            new_row = {}
            new_row[HEADER_MAP['0']] = sr_no_cleaned  # Add cleaned "Sr. No."

            # Map the rest of the columns using the hardcoded header.
            for key, header_name in HEADER_MAP.items():
                if key == '0': continue  # Already handled.

                cell_value = row.get(key, '').strip()
                if cell_value:
                    new_row[header_name] = cell_value

            if new_row:
                new_row['Type'] = current_type
                final_table.append(new_row)

    if final_table:
        processed_tables.append(final_table)

    return processed_tables