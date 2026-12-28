import json
import math
import os
import tempfile
import openpyxl
import pandas as pd
from django.test import SimpleTestCase

from edqi.feature_engineering.universal import (
    FEATURE_COLUMNS,
    SCHEMA_VERSION,
    UniversalFeatureExtractor,
)


class UniversalFeatureEngineeringTests(SimpleTestCase):
    def setUp(self):
        self.extractor = UniversalFeatureExtractor()
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _p(self, name):
        return os.path.join(self.tmp.name, name)

    def test_csv_valid_dirty_duplicates_and_mixed_types(self):
        p = self._p("dirty.csv")
        pd.DataFrame({
            "id": ["1", "1", "2", "3", "4"],
            "amount": ["100", "100", "200", "300", "abc"],
            "transaction_date": ["2025-01-01", "2025-01-01", "99-99-9999", "2025-02-01", "2025-03-01"],
        }).to_csv(p, index=False)

        rec = self.extractor.extract(p, sample_id="s_csv", source_dataset="ds", source_group="g1", partition="train")
        self.assertEqual(rec.schema_version, SCHEMA_VERSION)
        self.assertEqual(rec.features["is_tabular"], 1)
        self.assertEqual(rec.features["extraction_failed"], 0)
        self.assertGreater(rec.features["duplicate_ratio"], 0.0)
        self.assertGreater(rec.features["invalid_value_ratio"], 0.0)
        self.assertLess(rec.features["type_consistency_ratio"], 1.0)
        self.assertEqual(rec.features["app_text_metrics"], 0)
        self.assertTrue(math.isnan(rec.features["text_char_count"]))

    def test_empty_files_across_formats(self):
        for ext in ("csv", "json", "txt", "xlsx", "pdf"):
            p = self._p(f"empty.{ext}")
            open(p, "wb").close()
            rec = self.extractor.extract(p, sample_id=f"empty_{ext}")
            self.assertEqual(rec.features["extraction_failed"], 1)
            self.assertEqual(set(rec.to_flat_dict().keys()) >= set(FEATURE_COLUMNS), True)

    def test_xlsx_multi_sheet_handling(self):
        p = self._p("multi.xlsx")
        wb = openpyxl.Workbook()
        ws1 = wb.active
        ws1.title = "Sales"
        ws1.append(["id", "val"])
        ws1.append([1, 100])
        ws1.append([2, "=B2*2"])
        ws2 = wb.create_sheet("Metadata")
        ws2.append(["note"])
        ws2.append(["info"])
        wb.save(p)

        rec = self.extractor.extract(p, sample_id="s_xlsx")
        self.assertEqual(rec.features["is_tabular"], 1)
        self.assertEqual(rec.features["extraction_failed"], 0)
        self.assertEqual(rec.diagnostics["sheet_count"], 2)
        self.assertEqual(rec.diagnostics["selected_sheet"], "Sales")
        self.assertEqual(rec.diagnostics["formula_cells"], 1)

    def test_json_object_array_and_malformed(self):
        p_ok = self._p("ok.json")
        with open(p_ok, "w", encoding="utf-8") as f:
            json.dump([{"a": 1, "b": "x"}, {"a": 2}], f)
        rec_ok = self.extractor.extract(p_ok, sample_id="s_json_ok")
        self.assertEqual(rec_ok.features["is_semi_structured"], 1)
        self.assertEqual(rec_ok.features["extraction_failed"], 0)
        self.assertLess(rec_ok.features["schema_conformity_ratio"], 1.0)
        self.assertGreater(rec_ok.features["missing_value_ratio"], 0.0)

        p_bad = self._p("bad.json")
        with open(p_bad, "w", encoding="utf-8") as f:
            f.write("{broken_json: [1, 2")
        rec_bad = self.extractor.extract(p_bad, sample_id="s_json_bad")
        self.assertEqual(rec_bad.features["extraction_failed"], 1)

    def test_txt_log_vs_prose_and_encoding_issues(self):
        p_log = self._p("sys.txt")
        with open(p_log, "w", encoding="utf-8") as f:
            f.write("2025-01-01 10:00:00 INFO ok\n2025-01-01 10:00:01 WARN disk\n")
        rec_log = self.extractor.extract(p_log, sample_id="s_txt_log")
        self.assertTrue(rec_log.diagnostics["is_structured_log"])
        self.assertEqual(rec_log.features["encoding_anomaly_ratio"], 0.0)

        p_bad = self._p("garbled.txt")
        with open(p_bad, "wb") as f:
            f.write(b"\xff\xfe\x80\x81\xef\xbf\xbd")
        rec_bad = self.extractor.extract(p_bad, sample_id="s_txt_bad")
        self.assertGreater(rec_bad.features["encoding_anomaly_ratio"], 0.0)

    def test_pdf_payload_and_reproducibility(self):
        payload = {"original_file": "a/b.pdf", "pages": 2, "text": "Receipt Total: 45.00\n" * 10}
        r1 = self.extractor.extract(payload, sample_id="s_pdf", explicit_format="PDF", source_group="h1", partition="train")
        r2 = self.extractor.extract(payload, sample_id="s_pdf", explicit_format="PDF", source_group="h1", partition="train")
        self.assertEqual(r1.features, r2.features)
        self.assertEqual(r1.features["is_document_pdf"], 1)
        self.assertEqual(r1.features["app_missing_ratio"], 0)
        self.assertTrue(math.isnan(r1.features["missing_value_ratio"]))

        empty_payload = {"original_file": "a/empty.pdf", "pages": 1, "text": ""}
        r_empty = self.extractor.extract(empty_payload, sample_id="s_pdf_empty", explicit_format="PDF")
        self.assertEqual(r_empty.features["extraction_failed"], 1)

    def test_prepared_feature_dataset_leakage_and_lineage(self):
        feat_csv = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "..", "EDQI New Dataset", "Prepared", "Features", "universal_features_v1.csv")
        )
        if not os.path.exists(feat_csv):
            self.skipTest("universal_features_v1.csv not generated")
        df = pd.read_csv(feat_csv)
        self.assertTrue(df["sample_id"].is_unique)
        pdf = df[df["format"] == "PDF"]
        tr = set(pdf[pdf["partition"] == "train"]["source_group"])
        va = set(pdf[pdf["partition"] == "val"]["source_group"])
        te = set(pdf[pdf["partition"] == "test"]["source_group"])
        self.assertEqual(len(tr & va), 0)
        self.assertEqual(len(tr & te), 0)
        self.assertEqual(len(va & te), 0)
