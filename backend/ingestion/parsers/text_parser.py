import logging
import re
from .base import BaseDocumentParser

logger = logging.getLogger('enterprise')


def extract_text_sections(raw_text: str):
    """
    Splits plain/markdown text into ordered logical sections while preserving
    headings, numbered/bulleted lists, text tables, and paragraph boundaries.
    """
    if not raw_text or not raw_text.strip():
        return []

    lines = raw_text.splitlines()
    sections = []
    current_heading = "Document Overview"
    current_level = 1
    current_lines = []

    def _flush():
        body = "\n".join(current_lines).strip()
        if body or (current_heading != "Document Overview"):
            sections.append({
                "section_index": len(sections) + 1,
                "heading": current_heading,
                "level": current_level,
                "text": body,
            })

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()

        # 1. Markdown ATX heading (#, ##, ###, ...)
        md_match = re.match(r'^(#{1,6})\s+(.+?)\s*$', stripped)
        if md_match:
            _flush()
            current_heading = md_match.group(2).strip()
            current_level = len(md_match.group(1))
            current_lines = []
            i += 1
            continue

        # 2. Setext underlined heading (Title \n === or ---)
        if (
            i + 1 < n
            and stripped
            and len(stripped) <= 100
            and re.match(r'^[=\-]{3,}\s*$', lines[i + 1].strip())
        ):
            _flush()
            current_heading = stripped
            current_level = 1 if lines[i + 1].strip().startswith('=') else 2
            current_lines = []
            i += 2
            continue

        # 3. Explicit Section N / ALL-CAPS standalone header (not a bullet/list item)
        sec_match = re.match(r'^(?:SECTION|CHAPTER|PART)\s+\d+[\s:.\-]+(.+)$', stripped, re.IGNORECASE)
        if sec_match:
            _flush()
            current_heading = stripped
            current_level = 2
            current_lines = []
            i += 1
            continue

        current_lines.append(line)
        i += 1

    _flush()

    # If the entire document had no explicit headings and is very long, split by paragraph groups
    if len(sections) == 1 and len(sections[0]["text"]) > 4000:
        paras = [p.strip() for p in re.split(r'\n\s*\n', sections[0]["text"]) if p.strip()]
        if len(paras) > 1:
            chunked_sections = []
            buf = []
            buf_len = 0
            for p in paras:
                if buf and buf_len + len(p) > 2500:
                    chunked_sections.append({
                        "section_index": len(chunked_sections) + 1,
                        "heading": f"Section {len(chunked_sections) + 1}",
                        "level": 1,
                        "text": "\n\n".join(buf),
                    })
                    buf = []
                    buf_len = 0
                buf.append(p)
                buf_len += len(p)
            if buf:
                chunked_sections.append({
                    "section_index": len(chunked_sections) + 1,
                    "heading": f"Section {len(chunked_sections) + 1}",
                    "level": 1,
                    "text": "\n\n".join(buf),
                })
            return chunked_sections

    return sections


class TextParser(BaseDocumentParser):
    """
    Concrete parser loading unstructured/markdown text files, preserving logical sections,
    headings, lists, encodings, and returning both preview content and structured sections.
    """
    def parse(self, file_path, include_full: bool = False):
        encodings = ['utf-8-sig', 'utf-8', 'latin-1', 'cp1252']
        raw_text = None
        detected_encoding = None

        for encoding in encodings:
            try:
                with open(file_path, 'r', encoding=encoding) as f:
                    raw_text = f.read()
                detected_encoding = encoding
                break
            except UnicodeDecodeError:
                continue

        if raw_text is None:
            raise ValueError(f"Could not decode text file using configured encodings: {encodings}")

        try:
            from common.constants import PREVIEW_MAX_TEXT_BYTES
            clean_text = raw_text.strip()
            total_chars = len(clean_text)
            sections = extract_text_sections(clean_text)

            content_preview = clean_text
            if not include_full and total_chars > PREVIEW_MAX_TEXT_BYTES:
                content_preview = clean_text[:PREVIEW_MAX_TEXT_BYTES] + "\n... [text content preview truncated due to file size]"

            return {
                "content": content_preview,
                "structured_data": {
                    "sections": sections,
                    "full_text": clean_text if include_full else content_preview,
                },
                "metadata": {
                    "encoding": detected_encoding,
                    "character_count": total_chars,
                    "line_count": len(clean_text.splitlines()) if clean_text else 0,
                    "section_count": len(sections),
                    "is_empty": total_chars == 0,
                    "preview_truncated": (not include_full) and (total_chars > PREVIEW_MAX_TEXT_BYTES),
                },
                "parser_type": "TEXT",
                "processing_status": "PARSED",
            }

        except Exception as e:
            logger.error(f"Failed parsing text file at {file_path}: {str(e)}", exc_info=True)
            raise e
