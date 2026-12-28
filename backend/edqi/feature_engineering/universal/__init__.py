"""Universal format-aware feature engineering package for EDQI (Option A)."""

from .schema import SCHEMA_VERSION, FEATURE_SCHEMA, FEATURE_COLUMNS, SUPPORTED_MODALITIES
from .extractors import UniversalFeatureExtractor

__all__ = [
    "SCHEMA_VERSION",
    "FEATURE_SCHEMA",
    "FEATURE_COLUMNS",
    "SUPPORTED_MODALITIES",
    "UniversalFeatureExtractor",
]
