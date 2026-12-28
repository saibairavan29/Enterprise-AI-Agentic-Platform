"""Format-specific feature extractors producing CommonFeatureRecord (v1.0.0)."""

from __future__ import annotations

import json
import math
import os
import re
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
import pandas as pd

from .schema import CommonFeatureRecord, FEATURE_COLUMNS

SENTINEL_MISSING = {"", "na", "n/a", "null", "none", "nan", "?"}
SENTINEL_INVALID = {"error", "unknown", "invalid", "invalid_num", "invalid_json_type"}
LOG_LINE_RE = re.compile(r"^(?:\d{4}[-/]\d{2}[-/]\d{2}|\d{6}\s+\d{6}|[-+]?\s*\d{9,10}\s+\d{4}\.\d{2}\.\d{2})")


def _base_feature_dict() -> Dict[str, float]:
    feats: Dict[str, float] = {k: math.nan for k in FEATURE_COLUMNS}
    for flag in (
        "is_tabular",
        "is_semi_structured",
        "is_unstructured_text",
        "is_document_pdf",
        "extraction_failed",
        "app_missing_ratio",
        "app_duplicate_ratio",
        "app_invalid_value_ratio",
        "app_type_consistency",
        "app_schema_conformity",
        "app_outlier_ratio",
        "app_temporal_validity",
        "app_text_metrics",
    ):
        feats[flag] = 0
    return feats


def _profile_dataframe(df_str: pd.DataFrame, feats: Dict[str, float], has_encoding_info: bool = False, encoding_anomaly: float = 0.0) -> Dict[str, Any]:
    n_rows, n_cols = df_str.shape
    feats["record_or_unit_count"] = float(n_rows)
    feats["field_or_column_count"] = float(n_cols)

    if n_rows == 0 or n_cols == 0:
        feats["extraction_failed"] = 1
        feats["completeness_ratio"] = 0.0
        feats["empty_unit_ratio"] = 1.0
        feats["structural_consistency_score"] = 0.0
        return {"empty_dataframe": True}

    feats["app_missing_ratio"] = 1
    feats["app_duplicate_ratio"] = 1
    feats["app_invalid_value_ratio"] = 1
    feats["app_type_consistency"] = 1
    feats["app_schema_conformity"] = 1

    total_cells = n_rows * n_cols
    stripped = df_str.apply(lambda col: col.astype(str).str.strip())
    lowered = stripped.apply(lambda col: col.str.lower())

    missing_mask = lowered.isin(SENTINEL_MISSING)
    invalid_mask = lowered.isin(SENTINEL_INVALID)
    missing_cells = int(missing_mask.sum().sum())
    invalid_cells = int(invalid_mask.sum().sum())

    empty_rows = int(missing_mask.all(axis=1).sum())
    empty_cols = int(missing_mask.all(axis=0).sum())
    dup_rows = int(stripped.duplicated().sum())

    numeric_cols = 0
    mixed_type_cols = 0
    constant_cols = 0
    max_unique_ratio = 0.0
    total_numeric_vals = 0
    total_outliers = 0
    date_cols = 0
    valid_dates = 0
    total_date_vals = 0

    for col in stripped.columns:
        s = stripped[col]
        sl = lowered[col]
        non_sent = s[~sl.isin(SENTINEL_MISSING | SENTINEL_INVALID)]
        n_non = len(non_sent)
        uniq = int(non_sent.nunique())
        if uniq <= 1:
            constant_cols += 1
        if n_non > 0:
            max_unique_ratio = max(max_unique_ratio, uniq / n_non)

        cleaned_num = non_sent.str.replace(r"[,$₹%]", "", regex=True)
        num_parsed = pd.to_numeric(cleaned_num, errors="coerce")
        n_num = int(num_parsed.notna().sum())

        if n_non > 0 and n_num / n_non >= 0.7:
            numeric_cols += 1
            if n_num < n_non:
                mixed_type_cols += 1
                invalid_cells += (n_non - n_num)
            valid_nums = num_parsed.dropna()
            total_numeric_vals += len(valid_nums)
            if len(valid_nums) > 4:
                q1, q3 = float(valid_nums.quantile(0.25)), float(valid_nums.quantile(0.75))
                iqr = q3 - q1
                if iqr > 0:
                    total_outliers += int(((valid_nums < q1 - 1.5 * iqr) | (valid_nums > q3 + 1.5 * iqr)).sum())
        elif any(k in str(col).lower() for k in ("date", "time", "timestamp", "dob")) and n_non > 0:
            date_cols += 1
            total_date_vals += n_non
            dt_parsed = pd.to_datetime(non_sent, errors="coerce", format="mixed")
            n_dt = int(dt_parsed.notna().sum())
            valid_dates += n_dt
            if n_dt < n_non:
                mixed_type_cols += 1
                invalid_cells += (n_non - n_dt)

    feats["missing_value_ratio"] = round(missing_cells / total_cells, 6)
    feats["completeness_ratio"] = round(1.0 - feats["missing_value_ratio"], 6)
    feats["duplicate_ratio"] = round(dup_rows / n_rows, 6)
    feats["invalid_value_ratio"] = round(min(1.0, invalid_cells / total_cells), 6)
    feats["type_consistency_ratio"] = round(1.0 - (mixed_type_cols / n_cols), 6)
    feats["schema_conformity_ratio"] = round(1.0 - (empty_cols / n_cols), 6)
    feats["constant_field_ratio"] = round(constant_cols / n_cols, 6)
    feats["unique_key_ratio"] = round(max_unique_ratio, 6)
    feats["empty_unit_ratio"] = round(empty_rows / n_rows, 6)

    if total_numeric_vals > 0:
        feats["app_outlier_ratio"] = 1
        feats["outlier_ratio"] = round(total_outliers / total_numeric_vals, 6)
    if total_date_vals > 0:
        feats["app_temporal_validity"] = 1
        feats["temporal_validity_ratio"] = round(valid_dates / total_date_vals, 6)
    if has_encoding_info:
        feats["encoding_anomaly_ratio"] = round(encoding_anomaly, 6)

    feats["structural_consistency_score"] = round(
        max(0.0, 1.0 - 0.5 * (empty_cols / n_cols) - 0.5 * (encoding_anomaly if has_encoding_info else 0.0)),
        6,
    )
    return {"numeric_cols": numeric_cols, "date_cols": date_cols, "empty_cols": empty_cols, "dup_rows": dup_rows}


