"""Versioned Common Feature Schema (v1.0.0) for Universal EDQI Feature Engineering."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1.0.0"

SUPPORTED_MODALITIES = ("CSV", "XLSX", "JSON", "TXT", "PDF")
FUTURE_MODALITIES = ("DOCX", "PNG", "JPG")

PROVENANCE_COLUMNS: List[str] = [
    "sample_id",
    "source_dataset",
    "original_file",
    "source_group",
    "format",
    "partition",
    "schema_version",
]

FEATURE_SCHEMA: Dict[str, Dict[str, Any]] = {
    # Modality indicators
    "is_tabular": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if CSV or XLSX, else 0."},
    "is_semi_structured": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if JSON, else 0."},
    "is_unstructured_text": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if TXT, else 0."},
    "is_document_pdf": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if PDF, else 0."},
    "extraction_failed": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if file/content parsing failed, else 0."},

    # Feature applicability indicators (distinguish N/A from 0.0 and NaN)
    "app_missing_ratio": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if missing_value_ratio applies to this sample."},
    "app_duplicate_ratio": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if duplicate_ratio applies to this sample."},
    "app_invalid_value_ratio": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if invalid_value_ratio applies to this sample."},
    "app_type_consistency": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if type_consistency_ratio applies to this sample."},
    "app_schema_conformity": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if schema_conformity_ratio applies to this sample."},
    "app_outlier_ratio": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if outlier_ratio applies to this sample."},
    "app_temporal_validity": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if temporal_validity_ratio applies to this sample."},
    "app_text_metrics": {"dtype": "int", "unit": "flag", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "1 if text extraction metrics apply to this sample."},

    # Common quantitative features (NaN when not applicable)
    "record_or_unit_count": {"dtype": "float", "unit": "count", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "Rows (CSV/XLSX), objects (JSON), lines (TXT), or pages (PDF)."},
    "field_or_column_count": {"dtype": "float", "unit": "count", "applicable": ["CSV", "XLSX", "JSON"], "definition": "Column count (CSV/XLSX) or unique key count (JSON)."},
    "completeness_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "Non-missing cell/key ratio (structured) or non-empty unit ratio (TXT/PDF)."},
    "missing_value_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON"], "definition": "Fraction of blank/null/missing-sentinel cells or keys."},
    "duplicate_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON", "TXT"], "definition": "Fraction of exact duplicate rows/objects/lines."},
    "invalid_value_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON"], "definition": "Fraction of invalid types, ERROR/UNKNOWN sentinels, or malformed dates."},
    "type_consistency_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON"], "definition": "1 - fraction of fields with mixed/inconsistent data types."},
    "schema_conformity_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON", "TXT"], "definition": "Row/key-set conformity (structured) or structured-log pattern conformity (TXT)."},
    "constant_field_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON"], "definition": "Fraction of fields/columns with <= 1 unique non-empty value."},
    "unique_key_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON"], "definition": "Maximum uniqueness ratio across non-empty fields."},
    "outlier_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON"], "definition": "IQR outlier ratio across numeric fields (NaN if no numeric fields)."},
    "temporal_validity_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON"], "definition": "Valid parseable date ratio across detected date fields (NaN if none)."},
    "empty_unit_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "Fraction of empty rows/objects/lines/pages."},
    "encoding_anomaly_ratio": {"dtype": "float", "unit": "ratio_0_1", "applicable": ["CSV", "JSON", "TXT", "PDF"], "definition": "Ratio of Unicode replacement characters (U+FFFD) or decode errors."},
    "text_char_count": {"dtype": "float", "unit": "chars", "applicable": ["TXT", "PDF"], "definition": "Total extracted character count (TXT/PDF)."},
    "text_coverage_per_unit": {"dtype": "float", "unit": "chars_per_unit", "applicable": ["TXT", "PDF"], "definition": "Average extracted characters per line (TXT) or per page (PDF)."},
    "truncation_indicator": {"dtype": "float", "unit": "flag_0_1", "applicable": ["TXT", "PDF"], "definition": "1.0 if severe truncation/short-text anomaly detected, else 0.0."},
    "structural_consistency_score": {"dtype": "float", "unit": "score_0_1", "applicable": ["CSV", "XLSX", "JSON", "TXT", "PDF"], "definition": "Format-specific structural integrity score in [0.0, 1.0]."},
}

FEATURE_COLUMNS: List[str] = list(FEATURE_SCHEMA.keys())


@dataclass
class CommonFeatureRecord:
    """Versioned common feature record separating provenance, ML features, and diagnostics."""

    sample_id: str
    source_dataset: str
    original_file: str
    source_group: str
    format: str
    partition: str
    features: Dict[str, float]
    diagnostics: Dict[str, Any] = field(default_factory=dict)
    schema_version: str = SCHEMA_VERSION

    def to_flat_dict(self) -> Dict[str, Any]:
        row: Dict[str, Any] = {
            "sample_id": self.sample_id,
            "source_dataset": self.source_dataset,
            "original_file": self.original_file,
            "source_group": self.source_group,
            "format": self.format,
            "partition": self.partition,
            "schema_version": self.schema_version,
        }
        for col in FEATURE_COLUMNS:
            val = self.features.get(col, math.nan)
            row[col] = val
        return row

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.sample_id:
            errors.append("Missing sample_id")
        if self.format not in SUPPORTED_MODALITIES:
            errors.append(f"Unsupported format: {self.format}")
        for col in FEATURE_COLUMNS:
            if col not in self.features:
                errors.append(f"Missing feature key: {col}")
            else:
                v = self.features[col]
                if v is not None and not isinstance(v, (int, float)):
                    errors.append(f"Non-numeric feature {col}: {type(v).__name__}")
        return errors


def export_schema_json(path: str) -> None:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "supported_modalities": list(SUPPORTED_MODALITIES),
        "future_modalities": list(FUTURE_MODALITIES),
        "provenance_columns": PROVENANCE_COLUMNS,
        "feature_columns": FEATURE_COLUMNS,
        "features": FEATURE_SCHEMA,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
