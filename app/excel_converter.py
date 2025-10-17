import pandas as pd
import json
import os

def excel_to_json_format(excel_file, output_file=None):
    """
    Convert an Excel file to the specific JSON format with proper table structure
    
    Parameters:
    - excel_file: Path to the Excel file
    - output_file: Path to save the JSON output (optional)
    
    Returns:
    - JSON formatted data
    """
    # If no output file specified, use the same name as input but with .json extension
    if output_file is None:
        output_file = os.path.splitext(excel_file)[0] + ".json"
    
    # Read all sheets from the Excel file
    excel_data = pd.read_excel(excel_file, sheet_name=None, header=None)
    
    # Initialize tables list
    tables = []
    
    # Process each sheet
    for _, df in excel_data.items():
        # Skip empty DataFrames
        if df.empty:
            continue
            
        # Clean the DataFrame: remove completely empty rows and columns
        df = df.dropna(how='all').dropna(axis=1, how='all')
        
        if df.empty:
            continue
            
        # Extract the header row (first row)
        header_row = df.iloc[0].tolist()
        
        # Clean header names (remove NaN, convert to string)
        cleaned_headers = []
        for header in header_row:
            if pd.notna(header):
                cleaned_headers.append(str(header))
            else:
                cleaned_headers.append("")
        
        # Process data rows (excluding the header)
        table_data = []
        for _, row in df.iloc[1:].iterrows():
            row_dict = {}
            for i, val in enumerate(row):
                # Skip columns with empty headers
                if i >= len(cleaned_headers) or cleaned_headers[i] == "":
                    continue
                    
                # Format value appropriately
                if pd.isna(val):
                    formatted_val = ""
                elif isinstance(val, (int, float)):
                    if val == int(val):  # If it's a whole number
                        formatted_val = int(val)
                    else:
                        formatted_val = float(val)
                else:
                    formatted_val = str(val)
                
                # Use the header as the key
                row_dict[cleaned_headers[i]] = formatted_val
            
            # Only add non-empty rows
            if any(row_dict.values()):
                table_data.append(row_dict)
        
        # Add the table to the list of tables if it's not empty
        if table_data:
            tables.append(table_data)
    
    # Create the final response structure
    response = {
        "state": "SUCCESS",
        "result": {
            "tables": tables
        }
    }
    
    # # Write the result to the output file if specified
    # if output_file:
    #     with open(output_file, 'w', encoding='utf-8') as f:
    #         json.dump(response, f, indent=4)
    #     print(f"Conversion completed. Output saved to {output_file}")
    # else:
    print(f"Conversion completed")
        
    return response

if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1:
        input_file = sys.argv[1]
        output_file = sys.argv[2] if len(sys.argv) > 2 else None
        excel_to_json_format(input_file, output_file)
    else:
        print("Usage: python excel_to_json.py <excel_file> [output_json_file]")