class BaseFormatExtractor(ABC):
    format_name: str = ""

    @abstractmethod
    def extract(
        self,
        source: Any,
        sample_id: str,
        source_dataset: str = "unknown",
        original_file: str = "",
        source_group: str = "",
        partition: str = "unassigned",
    ) -> CommonFeatureRecord:
        raise NotImplementedError


class CSVFeatureExtractor(BaseFormatExtractor):
    format_name = "CSV"

    def extract(self, source: Any, sample_id: str, source_dataset: str = "unknown", original_file: str = "", source_group: str = "", partition: str = "unassigned") -> CommonFeatureRecord:
        feats = _base_feature_dict()
        feats["is_tabular"] = 1
        path = str(source)
        orig = original_file or path

        if not os.path.exists(path) or os.path.getsize(path) == 0:
            feats["extraction_failed"] = 1
            feats["record_or_unit_count"] = 0.0
            feats["completeness_ratio"] = 0.0
            feats["empty_unit_ratio"] = 1.0
            feats["structural_consistency_score"] = 0.0
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": "Empty or missing CSV"})

        try:
            with open(path, "rb") as f:
                raw = f.read()
            encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
            enc_anom = 0.0
            try:
                text = raw.decode(encoding)
            except UnicodeDecodeError:
                encoding = "latin-1"
                text = raw.decode("latin-1", errors="replace")
                enc_anom = text.count("\ufffd") / max(len(text), 1)
            if "\ufffd" in text:
                enc_anom = max(enc_anom, text.count("\ufffd") / max(len(text), 1))

            df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding=encoding)
            diag = _profile_dataframe(df, feats, has_encoding_info=True, encoding_anomaly=enc_anom)
            diag["encoding"] = encoding
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, diag)
        except Exception as exc:
            feats["extraction_failed"] = 1
            feats["structural_consistency_score"] = 0.0
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": str(exc)})


