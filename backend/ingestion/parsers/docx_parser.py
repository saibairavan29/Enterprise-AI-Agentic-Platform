import logging
import re
import docx
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from .base import BaseDocumentParser

logger = logging.getLogger('enterprise')


class DOCXParser(BaseDocumentParser):
    """
    Concrete parser extracting paragraphs, headings, lists, page breaks, headers/footers,
    and interleaved tables in exact document order from Word (.docx) documents.
    """

    def parse(self, file_path, include_full: bool = True):
        try:
            doc = docx.Document(file_path)
            headings = []
            tables_data = []
            blocks = []
            sections = []
            ordered_elements = []

            current_heading = "Document Overview"
            current_level = 1
            current_lines = []
            current_tables = []
            block_start = 1
            explicit_page_breaks = 0

            def _flush_section():
                body_txt = "\n\n".join(current_lines).strip()
                if body_txt or current_tables or current_heading != "Document Overview":
                    sec_idx = len(sections) + 1
                    sections.append({
                        "section_index": sec_idx,
                        "section_id": f"sec_{sec_idx}",
                        "heading": current_heading,
                        "level": current_level,
                        "block_start": block_start,
                        "block_end": len(blocks) if blocks else block_start,
                        "has_tables": len(current_tables) > 0,
                        "tables": list(current_tables),
                        "text": body_txt,
                    })

            # Extract unique header/footer context if present
            hf_lines = []
            for sec in doc.sections:
                for hf in (sec.header, sec.footer):
                    if hf:
                        for p in hf.paragraphs:
                            t = p.text.strip()
                            if t and t not in hf_lines:
                                hf_lines.append(t)

            # Iterate body elements (paragraphs and tables) in true document order
            t_idx = 0
            for child in doc.element.body.iterchildren():
                if isinstance(child, CT_P):
                    p = Paragraph(child, doc)
                    # Check explicit page break in paragraph XML
                    xml_str = child.xml
                    if 'w:type="page"' in xml_str or 'w:pageBreakBefore' in xml_str:
                        explicit_page_breaks += 1

                    txt = p.text.strip()
                    if not txt:
                        continue

                    style_name = (p.style.name or "") if p.style else ""
                    is_page_heading = bool(re.match(r'^PAGE\s+\d+(?:\s*[—–\-:]\s*.+)?$', txt, re.IGNORECASE))
                    is_heading = style_name.startswith("Heading") or style_name.lower() in ("title", "subtitle") or is_page_heading
                    has_numpr = "<w:numPr>" in xml_str or "List" in style_name

                    if is_heading:
                        lvl_m = re.search(r'(\d+)', style_name)
                        new_level = 1 if is_page_heading else (int(lvl_m.group(1)) if lvl_m else 1)
                        # Coalesce consecutive heading-only parent (0 body lines and 0 tables) with its subheading
                        if not current_lines and not current_tables and current_heading != "Document Overview":
                            current_heading = f"{current_heading} — {txt}"
                            current_level = min(current_level, new_level)
                        else:
                            _flush_section()
                            current_level = new_level
                            current_heading = txt
                            current_lines = []
                            current_tables = []
                            block_start = len(blocks) + 1
                        headings.append(txt)
                        ordered_elements.append(f"{'#' * min(current_level, 6)} {txt}")
                        blocks.append({
                            "block_index": len(blocks) + 1,
                            "content_type": "SECTION_HEADING",
                            "section_heading": txt,
                            "heading_level": current_level,
                            "text": txt,
                        })
                    else:
                        formatted = f"- {txt}" if (has_numpr and not txt.startswith(("-", "*", "•"))) else txt
                        current_lines.append(formatted)
                        ordered_elements.append(formatted)
                        blocks.append({
                            "block_index": len(blocks) + 1,
                            "content_type": "LIST_BLOCK" if has_numpr else "TEXT_BLOCK",
                            "section_heading": current_heading,
                            "text": formatted,
                        })

                elif isinstance(child, CT_Tbl):
                    t_idx += 1
                    table = Table(child, doc)
                    t_rows = []
                    for row in table.rows:
                        r_cells = [cell.text.strip() for cell in row.cells]
                        if any(r_cells):
                            t_rows.append(r_cells)
                    if t_rows:
                        tbl_obj = {
                            "table_index": t_idx,
                            "table_id": f"docx_t{t_idx}",
                            "section_heading": current_heading,
                            "rows": t_rows,
                        }
                        tables_data.append(tbl_obj)
                        current_tables.append(tbl_obj)
                        table_str = "\n".join([" | ".join(r) for r in t_rows])
                        tbl_block_txt = f"[Table {t_idx}]\n{table_str}"
                        current_lines.append(tbl_block_txt)
                        ordered_elements.append(f"\n{tbl_block_txt}\n")
                        blocks.append({
                            "block_index": len(blocks) + 1,
                            "content_type": "TABLE_BLOCK",
                            "table_id": f"docx_t{t_idx}",
                            "section_heading": current_heading,
                            "text": tbl_block_txt,
                        })

            _flush_section()

            full_text = "\n\n".join(ordered_elements).strip()
            if not include_full:
                from common.constants import PREVIEW_MAX_TEXT_BYTES
                if len(full_text) > PREVIEW_MAX_TEXT_BYTES:
                    full_text = full_text[:PREVIEW_MAX_TEXT_BYTES] + "\n... [docx content preview truncated due to file size]"

            return {
                "content": full_text,
                "structured_data": {
                    "headings": headings,
                    "tables": tables_data,
                    "sections": sections,
                    "blocks": blocks,
                    "headers_footers": hf_lines,
                    "paragraph_count": len(doc.paragraphs),
                    "table_count": len(doc.tables),
                    "section_count": len(sections),
                    "explicit_page_breaks": explicit_page_breaks,
                },
                "metadata": {
                    "paragraph_count": len(doc.paragraphs),
                    "table_count": len(doc.tables),
                    "section_count": len(sections),
                    "explicit_page_breaks": explicit_page_breaks,
                    "provenance_basis": "SECTION_AND_BLOCK_ORDER",
                },
                "parser_type": "DOCX",
                "processing_status": "PARSED",
            }
        except Exception as e:
            logger.error(f"Failed parsing DOCX file at {file_path}: {str(e)}", exc_info=True)
            raise e


DocxParser = DOCXParser
