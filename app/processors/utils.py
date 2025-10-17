# processors/utils.py

def is_valid_row(row):
    """
    Checks if a row contains meaningful data.

    It filters out:
    - Completely empty rows.
    - Rows that are likely to be summary footers (e.g., containing "Total").

    Args:
        row (dict): A dictionary representing a table row, with column
                    indices as keys.

    Returns:
        bool: True if the row is considered a valid data row, False otherwise.
    """
    # A row is invalid if all its values are empty strings or None.
    if not any(row.values()):
        return False

    # A row is invalid if it appears to be a summary row.
    if 'Total' in row.get('0', ''):
        return False

    return True


def convert_to_key_value_format(header_row, data_rows):
    """
    Converts a list of indexed rows to a key-value format using a header row.

    Args:
        header_row (dict): A dictionary representing the header, where keys are
                           column indices (e.g., '0', '1') and values are the
                           header names (e.g., 'Seq.', 'Part Description').
        data_rows (list): A list of dictionaries, where each dictionary is a
                          data row with indexed keys.

    Returns:
        list: A list of dictionaries, where each dictionary represents a row
              with descriptive keys based on the header. Unmapped columns
              retain their original indexed keys.
    """
    result = []

    # Create a clean mapping from column index to header name.
    header_map = {idx: value for idx, value in header_row.items() if value}

    # Convert each data row using the header map.
    for row in data_rows:
        new_row = {}
        for idx, value in row.items():
            # If the column index has a corresponding header, use the header name as the key.
            if idx in header_map:
                new_row[header_map[idx]] = value
            # Otherwise, keep the original indexed key for unmapped columns.
            else:
                new_row[idx] = value
        result.append(new_row)

    return result