class XLSXFeatureExtractor(BaseFormatExtractor):
    format_name = "XLSX"

    def extract(self, source: Any, sample_id: str, source_dataset: str = "unknown", original_file: str = "", source_group: str = "", partition: str = "unassigned", sheet_name: Optional[str] = None) -> CommonFeatureRecord:
        feats = _base_feature_dict()
        feats["is_tabular"] = 1
        path = str(source)
        orig = original_file or path

        if not os.path.exists(path) or os.path.getsize(path) == 0:
            feats["extraction_failed"] = 1
            feats["structural_consistency_score"] = 0.0
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": "Empty or missing XLSX"})

        try:
            wb = openpyxl.load_workbook(path, read_only=False, data_only=False)
            sheets = wb.sheetnames
            if not sheets:
                wb.close()
                feats["extraction_failed"] = 1
                feats["structural_consistency_score"] = 0.0
                return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": "No worksheets"})

            target_sheet = sheet_name if (sheet_name and sheet_name in sheets) else sheets[0]
            ws = wb[target_sheet]
            merged_count = len(ws.merged_cells.ranges)
            formula_count = 0
            for row in ws.iter_rows(values_only=True):
                for val in row:
                    if isinstance(val, str) and val.startswith("="):
                        formula_count += 1
            wb.close()

            df = pd.read_excel(path, sheet_name=target_sheet, dtype=str, keep_default_na=False)
            diag = _profile_dataframe(df, feats, has_encoding_info=False)
            diag.update({
                "sheet_count": len(sheets),
                "sheet_names": sheets,
                "selected_sheet": target_sheet,
                "selected_sheet_index": sheets.index(target_sheet),
                "formula_cells": formula_count,
                "merged_ranges": merged_count,
            })
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, diag)
        except Exception as exc:
            feats["extraction_failed"] = 1
            feats["structural_consistency_score"] = 0.0
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": str(exc)})


def _json_depth(obj: Any, depth: int = 0) -> int:
    if isinstance(obj, dict):
        return max([depth + 1] + [_json_depth(v, depth + 1) for v in obj.values()])
    if isinstance(obj, list):
        return max([depth + 1] + [_json_depth(v, depth + 1) for v in obj[:200]])
    return depth


class JSONFeatureExtractor(BaseFormatExtractor):
    format_name = "JSON"

    def extract(self, source: Any, sample_id: str, source_dataset: str = "unknown", original_file: str = "", source_group: str = "", partition: str = "unassigned") -> CommonFeatureRecord:
        feats = _base_feature_dict()
        feats["is_semi_structured"] = 1
        path = str(source)
        orig = original_file or path

        if not os.path.exists(path) or os.path.getsize(path) == 0:
            feats["extraction_failed"] = 1
            feats["structural_consistency_score"] = 0.0
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": "Empty or missing JSON"})

        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                raw_text = f.read()
            enc_anom = raw_text.count("\ufffd") / max(len(raw_text), 1)
            data = json.loads(raw_text)
        except Exception as exc:
            feats["extraction_failed"] = 1
            feats["structural_consistency_score"] = 0.0
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": f"Malformed JSON: {exc}"})

        depth = _json_depth(data)
        if isinstance(data, list):
            records = [x if isinstance(x, dict) else {"_value": x} for x in data]
        elif isinstance(data, dict):
            list_vals = [v for v in data.values() if isinstance(v, list) and all(isinstance(i, dict) for i in v[:50])]
            records = list_vals[0] if len(list_vals) == 1 else [data]
        else:
            records = [{"_value": data}]

        n_objs = len(records)
        feats["record_or_unit_count"] = float(n_objs)
        if n_objs == 0:
            feats["empty_unit_ratio"] = 1.0
            feats["completeness_ratio"] = 0.0
            feats["structural_consistency_score"] = 0.5
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"nesting_depth": depth, "empty_array": True})

        all_keys = sorted({k for r in records for k in r.keys()})
        n_keys = len(all_keys)
        feats["field_or_column_count"] = float(n_keys)
        feats["app_missing_ratio"] = 1
        feats["app_duplicate_ratio"] = 1
        feats["app_invalid_value_ratio"] = 1
        feats["app_type_consistency"] = 1
        feats["app_schema_conformity"] = 1

        empty_objs = sum(1 for r in records if len(r) == 0)
        key_set_matches = sum(1 for r in records if len(r) == n_keys)
        serialized = [json.dumps(r, sort_keys=True) for r in records]
        dup_objs = len(serialized) - len(set(serialized))

        missing_slots = 0
        invalid_slots = 0
        total_slots = max(n_objs * n_keys, 1)
        mixed_keys = 0
        const_keys = 0
        max_uniq = 0.0

        for k in all_keys:
            vals = [r.get(k, None) for r in records]
            non_null = [v for v in vals if v is not None and str(v).strip().lower() not in SENTINEL_MISSING]
            missing_slots += (n_objs - len(non_null))
            inv_here = sum(1 for v in non_null if str(v).strip().lower() in SENTINEL_INVALID)
            invalid_slots += inv_here
            types_seen = {type(v).__name__ for v in non_null if not isinstance(v, (dict, list))}
            if len(types_seen) > 1:
                mixed_keys += 1
            uniq_vals = {json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else str(v) for v in non_null}
            if len(uniq_vals) <= 1:
                const_keys += 1
            if non_null:
                max_uniq = max(max_uniq, len(uniq_vals) / len(non_null))

        feats["missing_value_ratio"] = round(missing_slots / total_slots, 6)
        feats["completeness_ratio"] = round(1.0 - feats["missing_value_ratio"], 6)
        feats["duplicate_ratio"] = round(dup_objs / n_objs, 6)
        feats["invalid_value_ratio"] = round(invalid_slots / total_slots, 6)
        feats["type_consistency_ratio"] = round(1.0 - (mixed_keys / max(n_keys, 1)), 6)
        feats["schema_conformity_ratio"] = round(key_set_matches / n_objs, 6)
        feats["constant_field_ratio"] = round(const_keys / max(n_keys, 1), 6)
        feats["unique_key_ratio"] = round(max_uniq, 6)
        feats["empty_unit_ratio"] = round(empty_objs / n_objs, 6)
        feats["encoding_anomaly_ratio"] = round(enc_anom, 6)
        feats["structural_consistency_score"] = round(0.5 * feats["schema_conformity_ratio"] + 0.5 * feats["type_consistency_ratio"], 6)

        return CommonFeatureRecord(
            sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats,
            {"nesting_depth": depth, "unique_keys": n_keys, "dup_objects": dup_objs},
        )


