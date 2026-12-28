import json
import csv
import io
from datetime import datetime

class ExplainabilityReportBuilder:
    """
    Constructs and exports explainability reports as JSON, Markdown, and CSV payloads.
    """
    @classmethod
    def generate_json_report(cls, report_data: dict) -> str:
        """
        Serializes report details into a structured JSON string.
        """
        return json.dumps(report_data, indent=4, default=str)

    @classmethod
    def generate_markdown_report(cls, report_data: dict) -> str:
        """
        Formatted markdown summary detailing scores, grades, dimensions,
        ML/SHAP statuses, provenance, and recommendations.
        """
        pos_features = report_data.get("top_positive_features") or []
        neg_features = report_data.get("top_negative_features") or []
        recs = report_data.get("recommendations") or []
        prov = report_data.get("source_provenance") or {}
        traceability = report_data.get("score_traceability") or {}
        dims = traceability.get("applicable_dimensions") or []

        dims_table = "\n".join(
            f"| {d.get('dimension', 'N/A')} | {d.get('score', 'N/A')}% | {round(float(d.get('weight', 0)) * 100, 1)}% | {d.get('contribution', 'N/A')} |"
            for d in dims
        )
        pos_table = "\n".join(
            f"| {p.get('feature', 'N/A')} | +{p.get('value', 0)} | {p.get('percentage', 0)}% |"
            for p in pos_features
        )
        neg_table = "\n".join(
            f"| {n.get('feature', 'N/A')} | {n.get('value', 0)} | {n.get('percentage', 0)}% |"
            for n in neg_features
        )
        recs_table = "\n".join(
            f"| {r.get('category', 'Quality')} | {r.get('priority', 'MEDIUM')} | {r.get('field_name', 'N/A')} | {r.get('affected_records_count', 1)} | {str(r.get('recommendation', '')).replace('|', '/')} | +{r.get('overall_score_impact', r.get('expected_improvement', 0.0))} |"
            for r in recs
        )

        overall_score = report_data.get("overall_score")
        score_str = f"{overall_score:.1f} / 100" if isinstance(overall_score, (int, float)) else "N/A"
        grade_str = report_data.get("quality_grade") or "N/A"
        conf = report_data.get("confidence_score")
        conf_str = f"{round(float(conf) * 100, 2)}%" if isinstance(conf, (int, float)) else "N/A"

        md = f"""# EDQI Quality & Explainability Assessment Report

Generated At: {datetime.utcnow().isoformat()}Z
Report ID: `{report_data.get("report_id", "N/A")}`
Prediction ID: `{report_data.get("prediction_id", "N/A")}`
Source File: `{prov.get("source_file", "N/A")}`
Logical Path: `{prov.get("logical_path", "N/A")}`

---

## Core Quality & Inference Metrics
- **Overall Quality Score:** `{score_str}`
- **Quality Grade:** `{grade_str}`
- **ML Classification Status:** `{report_data.get("ml_classification_status", "N/A")}`
- **Predicted Class:** `{report_data.get("overall_prediction") or "N/A"}`
- **Prediction Confidence:** `{conf_str}`
- **SHAP Status:** `{report_data.get("shap_status", "N/A")}`
- **Explainer Method:** `{report_data.get("explainer_name") or "None (SHAP Unavailable)"}`
- **Anomaly Status:** `{report_data.get("anomaly_status", "N/A")}`

---

## Quality Dimensions Breakdown

| Dimension | Score | Weight | Weighted Contribution |
| :--- | :--- | :--- | :--- |
{dims_table if dims_table else "| N/A | - | - | - |"}

---

## Human Readable Narrative Summary

{report_data.get("summary") or "No narrative summary available."}

---

## Positive SHAP Attributions

| Feature Name | Attribution Weight | Normalized Percentage |
| :--- | :--- | :--- |
{pos_table if pos_table else "| None | - | - |"}

---

## Negative SHAP Attributions

| Feature Name | Attribution Weight | Normalized Percentage |
| :--- | :--- | :--- |
{neg_table if neg_table else "| None | - | - |"}

---

## Findings & Recommended Quality Fixes

| Dimension | Priority | Field | Affected | Action Item | Score Impact |
| :--- | :--- | :--- | :--- | :--- | :--- |
{recs_table if recs_table else "| None | - | - | - | No actionable findings | - |"}
"""
        return md.strip()

    @classmethod
    def generate_csv_report(cls, report_data: dict) -> str:
        """
        Builds a UTF-8 CSV report containing core quality scores, dimension breakdown,
        SHAP attributions, provenance, and findings/recommendations.
        """
        output = io.StringIO()
        writer = csv.writer(output)
        prov = report_data.get("source_provenance") or {}
        traceability = report_data.get("score_traceability") or {}

        # 1. Header & Core Assessment Metadata
        writer.writerow(["EDQI QUALITY & EXPLAINABILITY EXPORT"])
        writer.writerow(["Report ID", report_data.get("report_id", "")])
        writer.writerow(["Prediction ID", report_data.get("prediction_id", "")])
        writer.writerow(["Source File", prov.get("source_file", "")])
        writer.writerow(["Logical Path", prov.get("logical_path", "")])
        writer.writerow(["Overall Quality Score", report_data.get("overall_score") if report_data.get("overall_score") is not None else "N/A"])
        writer.writerow(["Quality Grade", report_data.get("quality_grade") or "N/A"])
        writer.writerow(["ML Classification Status", report_data.get("ml_classification_status", "N/A")])
        writer.writerow(["Predicted Class", report_data.get("overall_prediction") or "N/A"])
        writer.writerow(["Confidence Score", report_data.get("confidence_score") if report_data.get("confidence_score") is not None else "N/A"])
        writer.writerow(["SHAP Status", report_data.get("shap_status", "N/A")])
        writer.writerow(["Explainer Name", report_data.get("explainer_name") or "None (SHAP Unavailable)"])
        writer.writerow(["Anomaly Status", report_data.get("anomaly_status", "N/A")])
        writer.writerow([])

        # 2. Dimension Breakdown
        writer.writerow(["QUALITY DIMENSIONS"])
        writer.writerow(["Dimension", "Score (%)", "Weight", "Weighted Contribution"])
        for d in traceability.get("applicable_dimensions") or []:
            writer.writerow([
                d.get("dimension", ""),
                d.get("score", ""),
                d.get("weight", ""),
                d.get("contribution", ""),
            ])
        writer.writerow([])

        # 3. Feature Attributions
        writer.writerow(["FEATURE ATTRIBUTIONS"])
        writer.writerow(["Feature Name", "Attribution Weight", "Normalized Impact (%)", "Type"])
        for p in report_data.get("top_positive_features") or []:
            writer.writerow([p.get("feature", ""), p.get("value", ""), p.get("percentage", ""), "POSITIVE"])
        for n in report_data.get("top_negative_features") or []:
            writer.writerow([n.get("feature", ""), n.get("value", ""), n.get("percentage", ""), "NEGATIVE"])
        writer.writerow([])

        # 4. Findings & Recommendations
        writer.writerow(["ACTIONABLE RECOMMENDATIONS"])
        writer.writerow(["Category", "Priority", "Field Name", "Affected Count", "Source Location", "Score Impact", "Action Suggested"])
        for r in report_data.get("recommendations") or []:
            loc = ", ".join(r.get("sample_cell_refs") or []) or r.get("cell_ref") or f"Row {r.get('physical_row', '')}".strip()
            writer.writerow([
                r.get("category", ""),
                r.get("priority", ""),
                r.get("field_name", ""),
                r.get("affected_records_count", 1),
                loc,
                r.get("overall_score_impact", r.get("expected_improvement", 0.0)),
                r.get("recommendation", ""),
            ])

        return output.getvalue()
