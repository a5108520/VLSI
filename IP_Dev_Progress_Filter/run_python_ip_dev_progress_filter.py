import pandas as pd
import os
import re
import argparse
from openpyxl import load_workbook, Workbook
from openpyxl.utils.dataframe import dataframe_to_rows
from openpyxl.utils import get_column_letter
from copy import copy

def make_unique_columns(cols):
    seen = {}
    new_cols = []
    for col in cols:
        if col not in seen:
            seen[col] = 0
            new_cols.append(col)
        else:
            seen[col] += 1
            new_cols.append(f"{col}_{seen[col]}")
    return new_cols

def sanitize_sheet_name(name):
    invalid_chars = r'[:\\/*?\[\]]'
    name = re.sub(invalid_chars, '', name)
    return name[:31]

def normalize_hier_name(name):
    name = name.strip().lower()
    name = re.sub(r'^\d+_', '', name) # remove leading digits + underscore
    return name

def normalize_version_name(name):
    """
    Normalize hierarchy name by extracting the version part, ignoring prefixes, and padding with .0 if necessary.
    """
    if not name:
        return None
    # Remove prefix letters
    name = re.sub(r'^\D*', '', name).strip()  # remove leading \w*
    # Extract version-like string: digits(.digits)*
    match = re.match(r'(\d+(?:\.\d+){0,2})', name)
    if not match:
        return None
    ver = match.group(1)
    parts = ver.split('.')
    while len(parts) < 3:
        parts.append('0')
    return '.'.join(parts)

def version_to_tuple(v):
    """
    Convert normalized version string to tuple for comparison.
    """
    if not v:
        return None
    parts = v.split('.')
    if len(parts) != 3:
        return None
    try:
        return tuple(int(p) for p in parts)
    except ValueError:
        return None

def parse_version_values(cell_value):
    """
    Parse hierarchy values from cell, handling complex patterns.
    """
    if pd.isna(cell_value):
        return None
    original = str(cell_value)
    cleaned = re.sub(r'\s*\([^)]*\)', '', original).strip()  # remove trailing (comment)
    lowered = cleaned.lower()
    
    # Check for 'or later'
    if 'or later' in lowered:
        min_ver_raw = lowered.split('or later')[0].strip()
        min_ver = normalize_version_name(min_ver_raw)
        if min_ver:
        #    return {'type': 'or_later', 'min_ver': min_ver}
              return {'type': 'single', 'ver': min_ver}
        return None
    # Check for '->'
    if '->' in lowered:
        parts = [p.strip() for p in lowered.split('->')]
        if len(parts) == 2:
            start = normalize_version_name(parts[1])
            end = normalize_version_name(parts[1])
            if start and end:
                return {'type': 'range', 'start': start, 'end': end}
        return None
    # Check for ' or '
    if ' or ' in lowered:
        parts = [p.strip() for p in lowered.split(' or ')]
        vers = [normalize_version_name(p) for p in parts if normalize_version_name(p)]
        if vers:
            return {'type': 'multiple', 'vers': vers}
        return None
        
     # Check for ' and '
    if ' and ' in lowered:
        parts = [p.strip() for p in lowered.split(' and ')]
        vers = [normalize_version_name(p) for p in parts if normalize_version_name(p)]
        if vers:
            return {'type': 'multiple', 'vers': vers}
        return None
    
    # Default split
    raw_parts = re.split(r'[;,/\\\n]+', cleaned)
    vers = [normalize_version_name(p.strip()) for p in raw_parts if p.strip() and normalize_version_name(p.strip())]
    if vers:
        if len(vers) == 1:
            return {'type': 'single', 'ver': vers[0]}
        else:
            return {'type': 'multiple', 'vers': vers}
    return None

def load_and_clean_sheets(file_path, skip_sheets):
    sheets = pd.read_excel(file_path, sheet_name=None, header=None)
    cleaned_sheets = {}
    for sheet_name, df in sheets.items():
        if sheet_name in skip_sheets:
            continue
        header_row_idx = df[df.apply(
            lambda row: row.astype(str).str.strip().str.lower().eq("impact hier").any(),
            axis=1
        )].index
        if header_row_idx.empty:
            continue
        header_row_idx = header_row_idx[0]
        df.columns = df.iloc[header_row_idx].astype(str).str.strip()
        df.columns = make_unique_columns(df.columns)
        df = df.iloc[header_row_idx + 1:].reset_index(drop=True)
        cleaned_sheets[sheet_name] = df
    return cleaned_sheets