class TXTFeatureExtractor(BaseFormatExtractor):
    format_name = "TXT"

    def extract(self, source: Any, sample_id: str, source_dataset: str = "unknown", original_file: str = "", source_group: str = "", partition: str = "unassigned") -> CommonFeatureRecord:
        feats = _base_feature_dict()
        feats["is_unstructured_text"] = 1
        path = str(source)
        orig = original_file or path

        if not os.path.exists(path) or os.path.getsize(path) == 0:
            feats["extraction_failed"] = 1
            feats["record_or_unit_count"] = 0.0
            feats["completeness_ratio"] = 0.0
            feats["empty_unit_ratio"] = 1.0
            feats["structural_consistency_score"] = 0.0
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": "Empty or missing TXT"})

        try:
            with open(path, "rb") as f:
                raw = f.read()
            decode_err = 0.0
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("utf-8", errors="replace")
                decode_err = 1.0
            rep_count = text.count("\ufffd")
            enc_anom = max(decode_err * 0.1, rep_count / max(len(text), 1))

            lines = text.splitlines()
            n_lines = len(lines)
            non_empty = [ln for ln in lines if ln.strip()]
            empty_ratio = (n_lines - len(non_empty)) / max(n_lines, 1)
            dup_ratio = (len(non_empty) - len(set(non_empty))) / max(len(non_empty), 1) if non_empty else 0.0
            log_matches = sum(1 for ln in non_empty if LOG_LINE_RE.match(ln.strip()))
            is_log = (log_matches / max(len(non_empty), 1)) >= 0.5
            chars = len(text)
            cov = chars / max(n_lines, 1)
            trunc = 1.0 if (chars < 50 or cov < 20.0 or enc_anom > 0.01) else 0.0

            feats["app_duplicate_ratio"] = 1
            feats["app_schema_conformity"] = 1
            feats["app_text_metrics"] = 1
            feats["record_or_unit_count"] = float(n_lines)
            feats["completeness_ratio"] = round(1.0 - empty_ratio, 6)
            feats["duplicate_ratio"] = round(dup_ratio, 6)
            feats["schema_conformity_ratio"] = round(log_matches / max(len(non_empty), 1), 6) if is_log else 1.0
            feats["empty_unit_ratio"] = round(empty_ratio, 6)
            feats["encoding_anomaly_ratio"] = round(enc_anom, 6)
            feats["text_char_count"] = float(chars)
            feats["text_coverage_per_unit"] = round(cov, 4)
            feats["truncation_indicator"] = trunc
            feats["structural_consistency_score"] = round(max(0.0, 1.0 - enc_anom - 0.3 * trunc - 0.3 * empty_ratio), 6)

            return CommonFeatureRecord(
                sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats,
                {"is_structured_log": is_log, "replacement_chars": rep_count, "word_count": len(text.split())},
            )
        except Exception as exc:
            feats["extraction_failed"] = 1
            feats["structural_consistency_score"] = 0.0
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": str(exc)})


