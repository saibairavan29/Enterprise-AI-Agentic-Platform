import fitz
import pdfplumber
import logging
import os
import re
from PIL import Image
import io
from .base import BaseDocumentParser

logger = logging.getLogger('enterprise')

def configure_pytesseract():
    """
    Attempts to locate tesseract executable on Windows system if not in PATH.
    """
    try:
        import pytesseract
        import shutil
        if shutil.which("tesseract"):
            return True
        possible_paths = [
            r"C:\Users\yogeshwaran\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.expanduser(r"~\AppData\Local\Programs\Tesseract-OCR\tesseract.exe"),
            r"C:\tools\tesseract\tesseract.exe",
            os.environ.get("TESSERACT_PATH", "")
        ]
        for p in possible_paths:
            if p and os.path.exists(p):
                pytesseract.pytesseract.tesseract_cmd = p
                tess_dir = os.path.dirname(p)
                tessdata_dir = os.path.join(tess_dir, "tessdata")
                if os.path.exists(tessdata_dir):
                    os.environ["TESSDATA_PREFIX"] = tessdata_dir
                return True
    except Exception as e:
        logger.debug(f"Error configuring pytesseract: {e}")
    return False

class PDFParser(BaseDocumentParser):
    """
    Concrete parser extracting digital text, ordering pages, extracting tabular frames
    using pdfplumber, and executing page rendering OCR for scanned documents.
    """
    def parse(self, file_path):
        text_content = []
        page_texts = []
        all_tables = []
        is_scanned = False
        
        pdf_text_extracted = False
        pdf_text_length = 0
        ocr_attempted = False
        ocr_pages_attempted = 0
        ocr_success = False
        ocr_text_length = 0
        ocr_error = None
        ocr_confidences = []
        low_confidence_pages = []

        filename = os.path.basename(file_path)
        base_name, _ = os.path.splitext(filename)

        try:
            # 1. Open PyMuPDF to extract digital text & metadata
            with fitz.open(file_path) as doc:
                page_count = len(doc)
                metadata = {
                    "page_count": page_count,
                    "author": doc.metadata.get('author', '') if doc.metadata else '',
                    "title": doc.metadata.get('title', '') if doc.metadata else '',
                    "creator": doc.metadata.get('creator', '') if doc.metadata else '',
                    "subject": doc.metadata.get('subject', '') if doc.metadata else ''
                }
                
                total_chars = 0
                scanned_page_indices = []
                page_records = []
                for i in range(page_count):
                    page = doc[i]
                    txt = (page.get_text() or "").strip()
                    page_texts.append(txt)
                    text_content.append(txt)
                    total_chars += len(txt)
                    if len(txt) < 20:
                        scanned_page_indices.append(i)
                        page_records.append({
                            "document_id": None,
                            "file_name": filename,
                            "file_type": "PDF",
                            "page_number": i + 1,
                            "extraction_method": "EMPTY",
                            "extracted_text": txt,
                            "character_count": len(txt),
                            "ocr_status": "PENDING",
                            "extraction_status": "EMPTY",
                        })
                    else:
                        page_records.append({
                            "document_id": None,
                            "file_name": filename,
                            "file_type": "PDF",
                            "page_number": i + 1,
                            "extraction_method": "NATIVE_PDF",
                            "extracted_text": txt,
                            "character_count": len(txt),
                            "ocr_status": "NOT_NEEDED",
                            "extraction_status": "EXTRACTED",
                        })

                pdf_text_length = total_chars
                pdf_text_extracted = (total_chars >= 20)

                # 2. Per-page OCR fallback for fully scanned OR mixed native/scanned PDFs
                if page_count > 0 and scanned_page_indices:
                    is_scanned = (len(scanned_page_indices) == page_count)
                    ocr_attempted = True
                    ocr_pages_attempted = len(scanned_page_indices)

                    tess_available = configure_pytesseract()
                    ocr_page_count_ok = 0

                    try:
                        import pytesseract
                        from pytesseract import Output
                        for i in scanned_page_indices:
                            page = doc[i]
                            pix = page.get_pixmap(dpi=220)
                            img_data = pix.tobytes("png")
                            img = Image.open(io.BytesIO(img_data))

                            tess_txt = ""
                            page_conf = None
                            if tess_available:
                                try:
                                    tess_txt = (pytesseract.image_to_string(img) or "").strip()
                                    tdata = pytesseract.image_to_data(img, output_type=Output.DICT)
                                    confs = [
                                        float(c) for c, w in zip(tdata.get("conf", []), tdata.get("text", []))
                                        if str(w).strip() and str(c).lstrip('-').isdigit() and int(c) >= 0
                                    ]
                                    if confs:
                                        page_conf = round(sum(confs) / len(confs), 2)
                                        ocr_confidences.append(page_conf)
                                        if page_conf < 65.0:
                                            low_confidence_pages.append({"page": i + 1, "confidence": page_conf})
                                except Exception as t_err:
                                    ocr_error = str(t_err)
                                    logger.warning(f"PyTesseract execution failed on page {i + 1}: {t_err}")

                            if tess_txt:
                                ocr_page_count_ok += 1
                                page_texts[i] = tess_txt
                                text_content[i] = tess_txt
                                ocr_text_length += len(tess_txt)
                                o_stat = "LOW_CONFIDENCE" if (page_conf is not None and page_conf < 65.0) else "SUCCESS"
                                page_records[i].update({
                                    "extraction_method": "OCR",
                                    "extracted_text": tess_txt,
                                    "character_count": len(tess_txt),
                                    "ocr_status": o_stat,
                                    "ocr_confidence": page_conf,
                                    "extraction_status": "EXTRACTED",
                                })
                            else:
                                page_records[i].update({
                                    "extraction_method": "OCR" if tess_available else "EMPTY",
                                    "ocr_status": "FAILED" if ocr_error or not tess_available else "EMPTY_IMAGE",
                                    "ocr_confidence": page_conf,
                                    "extraction_status": "OCR_FAILED" if not tess_available or ocr_error else "EMPTY",
                                })

                        if ocr_page_count_ok > 0:
                            ocr_success = True
                        elif not ocr_error:
                            ocr_error = "Tesseract executable not found or image text unreadable"

                    except Exception as ocr_err:
                        ocr_error = str(ocr_err)
                        for i in scanned_page_indices:
                            if page_records[i]["extraction_status"] == "EMPTY":
                                page_records[i]["ocr_status"] = "FAILED"
                                page_records[i]["extraction_status"] = "OCR_FAILED"
                        logger.warning(f"PyMuPDF OCR fallback encountered issue: {ocr_err}")

                metadata["is_scanned"] = is_scanned
                metadata["mixed_native_scanned"] = bool(ocr_attempted and not is_scanned and pdf_text_extracted)
                metadata["empty_pages"] = [pr["page_number"] for pr in page_records if pr["extraction_status"] in ("EMPTY", "OCR_FAILED")]
                metadata["extracted_page_count"] = sum(1 for pr in page_records if pr["extraction_status"] == "EXTRACTED")
                metadata["pdf_text_extracted"] = pdf_text_extracted
                metadata["pdf_text_length"] = pdf_text_length
                metadata["ocr_attempted"] = ocr_attempted
                metadata["ocr_pages_attempted"] = ocr_pages_attempted
                metadata["ocr_success"] = ocr_success
                metadata["ocr_text_length"] = ocr_text_length
                metadata["ocr_error"] = ocr_error
                metadata["ocr_confidence"] = round(sum(ocr_confidences) / len(ocr_confidences), 2) if ocr_confidences else None
                metadata["low_confidence_pages"] = low_confidence_pages

            # 3. Open pdfplumber to extract structured tables across all pages (bounded table count)
            try:
                with pdfplumber.open(file_path) as pdf:
                    for idx in range(len(pdf.pages)):
                        page = pdf.pages[idx]
                        tables = page.extract_tables()
                        for t_idx, table in enumerate(tables, 1):
                            if table:
                                cleaned_table = [
                                    [str(cell).strip() if cell is not None else "" for cell in row]
                                    for row in table if any(cell is not None and str(cell).strip() != "" for cell in row)
                                ]
                                if cleaned_table:
                                    all_tables.append({
                                        "page": idx + 1,
                                        "table_id": f"p{idx + 1}_t{t_idx}",
                                        "extraction_method": "NATIVE_PDF",
                                        "ocr_confidence": None,
                                        "data": cleaned_table
                                    })
                            if len(all_tables) >= 200:
                                break
                        if len(all_tables) >= 200:
                            break
            except Exception as plumber_err:
                logger.debug(f"pdfplumber table extraction skipped: {plumber_err}")

            # 4. For any OCR-extracted page lacking vector tables, extract structured tables from OCR text
            if page_records and page_texts:
                pages_with_tables = {t.get("page") for t in all_tables}
                for pr in page_records:
                    p_num = pr["page_number"]
                    if pr["extraction_method"] == "OCR" and p_num not in pages_with_tables and pr["extracted_text"]:
                        ocr_tbls = self._extract_ocr_tables(pr["extracted_text"], p_num, pr.get("ocr_confidence"))
                        all_tables.extend(ocr_tbls)

            structured_records = self._tables_to_records(all_tables, filename)
            blocks = self._extract_logical_blocks(page_texts, all_tables, is_scanned, metadata.get("ocr_confidence"))

            has_text = any(b.get("content_type") in ("TEXT_BLOCK", "LIST_BLOCK", "SECTION_HEADING") for b in blocks)
            has_tables = len(all_tables) > 0
            if is_scanned:
                pdf_layout_type = "SCANNED"
            elif has_text and has_tables:
                pdf_layout_type = "MIXED_LAYOUT"
            elif has_tables:
                pdf_layout_type = "TABLE_BASED"
            else:
                pdf_layout_type = "TEXT_BASED"
            metadata["pdf_layout_type"] = pdf_layout_type

            from common.constants import PREVIEW_MAX_TEXT_BYTES
            full_text = "\n\n".join([t.strip() for t in text_content if t.strip()])
            if len(full_text) > PREVIEW_MAX_TEXT_BYTES:
                full_text = full_text[:PREVIEW_MAX_TEXT_BYTES] + "\n\n... [pdf text preview truncated due to file size]"
            
            return {
                "content": full_text,
                "structured_data": {
                    "pages": page_texts[:500],
                    "page_records": page_records[:500],
                    "tables": all_tables,
                    "records": structured_records,
                    "blocks": blocks,
                    "preview_truncated": len(page_texts) > 500
                },
                "metadata": metadata,
                "parser_type": "PDF",
                "processing_status": "PARSED"
            }

        except Exception as e:
            logger.error(f"Failed parsing PDF file at {file_path}: {str(e)}", exc_info=True)
            raise e

    def _extract_ocr_tables(self, ocr_text: str, page_num: int, ocr_confidence=None):
        """
        Extracts tabular line-item blocks from OCR text when vector table lines are absent.
        Skips summary/footer lines (Subtotal, GST, Tax, Grand Total) so line items stay isolated.
        """
        tables = []
        lines = [ln.strip() for ln in (ocr_text or "").splitlines() if ln.strip()]
        header_idx = None
        for idx, ln in enumerate(lines):
            ln_low = ln.lower()
            if (
                any(h in ln_low for h in ["item", "description", "service", "invoice"])
                and any(a in ln_low for a in ["amount", "total", "price", "qty", "quantity", "rate"])
            ):
                header_idx = idx
                break

        if header_idx is None:
            return tables

        summary_prefixes = ("subtotal", "sub-total", "sub total", "gst", "tax", "vat", "grand total", "total due", "balance", "payment terms")
        row_data = []
        # Parse header columns using multi-space split or known header tokens
        hdr_line = lines[header_idx]
        if re.search(r'\s{2,}', hdr_line):
            headers = [c.strip() for c in re.split(r'\s{2,}', hdr_line) if c.strip()]
        else:
            headers = ["Description", "Qty", "Unit Price", "Total"] if "qty" in hdr_line.lower() else ["Item", "Amount"]

        row_data.append(headers)
        for ln in lines[header_idx + 1:]:
            ln_low = ln.lower()
            if any(ln_low.startswith(sp) for sp in summary_prefixes):
                break
            # Match trailing amount/price columns on line-item rows
            m_row = re.match(r'^(.+?)\s+(\d+)\s+([$₹€£]?[\d,]+(?:\.\d+)?)\s+([$₹€£]?[\d,]+(?:\.\d+)?)$', ln)
            if m_row and len(headers) >= 4:
                row_data.append([m_row.group(1).strip(), m_row.group(2), m_row.group(3), m_row.group(4)])
                continue
            if re.search(r'\s{2,}', ln):
                cells = [c.strip() for c in re.split(r'\s{2,}', ln) if c.strip()]
                if len(cells) >= 2:
                    row_data.append(cells)

        if len(row_data) > 1:
            tables.append({
                "page": page_num,
                "table_id": f"ocr_p{page_num}_t1",
                "extraction_method": "OCR",
                "ocr_confidence": ocr_confidence,
                "data": row_data
            })
        return tables

    def _tables_to_records(self, all_tables, filename: str):
        """
        Converts extracted PDF tables into normalized row dictionaries with page, table,
        and row provenance while deduplicating repeated multi-page table headers.
        """
        records = []
        last_headers = None
        for t_idx, tbl in enumerate(all_tables or [], 1):
            data = tbl.get("data") or []
            if len(data) < 2:
                continue
            headers = [str(h).strip() or f"Column_{i}" for i, h in enumerate(data[0])]
            norm_headers = [h.lower() for h in headers]
            page_num = tbl.get("page", 1)
            table_id = tbl.get("table_id", f"t{t_idx}")
            ext_method = tbl.get("extraction_method", "NATIVE_PDF")
            ocr_conf = tbl.get("ocr_confidence")

            start_row_idx = 1
            if last_headers == norm_headers:
                # Repeated header row on continuation page
                start_row_idx = 1
            last_headers = norm_headers

            for r_offset, row in enumerate(data[start_row_idx:], 1):
                if not row or all(not str(c).strip() for c in row):
                    continue
                if [str(c).strip().lower() for c in row] == norm_headers:
                    # Skip repeated inline header rows
                    continue
                rec = {}
                for c_idx, col_name in enumerate(headers):
                    val = row[c_idx] if c_idx < len(row) else None
                    rec[col_name] = val.strip() if isinstance(val, str) else val
                rec["_meta_source_file"] = filename
                rec["_meta_page"] = page_num
                rec["_meta_table"] = table_id
                rec["_meta_row"] = r_offset
                rec["_meta_extraction_method"] = ext_method
                rec["_meta_ocr_confidence"] = ocr_conf
                records.append(rec)
        return records

    def _extract_logical_blocks(self, page_texts, all_tables, is_scanned: bool, ocr_confidence=None):
        """
        Extracts structure-aware logical blocks (SECTION_HEADING, TEXT_BLOCK, LIST_BLOCK, OCR_BLOCK)
        per page while associating paragraphs and lists with their preceding section heading.
        """
        blocks = []
        ext_method = "OCR" if is_scanned else "NATIVE_PDF"
        # Collect table cell strings per page to avoid duplicating pure table text as paragraphs
        table_tokens_by_page = {}
        for tbl in (all_tables or []):
            p = tbl.get("page", 1)
            toks = table_tokens_by_page.setdefault(p, set())
            for row in (tbl.get("data") or []):
                for cell in row:
                    c_str = str(cell or "").strip()
                    if c_str:
                        toks.add(c_str)

        for p_idx, p_txt in enumerate(page_texts or [], 1):
            lines = [ln.strip() for ln in (p_txt or "").splitlines() if ln.strip()]
            current_section = "General"
            para_buf = []
            list_buf = []
            block_seq = 0
            p_table_cells = table_tokens_by_page.get(p_idx, set())

            def _flush_para():
                nonlocal block_seq
                if para_buf:
                    block_seq += 1
                    txt = " ".join(para_buf).strip()
                    blocks.append({
                        "block_id": f"p{p_idx}_b{block_seq}",
                        "page": p_idx,
                        "section_heading": current_section,
                        "content_type": "OCR_BLOCK" if is_scanned else "TEXT_BLOCK",
                        "extraction_method": ext_method,
                        "ocr_confidence": ocr_confidence if is_scanned else None,
                        "text": txt,
                    })
                    para_buf.clear()

            def _flush_list():
                nonlocal block_seq
                if list_buf:
                    block_seq += 1
                    blocks.append({
                        "block_id": f"p{p_idx}_b{block_seq}",
                        "page": p_idx,
                        "section_heading": current_section,
                        "content_type": "LIST_BLOCK",
                        "extraction_method": ext_method,
                        "ocr_confidence": ocr_confidence if is_scanned else None,
                        "text": "\n".join(list_buf).strip(),
                    })
                    list_buf.clear()

            for ln in lines:
                if p_table_cells and ln in p_table_cells:
                    continue
                is_list_item = bool(re.match(r'^(?:[-*•]|\d+[.)])\s+', ln))
                if is_list_item:
                    _flush_para()
                    list_buf.append(ln)
                    continue

                is_heading = (
                    len(ln) <= 70
                    and not ln.endswith(('.', '!', '?', ',', ';'))
                    and '|' not in ln
                    and len(ln.split()) <= 8
                    and not re.match(r'^\d+$', ln)
                )
                if is_heading:
                    _flush_para()
                    _flush_list()
                    current_section = ln
                    block_seq += 1
                    blocks.append({
                        "block_id": f"p{p_idx}_b{block_seq}",
                        "page": p_idx,
                        "section_heading": current_section,
                        "content_type": "SECTION_HEADING",
                        "extraction_method": ext_method,
                        "ocr_confidence": ocr_confidence if is_scanned else None,
                        "text": ln,
                    })
                else:
                    _flush_list()
                    para_buf.append(ln)

            _flush_para()
            _flush_list()

        return blocks
