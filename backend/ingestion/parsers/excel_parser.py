import logging
import openpyxl
from .base import BaseDocumentParser

logger = logging.getLogger('enterprise')

class ExcelParser(BaseDocumentParser):
    """
    Concrete parser extracting tabular sheet records from Excel documents
    preserving numerical/categorical datatypes via streaming read_only openpyxl.
    """
    def parse(self, file_path, max_records=None):
        sheets_data = {}
        all_text_elements = []

        wb = None
        try:
            from common.constants import PREVIEW_MAX_RECORDS, PREVIEW_MAX_TEXT_BYTES, MAX_EXCEL_ROWS
            record_limit = MAX_EXCEL_ROWS if max_records == 0 else (max_records if max_records is not None else PREVIEW_MAX_RECORDS)
            sheet_stats = {}
            text_size = 0

            # Stream workbook in read_only mode to avoid materializing entire sheets in RAM
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            sheet_names = list(wb.sheetnames)

            for sheet in sheet_names:
                ws = wb[sheet]
                row_iter = ws.iter_rows(values_only=True)

                header_row = next(row_iter, None)
                if header_row is None:
                    sheet_stats[sheet] = {"row_count": 0, "column_count": 0}
                    sheets_data[sheet] = []
                    continue

                headers = [
                    str(h) if h is not None else f"Unnamed: {idx}"
                    for idx, h in enumerate(header_row)
                ]
                col_count = len(headers)

                records = []
                total_sheet_rows = 0
                for row in row_iter:
                    if all(v is None or (isinstance(v, str) and not v.strip()) for v in row):
                        continue
                    total_sheet_rows += 1
                    if len(records) < record_limit:
                        row_dict = {}
                        for idx, col_name in enumerate(headers):
                            val = row[idx] if idx < len(row) else None
                            row_dict[col_name] = val
                        records.append(row_dict)

                sheet_stats[sheet] = {
                    "row_count": total_sheet_rows,
                    "column_count": col_count,
                }
                sheets_data[sheet] = records

                # Reconstruct raw content text trace (capped)
                if text_size < PREVIEW_MAX_TEXT_BYTES:
                    all_text_elements.append(f"Worksheet: {sheet}")
                    for row in records:
                        row_values = [str(val) for val in row.values() if val is not None]
                        if row_values:
                            line_str = " | ".join(row_values)
                            all_text_elements.append(line_str)
                            text_size += len(line_str)
                            if text_size > PREVIEW_MAX_TEXT_BYTES:
                                all_text_elements.append("... [preview content truncated due to size]")
                                break

            full_text = "\n".join(all_text_elements)

            return {
                "content": full_text,
                "structured_data": sheets_data,
                "metadata": {
                    "sheets": sheet_names,
                    "sheet_count": len(sheet_names),
                    "sheet_stats": sheet_stats
                },
                "parser_type": "EXCEL",
                "processing_status": "PARSED"
            }

        except Exception as e:
            logger.error(f"Failed parsing Excel file at {file_path}: {str(e)}", exc_info=True)
            raise e
        finally:
            if wb is not None:
                try:
                    wb.close()
                except Exception:
                    pass
