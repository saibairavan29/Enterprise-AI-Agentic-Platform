import time
import logging
from edqi.analyzers.base import BaseAnalyzer, AnalyzerResult
from edqi.models import DataQualityDimension

logger = logging.getLogger(__name__)

class CompletenessAnalyzer(BaseAnalyzer):
    """
    Analyzes whether required fields are populated in the record.
    """
    def __init__(self):
        super().__init__(DataQualityDimension.COMPLETENESS.value)

    def analyze(self, record: dict, rules: dict, context) -> AnalyzerResult:
        start_time = time.time()
        file_category = getattr(context, "file_category", None) if context else None
        entity_type = str(getattr(context, "entity_type", "") or "").lower().strip(".")

        # 1. Unstructured document formats (DOCX, PDF, TXT, IMAGE): assess extracted content, never HR tabular fields
        if file_category in {"text_doc", "pdf", "image"} or entity_type in {"docx", "doc", "txt", "md", "text_doc", "pdf", "image", "document"}:
            doc_cat = file_category or entity_type or "document"
            has_content = False
            if isinstance(record, dict) and record:
                for val in record.values():
                    if val is not None and str(val).strip() != "" and str(val).strip().lower() not in {"null", "none"}:
                        has_content = True
                        break
            if has_content:
                return AnalyzerResult(
                    score=100.0,
                    execution_time=time.time() - start_time,
                    metadata={"assessment_mode": "document_content", "file_category": doc_cat, "assessable": True},
                )
            return AnalyzerResult(
                score=0.0,
                issues=[{
                    "field_name": "document_content",
                    "issue_type": "MISSING_CONTENT",
                    "severity": "HIGH",
                    "expected_value": "Non-empty extracted document content",
                    "actual_value": "Empty / No extracted content",
                    "description": f"No readable content was extracted for this {doc_cat} document.",
                    "tags": ["Missing Content", doc_cat],
                }],
                recommendations=[{
                    "field_name": "document_content",
                    "suggested_fix": "Verify the source file is not empty or corrupted and re-run extraction/OCR.",
                    "recommendation_confidence": 0.90,
                }],
                execution_time=time.time() - start_time,
                metadata={"assessment_mode": "document_content", "file_category": doc_cat, "assessable": True},
            )

        required_fields = rules.get("required_fields", [])
        FIELD_ALIASES = {
            "employee_id": ["empid", "emp_id", "employee_id", "id", "employeeid", "employee_name"],
            "department": ["department", "dept", "deptid"],
            "salary": ["salary", "pay", "annual_salary"],
            "joining_date": ["dateofhire", "joining_date", "hire_date", "date_of_hire", "doj", "lastperformancereview_date"],
            "email": ["email", "email_address", "work_email"]
        }

        rec_lower = {str(k).lower().replace("_", "").replace(" ", ""): v for k, v in (record or {}).items()}
        entity_type = str(getattr(context, "entity_type", "") or "").lower()
        dataset_cols = getattr(context, "dataset_columns", None)
        col_pool = {str(c).lower().replace("_", "").replace(" ", "") for c in dataset_cols} if dataset_cols else set(rec_lower.keys())

        # Identify whether this is a legitimate HR dataset
        hr_alias_set = {alias for f in required_fields for alias in FIELD_ALIASES.get(str(f).lower().replace("_", "").replace(" ", ""), [str(f).lower().replace("_", "").replace(" ", "")])}
        is_hr_dataset = (entity_type == "employee") or bool(col_pool.intersection(hr_alias_set))

        if not is_hr_dataset or not required_fields:
            # Generic schema-aware completeness for non-HR tabular / JSON records
            if not record:
                return AnalyzerResult(
                    score=100.0,
                    execution_time=time.time() - start_time,
                    metadata={"assessment_mode": "unassessable_empty_schema", "assessable": False},
                )
            total_keys = len(record)
            missing_count = 0
            issues = []
            recommendations = []
            from edqi.calculators.recommendations import RecommendationEngine
            for k, v in record.items():
                if v is None or str(v).strip() == "" or str(v).strip().lower() in {"null", "none", "nan"}:
                    missing_count += 1
                    issues.append({
                        "field_name": k,
                        "issue_type": "MISSING_FIELD",
                        "severity": "MEDIUM",
                        "expected_value": "Non-null value",
                        "actual_value": "NULL / Empty",
                        "description": f"Field '{k}' is missing or empty in record.",
                        "tags": ["Missing Data", f"Field_{k}"],
                    })
                    fix, conf = RecommendationEngine.generate_recommendation("MISSING_FIELD", k)
                    recommendations.append({
                        "field_name": k,
                        "suggested_fix": fix,
                        "recommendation_confidence": conf,
                    })
            score = max(0.0, ((total_keys - missing_count) / total_keys) * 100.0)
            return AnalyzerResult(
                score=round(score, 2),
                issues=issues,
                recommendations=recommendations,
                execution_time=time.time() - start_time,
                metadata={"assessment_mode": "generic_schema", "total_fields": total_keys, "missing_fields_count": missing_count},
            )

        missing_count = 0
        issues = []
        recommendations = []

        for f in required_fields:
            clean_f = str(f).lower().replace("_", "").replace(" ", "")
            aliases = FIELD_ALIASES.get(clean_f, [clean_f])
            
            val = None
            found_field = False
            for alias in aliases:
                if alias in rec_lower:
                    found_field = True
                    candidate = rec_lower[alias]
                    if candidate is not None and str(candidate).strip() != "" and str(candidate).strip().lower() != "null":
                        val = candidate
                        break
            
            # Check for null representation or empty strings
            if val is None:
                missing_count += 1
                
                issue = {
                    "field_name": f,
                    "issue_type": "MISSING_FIELD",
                    "severity": "HIGH",
                    "expected_value": "Non-null value matching schema",
                    "actual_value": "NULL / Empty",
                    "description": f"Required field '{f}' is missing or empty in record.",
                    "tags": ["Missing Data", f"Field_{f}"]
                }
                issues.append(issue)

                from edqi.calculators.recommendations import RecommendationEngine
                fix, conf = RecommendationEngine.generate_recommendation("MISSING_FIELD", f)
                recommendations.append({
                    "field_name": f,
                    "suggested_fix": fix,
                    "recommendation_confidence": conf
                })

        score = max(0.0, 100.0 - (missing_count / len(required_fields) * 100.0))

        return AnalyzerResult(
            score=round(score, 2),
            issues=issues,
            recommendations=recommendations,
            execution_time=time.time() - start_time,
            metadata={"total_required_fields": len(required_fields), "missing_fields_count": missing_count}
        )