def copy_header_rows(ws_src, ws_dst, header_row_idx):
    for row_idx in range(1, header_row_idx + 2): # 1-based indexing in openpyxl
        src_row = ws_src[row_idx]
        for cell in src_row:
            col_idx = cell.column
            new_cell = ws_dst.cell(row=row_idx, column=col_idx, value=cell.value)
            if hasattr(cell, 'font') and cell.font:
                new_cell.font = copy(cell.font)
            if hasattr(cell, 'fill') and cell.fill:
                new_cell.fill = copy(cell.fill)
            if hasattr(cell, 'border') and cell.border:
                new_cell.border = copy(cell.border)
            if hasattr(cell, 'alignment') and cell.alignment:
                new_cell.alignment = copy(cell.alignment)
            if hasattr(cell, 'number_format') and cell.number_format:
                new_cell.number_format = cell.number_format
            if hasattr(cell, 'protection') and cell.protection:
                new_cell.protection = copy(cell.protection)
            if hasattr(cell, 'hyperlink') and cell.hyperlink:
                new_cell._hyperlink = cell.hyperlink
            if hasattr(cell, 'comment') and cell.comment:
                new_cell.comment = cell.comment
        if row_idx == 1:
            for cell in src_row:
                col_letter = get_column_letter(cell.column)
                if col_letter in ws_src.column_dimensions:
                    ws_dst.column_dimensions[col_letter].width = ws_src.column_dimensions[col_letter].width

def adjust_formula_ranges(formula, start_data_row, data_rows_count):
    pattern = r'([A-Z]+)(\d+):([A-Z]+)(\d+)'
    def replacer(match):
        col1, row1, col2, row2 = match.groups()
        new_row2 = start_data_row + data_rows_count - 1
        if col1 == col2 and int(row2) >= int(row1):
            return f"{col1}{row1}:{col2}{new_row2}"
        else:
            return match.group(0)
    return re.sub(pattern, replacer, formula)

def write_df_with_header_and_adjust_formula(wb_out, ws_ref, header_row_idx, df, sheet_name):
    ws = wb_out.create_sheet(title=sanitize_sheet_name(sheet_name))
    copy_header_rows(ws_ref, ws, header_row_idx)
    start_row = header_row_idx + 2
    data_rows_count = df.shape[0]
    for r_idx, row in enumerate(dataframe_to_rows(df, index=False, header=False), start=start_row):
        for c_idx, value in enumerate(row, start=1):
            ws.cell(row=r_idx, column=c_idx, value=value)
    # Adjust formulas in header rows to adapt ranges to data_rows_count
    for row_idx in range(1, header_row_idx + 2):
        for cell in ws[row_idx]:
            if cell.data_type == 'f' and cell.value:
                new_formula = adjust_formula_ranges(cell.value, start_row, data_rows_count)
                if new_formula != cell.value:
                    cell.value = new_formula