class PDFFeatureExtractor(BaseFormatExtractor):
    format_name = "PDF"

    def extract(self, source: Any, sample_id: str, source_dataset: str = "unknown", original_file: str = "", source_group: str = "", partition: str = "unassigned") -> CommonFeatureRecord:
        feats = _base_feature_dict()
        feats["is_document_pdf"] = 1
        feats["app_text_metrics"] = 1

        if isinstance(source, dict):
            # Pre-extracted PDF payload (e.g. from Prepared/Clean or Prepared/Corrupted JSONL)
            orig = original_file or source.get("original_file", "")
            pages = int(source.get("pages", 1) or 1)
            text = str(source.get("text", ""))
            empty_pages = 1 if len(text.strip()) == 0 else 0
            table_hint = 1 if any("\t" in ln or "  " in ln for ln in text.splitlines()[:30]) else 0
            return self._score_pdf_text(sample_id, source_dataset, orig, source_group or sample_id, partition, feats, pages, text, empty_pages, table_hint)

        path = str(source)
        orig = original_file or path
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            feats["extraction_failed"] = 1
            feats["record_or_unit_count"] = 0.0
            feats["completeness_ratio"] = 0.0
            feats["empty_unit_ratio"] = 1.0
            feats["structural_consistency_score"] = 0.0
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": "Empty or missing PDF"})

        try:
            import fitz
            doc = fitz.open(path)
            pages = len(doc)
            texts = []
            empty_pages = 0
            for page in doc:
                t = page.get_text("text").strip()
                if not t:
                    empty_pages += 1
                texts.append(t)
            doc.close()
            full_text = "\n".join(texts).strip()
            table_hint = 1 if any("  " in ln for ln in full_text.splitlines()[:30]) else 0
            return self._score_pdf_text(sample_id, source_dataset, orig, source_group or sample_id, partition, feats, pages, full_text, empty_pages, table_hint)
        except Exception as exc:
            feats["extraction_failed"] = 1
            feats["structural_consistency_score"] = 0.0
            return CommonFeatureRecord(sample_id, source_dataset, orig, source_group or sample_id, self.format_name, partition, feats, {"error": str(exc)})

    def _score_pdf_text(self, sample_id: str, source_dataset: str, orig: str, source_group: str, partition: str, feats: Dict[str, float], pages: int, text: str, empty_pages: int, table_hint: int) -> CommonFeatureRecord:
        chars = len(text.strip())
        cov = chars / max(pages, 1)
        empty_ratio = empty_pages / max(pages, 1)
        enc_anom = text.count("\ufffd") / max(len(text), 1)
        trunc = 1.0 if chars < 50 else 0.0
        if chars == 0:
            feats["extraction_failed"] = 1

        feats["record_or_unit_count"] = float(pages)
        feats["completeness_ratio"] = round(1.0 - empty_ratio if chars > 0 else 0.0, 6)
        feats["empty_unit_ratio"] = round(empty_ratio, 6)
        feats["encoding_anomaly_ratio"] = round(enc_anom, 6)
        feats["text_char_count"] = float(chars)
        feats["text_coverage_per_unit"] = round(cov, 4)
        feats["truncation_indicator"] = trunc
        feats["structural_consistency_score"] = round(min(1.0, max(0.0, (1.0 - empty_ratio) * min(1.0, cov / 300.0) * (1.0 - enc_anom))), 6)

        return CommonFeatureRecord(
            sample_id, source_dataset, orig, source_group, self.format_name, partition, feats,
            {"pages": pages, "empty_pages": empty_pages, "table_indicator": table_hint},
        )


class UniversalFeatureExtractor:
    """Format-aware router producing validated CommonFeatureRecord instances."""

    def __init__(self) -> None:
        self._extractors: Dict[str, BaseFormatExtractor] = {
            "CSV": CSVFeatureExtractor(),
            "XLSX": XLSXFeatureExtractor(),
            "JSON": JSONFeatureExtractor(),
            "TXT": TXTFeatureExtractor(),
            "PDF": PDFFeatureExtractor(),
        }

    def detect_format(self, source: Any, explicit_format: Optional[str] = None) -> str:
        if explicit_format:
            fmt = explicit_format.upper().strip(".")
            if fmt in self._extractors:
                return fmt
        if isinstance(source, dict):
            return "PDF"
        ext = os.path.splitext(str(source))[1].upper().strip(".")
        if ext in self._extractors:
            return ext
        raise ValueError(f"Unsupported or unrecognized format: {source}")

    def extract(
        self,
        source: Any,
        sample_id: str,
        explicit_format: Optional[str] = None,
        source_dataset: str = "unknown",
        original_file: str = "",
        source_group: str = "",
        partition: str = "unassigned",
    ) -> CommonFeatureRecord:
        fmt = self.detect_format(source, explicit_format)
        rec = self._extractors[fmt].extract(
            source,
            sample_id=sample_id,
            source_dataset=source_dataset,
            original_file=original_file,
            source_group=source_group,
            partition=partition,
        )
        errs = rec.validate()
        if errs:
            raise ValueError(f"Feature validation failed for {sample_id}: {errs}")
        return rec
