import pandas as pd
import logging
from .base import BaseDocumentParser

logger = logging.getLogger('enterprise')

class CSVParser(BaseDocumentParser):
    """
    Concrete parser extracting records from CSV files. Resolves encodings
    and handles missing values.
    """
    def parse(self, file_path, max_records=None):
        from common.constants import PREVIEW_MAX_RECORDS, PREVIEW_MAX_TEXT_BYTES, MAX_CSV_ROWS
        record_limit = MAX_CSV_ROWS if max_records == 0 else (max_records if max_records is not None else PREVIEW_MAX_RECORDS)

        encodings = ['utf-8-sig', 'utf-8', 'latin-1', 'cp1252']
        detected_encoding = None
        total_rows = 0
        total_cols = 0
        headers = []
        preview_frames = []
        preview_rows_collected = 0

        # 1. Encoding Detection & Streaming Chunked Read (avoids loading entire CSV into RAM)
        for encoding in encodings:
            try:
                chunk_iter = pd.read_csv(file_path, encoding=encoding, chunksize=5000)
                first_chunk = True
                for chunk in chunk_iter:
                    if first_chunk:
                        headers = [str(col) for col in chunk.columns]
                        total_cols = len(chunk.columns)
                        first_chunk = False

                    chunk_len = len(chunk)
                    total_rows += chunk_len

                    if preview_rows_collected < record_limit and chunk_len > 0:
                        needed = record_limit - preview_rows_collected
                        slice_df = chunk.iloc[:needed]
                        preview_frames.append(slice_df)
                        preview_rows_collected += len(slice_df)

                if first_chunk:
                    # File had headers only or was empty
                    empty_df = pd.read_csv(file_path, encoding=encoding, nrows=0)
                    headers = [str(col) for col in empty_df.columns]
                    total_cols = len(empty_df.columns)

                detected_encoding = encoding
                break
            except (UnicodeDecodeError, ValueError):
                total_rows = 0
                total_cols = 0
                headers = []
                preview_frames = []
                preview_rows_collected = 0
                continue

        if detected_encoding is None:
            raise ValueError(f"Could not decode CSV file using standard encodings: {encodings}")

        try:
            # 2. Null Value handling & Memory-Safe Preview Extraction
            if preview_frames:
                df_preview = pd.concat(preview_frames, ignore_index=True)
                df_clean = df_preview.astype(object).where(pd.notnull(df_preview), None)
                records = df_clean.to_dict(orient='records')
            else:
                records = []
            
            # Reconstruct plaintext representation (capped to PREVIEW_MAX_TEXT_BYTES)
            all_text_elements = []
            text_size = 0
            for row in records:
                row_values = [str(val) for val in row.values() if val is not None]
                if row_values:
                    line_str = " | ".join(row_values)
                    all_text_elements.append(line_str)
                    text_size += len(line_str)
                    if text_size > PREVIEW_MAX_TEXT_BYTES:
                        all_text_elements.append("... [preview content truncated due to file size]")
                        break
                    
            full_text = "\n".join(all_text_elements)
            
            return {
                "content": full_text,
                "structured_data": {
                    "records": records,
                    "preview_truncated": total_rows > PREVIEW_MAX_RECORDS,
                    "total_records": total_rows
                },
                "metadata": {
                    "encoding": detected_encoding,
                    "row_count": total_rows,
                    "column_count": total_cols,
                    "headers": headers,
                    "preview_row_count": len(records)
                },
                "parser_type": "CSV",
                "processing_status": "PARSED"
            }
            
        except Exception as e:
            logger.error(f"Failed parsing CSV file at {file_path}: {str(e)}", exc_info=True)
            raise e