def filter_by_hierarchy_with_header(file_path, skip_sheets, filter_column="Impact hier", ref_sheet_name="DBG_GPU_SEC"):
    """
    Filter rows based on values in a given column (default 'Impact hier'),
    group by normalized hierarchy values, and write to separate sheets with headers copied.
   
    Args:
        file_path: input Excel file path
        skip_sheets: set of sheet names to skip
        filter_column: column name to filter/group by (was 'Impact hier')
        ref_sheet_name: reference sheet for headers and formulas
    """
    cleaned_sheets = load_and_clean_sheets(file_path, skip_sheets)
    filter_column_lower = filter_column.strip().lower()
    filter_column_normalized = re.sub(r'\s+', '_', filter_column_lower)
    undefined_pattern = re.compile(r'^[\?\-]+$')
    is_version_column = filter_column_lower == 'target ct sim'
    
    hier_map = {}
    all_rows = []
    undefined_rows = []
    
    if is_version_column:
        # First pass: collect all possible versions
        all_possible_versions = set()
        for df in cleaned_sheets.values():
            matching_cols = [col for col in df.columns if col.strip().lower() == filter_column_lower]
            if not matching_cols:
                continue
            col_name = matching_cols[0]
            for idx, cell_value in df[col_name].items():
                if pd.isna(cell_value):
                    continue
                hier_values_raw = re.split(r'[;,/\\\n]+', str(cell_value))
                hier_values = [p.strip().lower() for p in hier_values_raw if p.strip()]
                if any(hv == "all" for hv in hier_values):
                    continue
                if any(undefined_pattern.match(hv) for hv in hier_values):
                    continue
                parsed = parse_version_values(cell_value)
                
                if parsed:
                    if parsed['type'] == 'single':
                        all_possible_versions.add(parsed['ver'])
                    elif parsed['type'] == 'multiple':
                        all_possible_versions.update(parsed['vers'])
                    elif parsed['type'] == 'range':
                        all_possible_versions.add(parsed['start'])
                        all_possible_versions.add(parsed['end'])
                    elif parsed['type'] == 'or_later':
                        all_possible_versions.add(parsed['min_ver'])
                
        # Second pass: build hier_map, all_rows, undefined_rows
        for df in cleaned_sheets.values():
            matching_cols = [col for col in df.columns if col.strip().lower() == filter_column_lower]
            if not matching_cols:
                continue
            col_name = matching_cols[0]
            for idx, cell_value in df[col_name].items():
                if pd.isna(cell_value):
                    continue
                row_df = df.loc[[idx]].copy()
                hier_values_raw = re.split(r'[;,/\\\n]+', str(cell_value))
                hier_values = [p.strip().lower() for p in hier_values_raw if p.strip()]
                if any(hv == "all" for hv in hier_values):
                    all_rows.append(row_df)
                    continue
                if any(undefined_pattern.match(hv) for hv in hier_values):
                    undefined_rows.append(row_df)
                    continue
                parsed = parse_version_values(cell_value)
                if not parsed:
                    continue
                target_vers = set()
                if parsed['type'] == 'single':
                    target_vers.add(parsed['ver'])
                elif parsed['type'] == 'multiple':
                    target_vers.update(parsed['vers'])
                elif parsed['type'] == 'range':
                    start_t = version_to_tuple(parsed['start'])
                    end_t = version_to_tuple(parsed['end'])
                    if start_t is None or end_t is None:
                        continue
                    for v in all_possible_versions:
                        vt = version_to_tuple(v)
                        if vt is not None and start_t <= vt <= end_t:
                            target_vers.add(v)
                elif parsed['type'] == 'or_later':
                    min_t = version_to_tuple(parsed['min_ver'])
                    if min_t is None:
                        continue
                    for v in all_possible_versions:
                        vt = version_to_tuple(v)
                        if vt is not None and vt >= min_t:
                            target_vers.add(v)
                for hier_val in target_vers:
                    if hier_val not in hier_map:
                        hier_map[hier_val] = []
                    hier_map[hier_val].append(row_df)
    else:
        # Original logic for non-version columns
        for df in cleaned_sheets.values():
            matching_cols = [col for col in df.columns if col.strip().lower() == filter_column_lower]
            if not matching_cols:
                continue
            col_name = matching_cols[0]
            for idx, cell_value in df[col_name].items():
                if pd.isna(cell_value):
                    continue
                hier_values_raw = re.split(r'[;,/\\\n]+', str(cell_value))
                hier_values = [p.strip().lower() for p in hier_values_raw if p.strip()]
                if any(hv == "all" for hv in hier_values):
                    all_rows.append(df.loc[[idx]].copy())
                    continue
                if any(undefined_pattern.match(hv) for hv in hier_values):
                    undefined_rows.append(df.loc[[idx]].copy())
                    continue
                normalized_hiers = [normalize_hier_name(hv) for hv in hier_values]
                for hier_val in normalized_hiers:
                    if hier_val not in hier_map:
                        hier_map[hier_val] = []
                    hier_map[hier_val].append(df.loc[[idx]].copy())
    
    # Prepare output file
    base, ext = os.path.splitext(file_path)
    output_file = f"{base}_{filter_column_normalized}{ext}"
    wb_input = load_workbook(file_path, data_only=False)
    if ref_sheet_name not in wb_input.sheetnames:
        print(f"Reference sheet '{ref_sheet_name}' not found in {file_path}")
        return
    ws_ref = wb_input[ref_sheet_name]
    # Detect header row by filter_column
    header_row_idx = None
    filter_column_lower_ref = filter_column.strip().lower()
    for row in ws_ref.iter_rows(min_row=1, max_row=50):
        for cell in row:
            if cell.value and str(cell.value).strip().lower() == filter_column_lower_ref:
                header_row_idx = cell.row
                break
        if header_row_idx:
            break
    if not header_row_idx:
        print(f"Header row with '{filter_column}' not found in reference sheet")
        return
    wb_out = Workbook()
    default_sheet = wb_out.active
    wb_out.remove(default_sheet)
    # Write per hierarchy
    sort_key = version_to_tuple if is_version_column else None
    for hier_val in sorted(hier_map.keys(), key=sort_key):
        hier_rows = hier_map[hier_val]
        dataframes_to_write = hier_rows.copy()
        if all_rows:
            dataframes_to_write.append(pd.concat(all_rows, ignore_index=True))
        combined_df = pd.concat(dataframes_to_write, ignore_index=True).drop_duplicates().fillna("")
        write_df_with_header_and_adjust_formula(wb_out, ws_ref, header_row_idx, combined_df, hier_val)
    # Write undefined rows
    if undefined_rows:
        dfs = [pd.concat(undefined_rows, ignore_index=True)]
        if all_rows:
            dfs.append(pd.concat(all_rows, ignore_index=True))
        combined_undefined_df = pd.concat(dfs, ignore_index=True).drop_duplicates().fillna("")
        write_df_with_header_and_adjust_formula(wb_out, ws_ref, header_row_idx, combined_undefined_df, "Undefined")
    wb_out.save(output_file)
    print(f"Filtered data by '{filter_column}' with headers saved to {output_file}")

