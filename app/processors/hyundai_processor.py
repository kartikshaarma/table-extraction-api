# processors/hyundai_processor.py

from .utils import is_valid_row, convert_to_key_value_format

def process(tables):
    """
    Processes tables for Hyundai and Kia formats.

    This function identifies and separates parts and labour tables based on
    distinct headers ("Seq." for parts, "Labour Detail" for labour). It then
    combines them into a single, unified table, creating a 'labour_cost'
    column and ensuring a continuous sequence of item numbers.

    Args:
        tables (list): A list of tables, where each table is a list of
                       row dictionaries.

    Returns:
        list: A list containing a single processed table in a
              key-value format.
    """
    processed_tables = []
    combined_table = []

    parts_header_row = None
    parts_rows = []
    labour_header_row = None
    labour_rows = []

    # Find the parts table (table with "Seq." header) and labour table
    for table in tables:
        for i, row in enumerate(table):
            # --- Identify Parts Table Header ---
            # Look for "Seq." in the first cell and "Part Description" to identify headers
            if row.get('0') == 'Seq.' and 'Part Description' in row.get('1', ''):
                parts_header_row = row
                # Extract all subsequent rows until a labour section is found
                for j in range(i + 1, len(table)):
                    if table[j].get('0') == 'Labour Detail' or 'Labour Description' in table[j].get('1', ''):
                        break
                    if is_valid_row(table[j]):
                        parts_rows.append(table[j])
                break # Stop searching this table once the parts header is found

            # --- Identify Labour Table Header ---
            # Look for "Labour Detail" or "Labour Description"
            if row.get('0') == 'Labour Detail':
                # The next row should be the header for the labour table
                if i + 1 < len(table):
                    labour_header_row = table[i + 1]
                    # Extract all subsequent rows until the totals section
                    for j in range(i + 2, len(table)):
                        if not any(table[j].values()) or 'Total Amt:' in table[j].get('0', ''):
                            break
                        labour_rows.append(table[j])

            elif 'Labour Description' in row.get('1', ''):
                # The current row is the header for the labour table
                if i + 1 < len(table):
                    labour_header_row = row
                    # Extract all subsequent rows until the totals section
                    for j in range(i + 1, len(table)):
                        if not any(table[j].values()) or 'Total Amt:' in table[j].get('0', ''):
                            break
                        labour_rows.append(table[j])
                break # Stop searching this table once the labour header is found

    # --- Process and Combine Tables ---
    if parts_header_row:
        # Add a "labour_cost" column to the header for the final unified table
        modified_header = parts_header_row.copy()
        modified_header['labour_cost'] = 'Labour Cost'

        if parts_rows:
            parts_table = convert_to_key_value_format(modified_header, parts_rows)
            combined_table.extend(parts_table)

    # Merge labour rows into the combined table with continuous sequence numbers
    if labour_header_row and labour_rows and combined_table:
        # Get the last sequence number from the parts table
        last_seq = 0
        if combined_table:
            # Safely find the maximum sequence number
            seq_numbers = [int(row['Seq.']) for row in combined_table if 'Seq.' in row and row['Seq.'].isdigit()]
            if seq_numbers:
                last_seq = max(seq_numbers)

        # Process each labour row and add it to the combined table
        for row in labour_rows:
            new_row = {}
            last_seq += 1
            new_row['Seq.'] = str(last_seq)

            # Map labour description to the 'Part Description' column
            labour_desc = row.get('1', '')
            part_desc_key = next((k for k, v in parts_header_row.items() if 'Part Description' in v), '1')
            new_row[parts_header_row[part_desc_key]] = labour_desc

            # Map the labour amount to the new 'labour_cost' column
            labour_amount = row.get('5', '0')
            new_row['labour_cost'] = labour_amount

            # Fill in other columns with empty strings for consistency
            for key, value in parts_header_row.items():
                if key not in ['0', '1'] and value not in new_row:
                    new_row[value] = ''

            combined_table.append(new_row)

    if combined_table:
        processed_tables.append(combined_table)

    return processed_tables