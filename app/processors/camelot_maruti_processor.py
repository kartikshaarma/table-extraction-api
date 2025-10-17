# processors/camelot_maruti_processor.py
import camelot
import pandas as pd
from collections import OrderedDict

def _process_tables(tables):
    """
    Identifies table types based on headers and S.No. resets, then applies
    specific parsing logic to produce a single, uniform data table.
    """
    final_table = []
    
    # --- State Machine variables ---
    section_order = ['PARTS', 'LABOUR', 'PAINT', 'OTHER_PAINT', 'MISC']
    current_section_index = 0
    last_s_no = 0

    # --- Header keywords for section verification ---
    SECTION_HEADER_HINTS = {
        'PARTS': ['mrp', 'part no', 'claimed value'],
        'LABOUR': ['total labor', 'labor cost', 'denting'],
        'PAINT': ['paint type', 'sub model', 'price'],
        'OTHER_PAINT': ['deprication price', 'total cost', 'description'],
        'MISC': ['cost', 'description']
    }

    # --- Define separate headers and column mappings for each section ---
    PARTS_HEADERS = ['S.No.', 'Type', 'Part No.', 'Part Desc.', 'MRP', 'Depreciation %', 'Quantity', 'Total', 'Claimed Value', 'Service Type']
    LABOUR_HEADERS = ['S.No.', 'Type', 'Part No.', 'Part Desc.', 'Quantity', 'Service Type', 'Labor Cost/Hours', 'R and R', 'Labor Code', 'Labor Desc', 'No. Of Hours', 'Total Hours', 'Denting Hours', 'Denting Labor', 'Total Labor Cost']
    PAINT_HEADERS = ['S.No.', 'Type', 'Description', 'Sub Model', 'PRICE', 'Paint %', 'Paint Type', 'Total Cost', 'Deprication Price']
    OTHER_PAINT_HEADERS = ['S.No.', 'Type', 'Description', 'Total Cost', 'Deprication Price']
    MISC_HEADERS = ['S.No.', 'Type', 'Description', 'Cost']

    # --- Create a MASTER list of all possible headers for a uniform schema ---
    ALL_HEADERS = list(OrderedDict.fromkeys(PARTS_HEADERS + LABOUR_HEADERS + PAINT_HEADERS + OTHER_PAINT_HEADERS + MISC_HEADERS))

    # Pre-process all rows to have access to the parent DataFrame for header checks
    all_rows_with_context = [{'row': row, 'df': table.df} for table in tables if not table.df.empty for index, row in table.df.iterrows()]

    for item in all_rows_with_context:
        row, df = item['row'], item['df']
        s_no_str = str(row.get(0, '')).strip()
        
        # Proactively check for section headers, which don't start with a number
        row_text_lower = ' '.join(str(v).lower().replace('\n', ' ') for v in row)
        if 'estimation detail' in row_text_lower:
            if 'part' in row_text_lower: current_section_index = section_order.index('PARTS')
            elif 'labour' in row_text_lower: current_section_index = section_order.index('LABOUR')
            elif 'paint' in row_text_lower: current_section_index = section_order.index('PAINT')
            elif 'miscellaneous' in row_text_lower: current_section_index = section_order.index('MISC')
            last_s_no = 0 # Reset S.No. tracker when a header is explicitly found
            continue

        if not s_no_str.isdigit():
            continue
        
        current_s_no = int(s_no_str)

        # --- Section Change Detection via S.No. reset (with header verification) ---
        if current_s_no <= last_s_no and last_s_no != 0:
            header_text = ' '.join(str(v).lower().replace('\n', ' ') for v in df.iloc[0])
            found_match = False
            for i in range(current_section_index + 1, len(section_order)):
                next_section_type = section_order[i]
                keywords = SECTION_HEADER_HINTS.get(next_section_type, [])
                if all(keyword in header_text for keyword in keywords):
                    current_section_index = i
                    found_match = True
                    break
            if not found_match:
                current_section_index += 1

        if current_section_index >= len(section_order): break
        current_section = section_order[current_section_index]

        # --- Initialize EVERY row with ALL possible headers for a uniform structure ---
        new_row = OrderedDict.fromkeys(ALL_HEADERS, '')
        new_row['S.No.'] = s_no_str
        
        if current_section == 'PARTS':
            new_row['Type'] = 'Part'
            new_row['Quantity'] = str(row.get(5, '1')).strip()
            new_row['Service Type'] = str(row.get(8, '')).strip()
            part_no_raw = str(row.get(1, '')).replace('\n', ' ').strip()
            if part_no_raw: new_row['Part No.'] = part_no_raw.split()[0]
            new_row['Part Desc.'] = str(row.get(2, '')).replace('\n', ' ').strip()
            mrp_parts = str(row.get(3, '')).split()
            if mrp_parts:
                new_row['MRP'] = mrp_parts[0]
                new_row['Depreciation %'] = mrp_parts[1] if len(mrp_parts) > 1 else str(row.get(4, '')).strip()
            total_val = str(row.get(6, '')).replace('\n', ' ').strip()
            claimed_val = str(row.get(7, '')).replace('\n', ' ').strip()
            total_parts = total_val.split()
            new_row['Total'] = total_parts[0] if total_parts else total_val
            new_row['Claimed Value'] = total_parts[1] if len(total_parts) > 1 else claimed_val
        
        elif current_section == 'LABOUR':
            new_row['Type'] = 'Labour'
            labour_map = {0: 'S.No.', 1: 'Part No.', 2: 'Part Desc.', 3: 'Quantity', 4: 'Service Type', 5: 'Labor Cost/Hours', 6: 'R and R', 7: 'Labor Code', 8: 'Labor Desc', 9: 'No. Of Hours', 10: 'Total Hours', 11: 'Denting Hours', 12: 'Denting Labor'}
            for col_idx, key in labour_map.items():
                new_row[key] = str(row.get(col_idx, '')).replace('\n', ' ').strip()
            new_row['Total Labor Cost'] = (str(row.get(14, '')).strip() or str(row.get(13, '')).strip())

        elif current_section == 'PAINT':
            new_row['Type'] = 'Paint'
            paint_map = { 0: 'S.No.', 1: 'Description', 2: 'Sub Model', 3: 'PRICE', 4: 'Paint %', 5: 'Paint Type', 6: 'Total Cost', 7: 'Deprication Price' }
            for col_idx, key in paint_map.items():
                new_row[key] = str(row.get(col_idx, '')).replace('\n', ' ').strip()

        elif current_section == 'OTHER_PAINT':
            new_row['Type'] = 'Other Paint'
            other_paint_map = {0: 'S.No.', 1: 'Description', 2: 'Total Cost', 3: 'Deprication Price'}
            for col_idx, key in other_paint_map.items():
                new_row[key] = str(row.get(col_idx, '')).replace('\n', ' ').strip()

        elif current_section == 'MISC':
            new_row['Type'] = 'Misc'
            misc_map = {0: 'S.No.', 1: 'Description', 2: 'Cost'}
            for col_idx, key in misc_map.items():
                new_row[key] = str(row.get(col_idx, '')).replace('\n', ' ').strip()
        
        final_table.append(dict(new_row))
        last_s_no = current_s_no

    return [final_table] if final_table else []

def run(pdf_path):
    """
    Main function to run the Camelot extraction and processing for a Maruti PDF.
    """
    try:
        tables = camelot.read_pdf(pdf_path, flavor='lattice', pages='all', line_scale=40)
        processed_tables = _process_tables(tables)
        
        return {
            "state": "SUCCESS",
            "source": "Camelot",
            "result": { "tables": processed_tables }
        }
    except Exception as e:
        raise Exception(f"Camelot processing failed: {str(e)}")