def filter_by_field(file_path, filter_field, filter_value, skip_sheets, ref_sheet_name="DBG_GPU_SEC"):
    cleaned_sheets = load_and_clean_sheets(file_path, skip_sheets)
    matching_rows = []
    filter_field_lower = filter_field.strip().lower()
    filter_value_lower = filter_value.strip().lower()
    for sheet_name, df in cleaned_sheets.items():
        matching_cols = [col for col in df.columns if col.strip().lower() == filter_field_lower]
        if not matching_cols:
            continue
        col_name = matching_cols[0]
        match_df = df[df[col_name].astype(str).str.lower().str.contains(filter_value_lower, na=False)].copy()
        if not match_df.empty:
            matching_rows.append(match_df)
    if not matching_rows:
        print(f"No rows with '{filter_value}' in column '{filter_field}' found.")
        return
    result_df = pd.concat(matching_rows, ignore_index=True).fillna("")
    wb_input = load_workbook(file_path, data_only=False)
    if ref_sheet_name not in wb_input.sheetnames:
        print(f"Reference sheet '{ref_sheet_name}' not found in {file_path}, skipping header copying.")
        base, ext = os.path.splitext(file_path)
        output_file = f"{base}_{filter_value}{ext}"
        with pd.ExcelWriter(output_file) as writer:
            result_df.to_excel(writer, index=False, sheet_name=filter_value[:31])
        print(f"Filtered data saved to {output_file} without header copy.")
        return
    ws_ref = wb_input[ref_sheet_name]
    header_row_idx = None
    for row in ws_ref.iter_rows(min_row=1, max_row=50):
        for cell in row:
            if cell.value and str(cell.value).strip().lower() == "impact hier":
                header_row_idx = cell.row
                break
        if header_row_idx:
            break
    if not header_row_idx:
        print("Header row with 'impact hier' not found in reference sheet, skipping header copy.")
        base, ext = os.path.splitext(file_path)
        output_file = f"{base}_{filter_value}{ext}"
        with pd.ExcelWriter(output_file) as writer:
            result_df.to_excel(writer, index=False, sheet_name=filter_value[:31])
        print(f"Filtered data saved to {output_file} without header copy.")
        return
    base, ext = os.path.splitext(file_path)
    output_file = f"{base}_{filter_value}{ext}"
    wb_out = Workbook()
    default_sheet = wb_out.active
    wb_out.remove(default_sheet)
    write_df_with_header_and_adjust_formula(wb_out, ws_ref, header_row_idx, result_df, filter_value[:31])
    wb_out.save(output_file)
    print(f"Filtered data saved to {output_file} with header copy and formula adjustment.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", required=True, help="Path to Excel file")
    parser.add_argument("--filter_field", help="Field name to filter by")
    parser.add_argument("--filter_value", help="Value to filter")
    parser.add_argument("--filter_by_hier", choices=["yes", "no"], default="no", help="Enable hierarchy-based filtering")
    parser.add_argument("--ref_sheet", default="DBG_GPU_SEC", help="Reference sheet for header and formulas")
    args = parser.parse_args()
    skip_sheets = {"<IP>", "<How to fill>", "X5Hv2_IP_dev_process"}
    if args.filter_by_hier.lower() == "yes":
        filter_by_hierarchy_with_header(args.file, skip_sheets, 'Impact hier', args.ref_sheet)
        filter_by_hierarchy_with_header(args.file, skip_sheets, 'Target CT sim', args.ref_sheet)
    if args.filter_field and args.filter_value:
        filter_by_field(args.file, args.filter_field, args.filter_value, skip_sheets, args.ref_sheet)