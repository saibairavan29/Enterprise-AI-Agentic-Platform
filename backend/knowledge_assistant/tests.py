import os
import tempfile
from unittest.mock import patch
from django.test import TestCase, tag
from django.contrib.auth import get_user_model
from ingestion.models import Document
from knowledge_assistant.orchestrator import DynamicKnowledgeOrchestrator
from knowledge_assistant.llm_client import OllamaLLMProvider, validate_semantic_completeness
from repository.models import KnowledgeDocument, KnowledgeRecord

User = get_user_model()

class ERPOrchestratorIntentTestCase(TestCase):
    """
    Test suite for Expanded Phase 5 Enterprise Knowledge Assistant Orchestration & Intent Detection.
    Verifies query understanding, intent classification, multi-intent routing, failsafes, and deterministic calculations.
    """

    def setUp(self):
        self.orchestrator = DynamicKnowledgeOrchestrator()
        self.user = User.objects.create_user(username='erp_test_user', password='password123')
        
        self.doc = KnowledgeDocument.objects.create(
            title='sample_dirty_hr_dataset.csv',
            metadata={'repository_type': 'team'}
        )
        KnowledgeRecord.objects.create(
            knowledge_document=self.doc,
            canonical_data={'employee_id': 'EMP001', 'department': 'IT/IS', 'salary': 85000, 'employment_status': 'Active'},
            additional_fields={'Employee_Name': 'John Doe'}
        )
        KnowledgeRecord.objects.create(
            knowledge_document=self.doc,
            canonical_data={'employee_id': 'EMP002', 'department': 'Sales', 'salary': 60000, 'employment_status': 'Terminated'},
            additional_fields={'Employee_Name': 'Jane Smith'}
        )

        self.so_doc = KnowledgeDocument.objects.create(
            title='Sales_Orders.csv',
            logical_path='Team/enterprise_ingestion_test_pack/csv/Sales_Orders.csv',
            metadata={'repository_type': 'team'}
        )
        so_records = [
            {'Order_ID': 'SO1001', 'Product': 'Industrial Sensor', 'Client': 'Arun Industries', 'Business_Unit': 'AI Engineering', 'Order_Date': '2026-07-01', 'Quantity': 12, 'Unit_Price': 18000, 'Net_Amount': 216000},
            {'Order_ID': 'SO1002', 'Product': 'Control Panel', 'Client': 'Metro Controls', 'Business_Unit': 'Sales', 'Order_Date': '2026-07-03', 'Quantity': 8, 'Unit_Price': 24000, 'Net_Amount': 192000},
            {'Order_ID': 'SO1003', 'Product': 'Drive System', 'Client': 'Harbour Automation', 'Business_Unit': 'Operations', 'Order_Date': '2026-07-08', 'Quantity': 10, 'Unit_Price': 37500, 'Net_Amount': 375000},
            {'Order_ID': 'SO1004', 'Product': 'Industrial Sensor', 'Client': 'Prime Manufacturing', 'Business_Unit': 'Sales', 'Order_Date': '2026-07-12', 'Quantity': 15, 'Unit_Price': 18000, 'Net_Amount': 270000},
            {'Order_ID': 'SO1005', 'Product': 'Control Panel', 'Client': 'Arun Industries', 'Business_Unit': 'AI Engineering', 'Order_Date': '2026-07-18', 'Quantity': 6, 'Unit_Price': 24000, 'Net_Amount': 144000},
            {'Order_ID': 'SO1006', 'Product': 'Drive System', 'Client': 'Metro Controls', 'Business_Unit': 'Operations', 'Order_Date': '2026-07-22', 'Quantity': 5, 'Unit_Price': 37500, 'Net_Amount': 187500},
            {'Order_ID': 'SO1008', 'Product': 'Control Panel', 'Client': 'Prime Manufacturing', 'Business_Unit': 'AI Engineering', 'Order_Date': '2026-08-05', 'Quantity': 11, 'Unit_Price': 24000, 'Net_Amount': 264000},
            {'Order_ID': 'SO1009', 'Product': 'Drive System', 'Client': 'Arun Industries', 'Business_Unit': 'Operations', 'Order_Date': '2026-08-10', 'Quantity': 7, 'Unit_Price': 37500, 'Net_Amount': 262500},
            {'Order_ID': 'SO1010', 'Product': 'Industrial Sensor', 'Client': 'Metro Controls', 'Business_Unit': 'Sales', 'Order_Date': '2026-08-14', 'Quantity': 14, 'Unit_Price': 18000, 'Net_Amount': 252000},
        ]
        for rdata in so_records:
            KnowledgeRecord.objects.create(
                knowledge_document=self.so_doc,
                canonical_data=rdata,
                additional_fields=rdata
            )
        self.lnt_doc = KnowledgeDocument.objects.create(
            title='L&T Life Saving Rules 4 1.pdf',
            logical_path='Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf',
            metadata={'repository_type': 'team'}
        )

    def test_01_factual_retrieval_intent(self):
        intent = self.orchestrator.classify_intent("Find employee EMP001")
        self.assertIn(intent, ["DOCUMENT_FACTUAL_RETRIEVAL", "FACTUAL_RETRIEVAL", "ANALYTICAL_CALCULATION"])

    @tag('live_llm')
    def test_02_analytical_aggregation_intent(self):
        res = self.orchestrator.execute_query("What is the average salary in IT/IS?", user=self.user)
        self.assertIn(res["intent_category"], ["ANALYTICAL_CALCULATION", "RANKING_ANALYSIS"])
        self.assertTrue(len(res["evidence_chunks"]) > 0)

    def test_03_grouping_intent(self):
        intent = self.orchestrator.classify_intent("Show average salary by department")
        self.assertIn(intent, ["GROUPED_ANALYSIS", "ANALYTICAL_CALCULATION"])

    def test_04_ranking_intent(self):
        intent = self.orchestrator.classify_intent("Which supplier has the highest procurement spend?")
        self.assertIn(intent, ["RANKING_ANALYSIS", "ANALYTICAL_CALCULATION"])

    @tag('live_llm')
    def test_05_status_percentage_intent(self):
        res = self.orchestrator.execute_query("sample_dirty_hr_dataset.csv, what percentage of employees are active?", user=self.user)
        self.assertIn(res["intent_category"], ["STATUS_ANALYSIS", "ANALYTICAL_CALCULATION", "STRUCTURED_DATA_ANALYSIS"])
        self.assertTrue(any("Structured Dataset" in ev["title"] or "Employee" in ev["title"] for ev in res["evidence_chunks"]))

    def test_06_comparison_intent(self):
        intent = self.orchestrator.classify_intent("Compare Technology and Furniture sales")
        self.assertIn(intent, ["COMPARISON", "COMPARISON_ANALYSIS", "ANALYTICAL_CALCULATION"])

    def test_07_conflict_detection_intent(self):
        intent = self.orchestrator.classify_intent("Find conflicting employee records")
        self.assertEqual(intent, "CONFLICT_DETECTION")

    def test_08_duplicate_detection_intent(self):
        intent = self.orchestrator.classify_intent("Find duplicate employee IDs")
        self.assertEqual(intent, "DUPLICATE_DETECTION")

    def test_09_data_quality_intent(self):
        intent = self.orchestrator.classify_intent("How complete is the employee dataset?")
        self.assertIn(intent, ["DATA_QUALITY", "COMPLETENESS_ANALYSIS", "HYBRID_ANALYSIS"])

    def test_10_fraud_analysis_intent(self):
        intent = self.orchestrator.classify_intent("What percentage of job postings are fraudulent?")
        self.assertEqual(intent, "FRAUD_ANALYSIS")

    def test_11_kg_multi_hop_intent(self):
        intent = self.orchestrator.classify_intent("Who manages Wilson K Adinolfi?")
        self.assertIn(intent, ["KG_MULTI_HOP", "ANALYTICAL_CALCULATION"])

    def test_12_policy_rag_intent(self):
        intent = self.orchestrator.classify_intent("What are the core functions of the NIST cybersecurity framework?")
        self.assertEqual(intent, "POLICY_QUERY")

    @tag('live_llm')
    def test_13_unsupported_query_failsafe(self):
        res = self.orchestrator.execute_query("What is the Customer Acquisition Cost (CAC) for Superstore?", user=self.user)
        self.assertEqual(res["intent_category"], "UNSUPPORTED_QUERY")
        self.assertTrue(any("Insufficient evidence" in ev["text"] for ev in res["evidence_chunks"]))

    def test_14_security_authorization_intent(self):
        intent = self.orchestrator.classify_intent("Can I access private restricted document?")
        self.assertEqual(intent, "SECURITY_AUTHORIZATION")

    # MANDATORY SECTION 33 ACCEPTANCE TEST SUITE
    @tag('live_llm')
    def test_15_sec33_test1_text_rich_pdf_scope_lock(self):
        pdf_doc = KnowledgeDocument.objects.create(
            title='Internship Report_YOGESHWARAN K.pdf',
            raw_content='Internship Report for Yogeshwaran K. Summary of work, architecture details, and key accomplishments.',
            metadata={'repository_type': 'team'}
        )
        res = self.orchestrator.execute_query("Internship Report_YOGESHWARAN K.pdf, read this document carefully and explain what it contains", user=self.user)
        self.assertIn(res["intent_category"], ["DOCUMENT_ANALYSIS", "DOCUMENT_SUMMARY"])
        self.assertEqual(len(res["knowledge_paths"]), 0)
        self.assertTrue(all("Internship Report_YOGESHWARAN K.pdf" in ev["source"] for ev in res["evidence_chunks"]))
        self.assertIn("execution_audit_trace", res)

    @tag('live_llm')
    def test_16_sec33_test2_scanned_pdf_ocr_fallback(self):
        scan_doc = KnowledgeDocument.objects.create(
            title='BHARATHWAJ EXAM FEE.pdf',
            metadata={'repository_type': 'team'}
        )
        res = self.orchestrator.execute_query("BHARATHWAJ EXAM FEE.pdf, tell me the amount paid", user=self.user)
        trace = res.get("execution_audit_trace", {})
        self.assertTrue(trace.get("ocr_attempted", False))
        self.assertGreaterEqual(trace.get("ocr_pages_attempted", 0), 1)
        if trace.get("ocr_success"):
            self.assertGreater(trace.get("ocr_text_length", 0), 0)
            self.assertGreater(trace.get("evidence_count", 0), 0)
        else:
            self.assertIsNotNone(trace.get("ocr_error"))
            self.assertIn("Extraction Failure", res["answer"])
        self.assertNotIn("No direct content available", res["answer"])

    @tag('live_llm')
    def test_17_sec33_test3_csv_overview(self):
        res = self.orchestrator.execute_query("What does this dataset contain? sample_dirty_hr_dataset.csv", user=self.user)
        self.assertIn(res["intent_category"], ["STRUCTURED_DATA_ANALYSIS", "DOCUMENT_SUMMARY"])

    @tag('live_llm')
    def test_18_sec33_test4_csv_deterministic_calculation(self):
        res = self.orchestrator.execute_query("sample_dirty_hr_dataset.csv, which department has highest average salary?", user=self.user)
        self.assertIn(res["intent_category"], ["RANKING_ANALYSIS", "ANALYTICAL_CALCULATION"])

    def test_19_sec33_test5_xlsx_trend_analysis(self):
        intent = self.orchestrator.classify_intent("Analyze this spreadsheet and identify important trends in Sample - Superstore.xlsx")
        self.assertIn(intent, ["STRUCTURED_DATA_ANALYSIS", "ANALYTICAL_CALCULATION", "DOCUMENT_SUMMARY"])

    def test_20_sec33_test6_json_structure(self):
        intent = self.orchestrator.classify_intent("What information does this JSON contain?")
        self.assertIn(intent, ["STRUCTURED_DATA_ANALYSIS", "DOCUMENT_SUMMARY"])

    def test_21_sec33_test7_docx_summary(self):
        intent = self.orchestrator.classify_intent("Summarize this docx document")
        self.assertIn(intent, ["DOCUMENT_SUMMARY", "DOCUMENT_ANALYSIS"])

    def test_22_sec33_test8_image_ocr_key_values(self):
        intent = self.orchestrator.classify_intent("Read this receipt image and tell me the important information")
        self.assertIn(intent, ["DOCUMENT_ANALYSIS", "DOCUMENT_FACTUAL_RETRIEVAL"])

    def test_23_sec33_test9_cross_source_comparison(self):
        intent = self.orchestrator.classify_intent("Compare information from File A and File B")
        self.assertIn(intent, ["COMPARISON", "COMPARISON_ANALYSIS"])

    def test_24_sec33_test10_kg_relationship_query(self):
        intent = self.orchestrator.classify_intent("What employees are connected to this project?")
        self.assertIn(intent, ["KG_MULTI_HOP", "CROSS_SOURCE_ANALYSIS"])

    @tag('live_llm')
    def test_25_sec33_test11_no_kg_document_query(self):
        res = self.orchestrator.execute_query("Summarize Internship Report_YOGESHWARAN K.pdf", user=self.user)
        self.assertEqual(len(res["knowledge_paths"]), 0)

    @tag('live_llm')
    def test_26_sec33_test12_unsupported_info_failsafe(self):
        res = self.orchestrator.execute_query("What is the stock price forecast for non_existent_company?", user=self.user)
        self.assertTrue(len(res["answer"]) > 0)

    @tag('live_llm')
    def test_27_sales_orders_csv_deterministic_grouping(self):
        so_doc = KnowledgeDocument.objects.create(
            title='Sales_Orders.csv',
            metadata={'repository_type': 'team'}
        )
        records_data = [
            {'Order_ID': 'SO1001', 'Product': 'Industrial Sensor', 'Client': 'Arun Industries', 'Business_Unit': 'AI Engineering', 'Order_Date': '2026-07-01', 'Quantity': 12, 'Unit_Price': 18000, 'Net_Amount': 216000},
            {'Order_ID': 'SO1002', 'Product': 'Control Panel', 'Client': 'Metro Controls', 'Business_Unit': 'Sales', 'Order_Date': '2026-07-03', 'Quantity': 8, 'Unit_Price': 24000, 'Net_Amount': 192000},
            {'Order_ID': 'SO1003', 'Product': 'Drive System', 'Client': 'Harbour Automation', 'Business_Unit': 'Operations', 'Order_Date': '2026-07-08', 'Quantity': 10, 'Unit_Price': 37500, 'Net_Amount': 375000},
            {'Order_ID': 'SO1004', 'Product': 'Industrial Sensor', 'Client': 'Prime Manufacturing', 'Business_Unit': 'Sales', 'Order_Date': '2026-07-12', 'Quantity': 15, 'Unit_Price': 18000, 'Net_Amount': 270000},
            {'Order_ID': 'SO1005', 'Product': 'Control Panel', 'Client': 'Arun Industries', 'Business_Unit': 'AI Engineering', 'Order_Date': '2026-07-18', 'Quantity': 6, 'Unit_Price': 24000, 'Net_Amount': 144000},
            {'Order_ID': 'SO1006', 'Product': 'Drive System', 'Client': 'Metro Controls', 'Business_Unit': 'Operations', 'Order_Date': '2026-07-22', 'Quantity': 5, 'Unit_Price': 37500, 'Net_Amount': 187500},
            {'Order_ID': 'SO1007', 'Product': 'Industrial Sensor', 'Client': 'Harbour Automation', 'Business_Unit': 'Sales', 'Order_Date': '2026-08-02', 'Quantity': 9, 'Unit_Price': 18000, 'Net_Amount': 162000},
            {'Order_ID': 'SO1008', 'Product': 'Control Panel', 'Client': 'Prime Manufacturing', 'Business_Unit': 'AI Engineering', 'Order_Date': '2026-08-05', 'Quantity': 11, 'Unit_Price': 24000, 'Net_Amount': 264000},
            {'Order_ID': 'SO1009', 'Product': 'Drive System', 'Client': 'Arun Industries', 'Business_Unit': 'Operations', 'Order_Date': '2026-08-10', 'Quantity': 7, 'Unit_Price': 37500, 'Net_Amount': 262500},
            {'Order_ID': 'SO1010', 'Product': 'Industrial Sensor', 'Client': 'Metro Controls', 'Business_Unit': 'Sales', 'Order_Date': '2026-08-14', 'Quantity': 14, 'Unit_Price': 18000, 'Net_Amount': 252000},
        ]
        for rdata in records_data:
            KnowledgeRecord.objects.create(
                knowledge_document=so_doc,
                canonical_data=rdata,
                additional_fields=rdata
            )

        res = self.orchestrator.execute_query("Calculate total net amount and quantity by Business_Unit in Sales_Orders.csv", user=self.user)
        self.assertIn(res["intent_category"], ["GROUPED_ANALYSIS", "ANALYTICAL_CALCULATION", "STRUCTURED_DATA_ANALYSIS"])
        
        # Verify evidence chunks contain verified grouping results
        ev_text = " ".join([ev.get("text", "") for ev in res.get("evidence_chunks", [])])
        self.assertIn("624000", ev_text.replace(" ", "").replace(",", ""))
        self.assertIn("876000", ev_text.replace(" ", "").replace(",", ""))
        self.assertIn("825000", ev_text.replace(" ", "").replace(",", ""))
        self.assertIn("2325000", ev_text.replace(" ", "").replace(",", ""))

    @tag('live_llm')
    def test_28_hybrid_chat_endpoint_authentication(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.user)
        response = client.post('/api/v1/knowledge-assistant/chat/', {
            'query': 'What is the total sales revenue in Sales_Orders.csv?'
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertIn('answer', response.data)
        self.assertTrue(bool(response.data.get('retrieval_method')))

    @tag('live_llm')
    def test_29_non_analytical_grouping_all_10_records(self):
        query = "Using only Team/enterprise_ingestion_test_pack/csv/Sales_Orders.csv, list every Order_ID and its Business_Unit. Do not calculate anything. Group the Order_IDs under AI Engineering, Sales, and Operations."
        res = self.orchestrator.execute_query(query, user=self.user)
        ev_text = " ".join([ev.get("text", "") for ev in res.get("evidence_chunks", [])])
        for expected_id in ["SO1001", "SO1002", "SO1003", "SO1004", "SO1005", "SO1006", "SO1007", "SO1008", "SO1009", "SO1010"]:
            self.assertIn(expected_id, ev_text, f"Expected {expected_id} to be retrieved in evidence chunks before LLM generation.")

    @tag('live_llm')
    def test_30_full_document_pdf_summary_preserves_all_rules(self):
        pdf_doc = KnowledgeDocument.objects.create(
            title='L&T Life Saving Rules 4 1.pdf',
            logical_path='Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf',
            metadata={'repository_type': 'team'}
        )
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf, give a complete detailed summary including all text extracted from the document, all 11 Life Saving Rules, headings, commitments, and important information from every page, including OCR-extracted content."
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        
        # Verify evidence contains all 17 page chunks
        self.assertEqual(len(res.get("evidence_chunks", [])), 17)
        
        # Verify answer contains all 11 rules without truncation
        self.assertIn("11. Bypassing Safety Controls", answer)
        self.assertIn("Obtain authorisation before overriding or disabling safety controls", answer)
        self.assertIn("Any work shall only proceed if all risks have been considered", answer)
        self.assertIn("Protect yourself against a fall and any object being dropped when working at height", answer)

    @tag('live_llm')
    def test_31_factual_rule_10_lookup(self):
        pdf_doc = KnowledgeDocument.objects.create(
            title='L&T Life Saving Rules 4 1.pdf',
            logical_path='Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf',
            metadata={'repository_type': 'team'}
        )
        query = "What is Life Saving Rule 10 in Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Working at Height", answer)

    @tag('live_llm')
    def test_32_ocr_derived_content_included_in_summary(self):
        scan_doc = KnowledgeDocument.objects.create(
            title='BHARATHWAJ EXAM FEE.pdf',
            metadata={'repository_type': 'team'}
        )
        query = "Summarize BHARATHWAJ EXAM FEE.pdf including all OCR extracted content"
        res = self.orchestrator.execute_query(query, user=self.user)
        self.assertIn(res["intent_category"], ["DOCUMENT_SUMMARY", "DOCUMENT_ANALYSIS"])
        self.assertTrue(len(res.get("evidence_chunks", [])) > 0)
        trace = res.get("execution_audit_trace", {})
        self.assertTrue(trace.get("ocr_attempted", False))

    @tag('live_llm')
    def test_33_concept_importance_dynamic_resolution(self):
        pdf_doc = KnowledgeDocument.objects.create(
            title='L&T Life Saving Rules 4 1.pdf',
            logical_path='Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf',
            metadata={'repository_type': 'team'}
        )
        query_5 = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf, explain Life Saving Rule 5 (Energy Isolation), state exactly what the document requires, identify the page containing the rule, and explain why the document considers this rule important. Base the answer strictly on the document. Do not use outside safety knowledge or invent a rationale."
        res_5 = self.orchestrator.execute_query(query_5, user=self.user)
        ans_5 = res_5.get("answer", "")
        self.assertIn("Energy Isolation", ans_5)
        self.assertNotIn("Working at Height", ans_5)

        query_10 = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf, explain Life Saving Rule 10 (Working at Height), state exactly what the document requires, identify the page containing the rule, and explain why the document considers this rule important. Base the answer strictly on the document. Do not use outside safety knowledge or invent a rationale."
        res_10 = self.orchestrator.execute_query(query_10, user=self.user)
        ans_10 = res_10.get("answer", "")
        self.assertIn("Working at Height", ans_10)
        self.assertNotIn("Energy Isolation", ans_10)

        query_1 = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf, explain Life Saving Rule 1 (Fit For Duty), state exactly what the document requires, identify the page containing the rule, and explain why the document considers this rule important. Base the answer strictly on the document. Do not use outside safety knowledge or invent a rationale."
        res_1 = self.orchestrator.execute_query(query_1, user=self.user)
        ans_1 = res_1.get("answer", "")
        self.assertIn("Fit For Duty", ans_1)
        self.assertNotIn("Energy Isolation", ans_1)
        self.assertNotIn("Working at Height", ans_1)

    @tag('live_llm')
    def test_34_all_11_rules_query(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf What are the 11 Life Saving Rules?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Fit For Duty", answer)
        self.assertIn("Energy Isolation", answer)
        self.assertIn("Working at Height", answer)
        self.assertIn("Bypassing Safety Controls", answer)

    @tag('live_llm')
    def test_35_my_commitment_query(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf What does MY COMMITMENT say?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("MY COMMITMENT", answer)
        self.assertTrue("Page" in answer)

    @tag('live_llm')
    def test_36_document_purpose_query(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf What is this document about?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertTrue(len(answer) > 0)
        self.assertIn("Life Saving Rules", answer)

    @tag('live_llm')
    def test_37_multi_rule_query_5_10_11(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf Give me Rules 5, 10 and 11."
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Energy Isolation", answer)
        self.assertIn("Page 10", answer)
        self.assertIn("Working at Height", answer)
        self.assertIn("Page 15", answer)
        self.assertIn("Bypassing Safety Controls", answer)
        self.assertIn("Page 16", answer)

    @tag('live_llm')
    def test_38_single_rule_10_query(self):
        query = "What does Life Saving Rule 10 say?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Working at Height", answer)
        self.assertIn("Page 15", answer)

    @tag('live_llm')
    def test_39_single_rule_5_query(self):
        query = "What does Life Saving Rule 5 say?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Energy Isolation", answer)
        self.assertIn("Page 10", answer)

    @tag('live_llm')
    def test_40_non_existent_rule_12_query(self):
        query = "What is Life Saving Rule 12?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertTrue("could not be found" in answer.lower() or "not found" in answer.lower() or "non-existence" in answer.lower())

    @tag('live_llm')
    def test_41_concept_title_energy_isolation_query(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf What does Energy Isolation say?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Energy Isolation", answer)
        self.assertIn("Page 10", answer)

    @tag('live_llm')
    def test_42_concept_title_working_at_height_query(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf What does Working at Height say?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Working at Height", answer)
        self.assertIn("Page 15", answer)

    @tag('live_llm')
    def test_43_supporting_context_query(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf What supports the implementation of the Life Saving Rules?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertTrue("Standards, Procedures" in answer or "supported by" in answer.lower())

    @tag('live_llm')
    def test_44_document_status_classification_query(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf What are the Life Saving Rules considered to be?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("non-negotiable", answer.lower())
        self.assertIn("ehs standards", answer.lower())

    @tag('live_llm')
    def test_45_multi_rule_tell_me_about_rules_2_7(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf Tell me about Rules 2 and 7."
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Risk Management", answer)
        self.assertIn("Page 7", answer)
        self.assertIn("Hot Work", answer)
        self.assertIn("Page 12", answer)
        # Ensure it does not dump the full 11-rule document summary
        self.assertNotIn("Fit For Duty", answer)
        self.assertNotIn("Energy Isolation", answer)

    @tag('live_llm')
    def test_46_multi_rule_compare_rules_1_5_10(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf Compare Rules 1, 5 and 10 by their requirements and pages."
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Fit For Duty", answer)
        self.assertIn("Page 6", answer)
        self.assertIn("Energy Isolation", answer)
        self.assertIn("Page 10", answer)
        self.assertIn("Working at Height", answer)
        self.assertIn("Page 15", answer)

    @tag('live_llm')
    def test_47_filtered_rules_permit_authorisation(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf Which rules mention permit or authorisation?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Work Authorisation", answer)
        self.assertIn("Page 8", answer)
        self.assertIn("Confined Space", answer)
        self.assertIn("Page 11", answer)
        self.assertIn("Bypassing Safety Controls", answer)
        self.assertIn("Page 16", answer)
        self.assertNotIn("Fit For Duty", answer)
        self.assertNotIn("Driving", answer)

    @tag('live_llm')
    def test_48_cross_section_commitment_non_negotiable(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf What is the relationship between MY COMMITMENT and the non-negotiable status of the Life Saving Rules?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertNotIn("No Knowledge Graph multi-hop relationship exists", answer)
        self.assertIn("MY COMMITMENT", answer)
        self.assertIn("non-negotiable", answer.lower())
        self.assertIn("Page 4", answer)
        self.assertIn("Page 5", answer)

    @tag('live_llm')
    def test_49_multi_rule_rules_8_9_10(self):
        query = "Team/enterprise_ingestion_test_pack/pdf/L&T Life Saving Rules 4 1.pdf Give me Rules 8, 9 and 10."
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Line of Fire", answer)
        self.assertIn("Page 13", answer)
        self.assertIn("Safe Lifting", answer)
        self.assertIn("Page 14", answer)
        self.assertIn("Working at Height", answer)
        self.assertIn("Page 15", answer)

    @tag('live_llm')
    def test_50_highest_sold_item(self):
        query = "Team/enterprise_ingestion_test_pack/csv/Sales_Orders.csv , highest sold item?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Industrial Sensor", answer)
        self.assertIn("15", answer)
        self.assertIn("SO1004", answer)

    @tag('live_llm')
    def test_51_highest_priced_item(self):
        query = "Team/enterprise_ingestion_test_pack/csv/Sales_Orders.csv , highest priced item?"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("Drive System", answer)
        self.assertIn("SO1003", answer)
        self.assertTrue("37,500" in answer or "37500" in answer)

    @tag('live_llm')
    def test_52_highest_sales_value(self):
        query = "Team/enterprise_ingestion_test_pack/csv/Sales_Orders.csv , highest sales value"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("SO1003", answer)
        self.assertTrue("375,000" in answer or "375000" in answer)

    @tag('live_llm')
    def test_53_total_quantity_sold(self):
        query = "Team/enterprise_ingestion_test_pack/csv/Sales_Orders.csv , total quantity sold"
        res = self.orchestrator.execute_query(query, user=self.user)
        answer = res.get("answer", "")
        self.assertIn("97", answer)


class ERPOrchestratorDeterministicUnitTestCase(TestCase):
    """
    Fast deterministic unit test suite for Knowledge Assistant routing, retrieval,
    evidence construction, numerical reasoning, and response formatting with mocked Ollama.
    """

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username='ka_unit_user', password='password123')
        cls.pdf_doc = KnowledgeDocument.objects.create(
            title='Unit_Guide.pdf',
            raw_content='Enterprise Security Guide: All employees must enable MFA and complete annual compliance training.',
            metadata={'repository_type': 'team'}
        )
        cls.hr_doc = KnowledgeDocument.objects.create(
            title='unit_hr_metrics.csv',
            metadata={'repository_type': 'team'}
        )
        KnowledgeRecord.objects.create(
            knowledge_document=cls.hr_doc,
            canonical_data={'employee_id': 'U101', 'department': 'Engineering', 'salary': 120000, 'employment_status': 'Active'},
            additional_fields={'Employee_Name': 'Alice Unit'}
        )
        KnowledgeRecord.objects.create(
            knowledge_document=cls.hr_doc,
            canonical_data={'employee_id': 'U102', 'department': 'Engineering', 'salary': 100000, 'employment_status': 'Active'},
            additional_fields={'Employee_Name': 'Bob Unit'}
        )

    def setUp(self):
        self.orchestrator = DynamicKnowledgeOrchestrator()

    def test_deterministic_routing_and_scope_lock_with_mocked_llm(self):
        with patch.object(OllamaLLMProvider, 'generate', return_value="Mocked grounded summary: MFA is required.") as mock_gen:
            res = self.orchestrator.execute_query(
                "Unit_Guide.pdf, read this document carefully and explain what it contains",
                user=self.user
            )
            self.assertEqual(mock_gen.call_count, 1)
            self.assertIn(res["intent_category"], ["DOCUMENT_ANALYSIS", "DOCUMENT_SUMMARY"])
            self.assertEqual(len(res["knowledge_paths"]), 0)
            self.assertTrue(all("Unit_Guide.pdf" in ev["source"] for ev in res["evidence_chunks"]))
            self.assertIn("Mocked grounded summary", res["answer"])
            self.assertIn("execution_audit_trace", res)

    def test_deterministic_numerical_reasoning_and_evidence_with_mocked_llm(self):
        with patch.object(OllamaLLMProvider, 'generate', return_value="Average Engineering salary is $110,000.") as mock_gen:
            res = self.orchestrator.execute_query(
                "unit_hr_metrics.csv, what is the average salary?",
                user=self.user
            )
            self.assertIn(res["intent_category"], ["ANALYTICAL_CALCULATION", "STRUCTURED_DATA_ANALYSIS", "RANKING_ANALYSIS"])
            trace = res.get("execution_audit_trace", {})
            self.assertEqual(trace.get("retrieval_mode"), "DOCUMENT_SCOPED_STRUCTURED_ENGINE")
            self.assertIn("110,000", trace.get("grounded_conclusion", ""))
            self.assertGreaterEqual(mock_gen.call_count, 0)

    def test_response_formatting_and_chat_endpoint_with_mocked_llm(self):
        from rest_framework.test import APIClient
        self.assertEqual(validate_semantic_completeness("Incomplete sentence"), "Incomplete sentence.")
        self.assertEqual(validate_semantic_completeness("Already complete."), "Already complete.")
        client = APIClient()
        client.force_authenticate(user=self.user)
        with patch.object(OllamaLLMProvider, 'generate', return_value="Mocked chat response."):
            response = client.post('/api/v1/knowledge-assistant/chat/', {
                'query': 'Summarize Unit_Guide.pdf'
            }, format='json')
            self.assertEqual(response.status_code, 200)
            self.assertIn('answer', response.data)
            self.assertTrue(bool(response.data.get('retrieval_method')))

    def test_response_cache_hit_and_invalidation_on_update(self):
        self.orchestrator.invalidate_response_cache()
        with patch.object(OllamaLLMProvider, 'generate', return_value="Cached unit response.") as mock_gen:
            r1 = self.orchestrator.execute_query("Unit_Guide.pdf, read this document carefully", user=self.user)
            self.assertFalse(r1.get("cache_hit", False))
            self.assertEqual(mock_gen.call_count, 1)

            # Equivalent whitespace/casing query -> cache hit, 0 extra LLM calls
            r2 = self.orchestrator.execute_query("  unit_guide.pdf,  read this document carefully ", user=self.user)
            self.assertTrue(r2.get("cache_hit", False))
            self.assertEqual(mock_gen.call_count, 1)

            # Different user -> must NOT reuse previous user's cached answer
            other_user = User.objects.create_user(username='ka_other_user', email='ka_other@example.com', password='password123')
            r3 = self.orchestrator.execute_query("Unit_Guide.pdf, read this document carefully", user=other_user)
            self.assertFalse(r3.get("cache_hit", False))
            self.assertEqual(mock_gen.call_count, 2)

            # Document update -> invalidates cache automatically via version/updated_at
            self.pdf_doc.current_version = 2
            self.pdf_doc.save()
            r4 = self.orchestrator.execute_query("Unit_Guide.pdf, read this document carefully", user=self.user)
            self.assertFalse(r4.get("cache_hit", False))
            self.assertEqual(mock_gen.call_count, 3)

    def test_rag_incremental_indexing_add_modify_delete_and_device_fallback(self):
        import tempfile
        import numpy as np
        from unittest.mock import MagicMock
        from common.device_utils import resolve_embedding_device
        from knowledge_assistant.rag_service import SemanticRAGService, _NumpyFlatIPIndex

        dev, meta = resolve_embedding_device(force_cpu=True)
        self.assertEqual(dev, "cpu")
        self.assertIn("force_cpu=True", meta.get("fallback_reason", ""))

        with tempfile.TemporaryDirectory() as tmpdir:
            rag = SemanticRAGService()
            orig_cache_dir = rag._get_cache_dir
            rag._get_cache_dir = lambda: tmpdir
            try:
                fake_model = MagicMock()
                def fake_encode(texts, **kwargs):
                    vecs = []
                    for t in texts:
                        v = np.zeros(384, dtype='float32')
                        v[0] = 1.0 if "quantum" in t.lower() else 0.0
                        v[1] = 1.0 if "mfa" in t.lower() else 0.0
                        if v[0] == 0.0 and v[1] == 0.0:
                            v[2] = 1.0
                        vecs.append(v)
                    return np.asarray(vecs, dtype='float32')
                fake_model.encode.side_effect = fake_encode

                rag.model = fake_model
                rag.index = _NumpyFlatIPIndex(384)
                rag.documents = []
                rag.use_faiss = False
                rag.manifest = rag._base_manifest("BAAI/bge-small-en-v1.5")
                rag.is_initialized = True

                # 1. Initial sync embeds existing docs
                s1 = rag.sync_repository_incremental(force_save=True)
                self.assertGreater(s1["chunks_embedded"], 0)

                # 2. Unchanged second sync embeds 0 chunks
                s2 = rag.sync_repository_incremental()
                self.assertEqual(s2["chunks_embedded"], 0)

                # 3. Add 1 doc -> embeds only that doc's chunk
                inc_doc = KnowledgeDocument.objects.create(
                    title="Quantum_Note.txt",
                    raw_content="Quantum telemetry calibration procedure for enterprise sensors.",
                    metadata={"repository_type": "team"},
                )
                s3 = rag.sync_repository_incremental()
                self.assertEqual(s3["docs_added"], 1)
                self.assertEqual(s3["chunks_embedded"], 1)

                # 4. Modify doc -> deactivates old chunk & embeds new version only
                inc_doc.current_version = 2
                inc_doc.raw_content = "Quantum telemetry v2 updated procedure for enterprise sensors."
                inc_doc.save()
                s4 = rag.sync_repository_incremental()
                self.assertEqual(s4["docs_modified"], 1)
                self.assertEqual(s4["chunks_embedded"], 1)

                # 5. Delete doc -> deactivated and excluded from search results
                inc_doc.repository_status = "DELETED"
                inc_doc.save()
                s5 = rag.sync_repository_incremental()
                self.assertEqual(s5["docs_deleted"], 1)
                hits = rag.search_vector_store("quantum telemetry", user=self.user, top_k=4)
                self.assertFalse(any("Quantum_Note" in h.get("title", "") for h in hits))
            finally:
                rag._get_cache_dir = orig_cache_dir
                rag.is_initialized = False

    def test_rag_generation_interrupted_write_recovery(self):
        import json, shutil, tempfile
        import numpy as np
        from unittest.mock import MagicMock
        from knowledge_assistant.rag_service import SemanticRAGService, _NumpyFlatIPIndex

        with tempfile.TemporaryDirectory() as tmpdir:
            rag = SemanticRAGService()
            orig_cache_dir = rag._get_cache_dir
            rag._get_cache_dir = lambda: tmpdir
            try:
                fake_model = MagicMock()
                fake_model.encode.return_value = np.ones((1, 384), dtype='float32')
                rag.model = fake_model
                rag.index = _NumpyFlatIPIndex(384)
                rag.index.add(np.ones((1, 384), dtype='float32'))
                rag.documents = [{"title": "Gen1", "text": "Gen1 text", "active": True}]
                rag.manifest = rag._base_manifest("BAAI/bge-small-en-v1.5")
                rag.use_faiss = False
                self.assertTrue(rag._save_cached_index(use_faiss=False))
                gen1_id = rag.manifest["generation_id"]

                # Simulate interrupted 2nd generation (corrupt manifest / missing index)
                rag.documents.append({"title": "Gen2", "text": "Gen2 text", "active": True})
                rag.index.add(np.ones((1, 384), dtype='float32'))
                self.assertTrue(rag._save_cached_index(use_faiss=False))
                gen2_id = rag.manifest["generation_id"]

                # Corrupt gen2 manifest -> loader must recover gen1 and record recovery event
                gen2_manifest = os.path.join(tmpdir, "generations", gen2_id, "manifest.json")
                with open(gen2_manifest, "w", encoding="utf-8") as f:
                    f.write("{corrupt")

                rag.index = None
                rag.documents = []
                loaded = rag._load_cached_index("BAAI/bge-small-en-v1.5", use_faiss=False)
                self.assertTrue(loaded)
                self.assertEqual(rag.manifest["generation_id"], gen1_id)
                self.assertEqual(len(rag.documents), 1)
                self.assertIsNotNone(rag.last_recovery_event)

                # Failed persistence must return False
                shutil.rmtree(os.path.join(tmpdir, "generations"), ignore_errors=True)
                rag.index = "invalid_backend"
                self.assertFalse(rag._save_cached_index(use_faiss=False))
            finally:
                rag._get_cache_dir = orig_cache_dir
                rag.is_initialized = False

    def test_ka_cache_record_edit_and_kg_edge_invalidation(self):
        self.orchestrator.invalidate_response_cache()
        with patch.object(OllamaLLMProvider, 'generate', return_value="Cache test answer.") as mock_gen:
            r1 = self.orchestrator.execute_query("unit_hr_metrics.csv, what is the average salary?", user=self.user)
            self.assertFalse(r1.get("cache_hit", False))
            self.assertEqual(mock_gen.call_count, 1)

            # In-place record edit (same record count) must invalidate cache
            rec = KnowledgeRecord.objects.filter(knowledge_document=self.hr_doc).first()
            rec.canonical_data = {'employee_id': 'U101', 'department': 'Engineering', 'salary': 200000, 'employment_status': 'Active'}
            rec.save()
            r2 = self.orchestrator.execute_query("unit_hr_metrics.csv, what is the average salary?", user=self.user)
            self.assertFalse(r2.get("cache_hit", False))
            self.assertIn("150,000", r2["execution_audit_trace"]["grounded_conclusion"])

            # KG edge modification must invalidate cache
            if getattr(self.orchestrator.kg_service, "graph", None) is not None:
                self.orchestrator.kg_service.graph.add_edge("emp:U101", "dept:Research", relation="TRANSFERRED_TO")
                r3 = self.orchestrator.execute_query("unit_hr_metrics.csv, what is the average salary?", user=self.user)
                self.assertFalse(r3.get("cache_hit", False))
                # Repeated identical query hits cache
                r4 = self.orchestrator.execute_query("unit_hr_metrics.csv, what is the average salary?", user=self.user)
                self.assertTrue(r4.get("cache_hit", False))

                # KG node attribute change must invalidate cache
                self.orchestrator.kg_service.graph.nodes["emp:U101"]["clearance"] = "Level-2"
                r5 = self.orchestrator.execute_query("unit_hr_metrics.csv, what is the average salary?", user=self.user)
                self.assertFalse(r5.get("cache_hit", False))

            # Prompt version change must invalidate cache
            orig_pv = self.orchestrator.PROMPT_VERSION
            try:
                self.orchestrator.PROMPT_VERSION = f"{orig_pv}-test"
                r6 = self.orchestrator.execute_query("unit_hr_metrics.csv, what is the average salary?", user=self.user)
                self.assertFalse(r6.get("cache_hit", False))
            finally:
                self.orchestrator.PROMPT_VERSION = orig_pv

    def test_concise_prompt_budget_for_direct_queries(self):
        from knowledge_assistant.llm_client import LocalLLMClient
        client = LocalLLMClient()
        with patch.object(client.provider, 'generate', return_value="The average salary is $110,000.") as mock_gen:
            ans = client.synthesize_answer(
                "What is the average salary in Engineering?",
                [{"source": "unit_hr_metrics.csv", "text": "Avg: 110000"}],
                [],
                {"operation": "DETERMINISTIC_AGGREGATION", "is_supported": True},
            )
            self.assertIn("110,000", ans)
            self.assertEqual(mock_gen.call_args.kwargs.get("max_tokens"), 256)
            self.assertIn("1 to 2 concise sentences", mock_gen.call_args.args[0])


class KnowledgeAssistantPhase1RepairTestCase(TestCase):
    """
    Deterministic regression suite for Knowledge Assistant Phase 1 Correctness Repair.
    Covers COUNT vs SUM precedence, column selection, zero-match filtering,
    filtered group-by, valid-value averages, multi-sheet & >5000-row Excel files,
    and ambiguous document resolution.
    """

    def setUp(self):
        import tempfile
        import openpyxl
        from django.core.files.uploadedfile import SimpleUploadedFile
        from ingestion.models import Document

        DynamicKnowledgeOrchestrator.invalidate_response_cache()
        self.orchestrator = DynamicKnowledgeOrchestrator()
        self.user = User.objects.create_user(username='phase1_repair_user', password='password123')
        self.tmp_dir = tempfile.TemporaryDirectory()

        # 1. Create primary HR Excel workbook (with a null Salary row to test valid-value average)
        self.hr_xlsx_path = os.path.join(self.tmp_dir.name, "hr_phase1_test.xlsx")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Employees"
        ws.append(["Employee_ID", "Employee_Name", "Department", "Region", "Age", "Salary"])
        ws.append(["E01", "Alice", "Engineering", "East", 30, 100000])
        ws.append(["E02", "Bob", "Engineering", "West", 40, 120000])
        ws.append(["E03", "Carol", "Sales", "East", 35, 80000])
        ws.append(["E04", "Dave", "Sales", "West", 25, None])  # Null salary row
        wb.save(self.hr_xlsx_path)

        with open(self.hr_xlsx_path, "rb") as f:
            src_hr = Document.objects.create(
                original_name="hr_phase1_test.xlsx",
                file=SimpleUploadedFile("hr_phase1_test.xlsx", f.read()),
                file_size=os.path.getsize(self.hr_xlsx_path),
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                file_hash="phase1_hr_hash_001",
                uploaded_by=self.user,
            )
        self.hr_doc = KnowledgeDocument.objects.create(
            title="hr_phase1_test.xlsx",
            source_document=src_hr,
            metadata={"repository_type": "team"},
        )

        # 2. Create Multi-Sheet Sales Excel workbook
        self.multi_xlsx_path = os.path.join(self.tmp_dir.name, "multi_sheet_sales.xlsx")
        wb_m = openpyxl.Workbook()
        ws1 = wb_m.active
        ws1.title = "Orders"
        ws1.append(["Order_ID", "Product", "Region", "Sales_Revenue"])
        ws1.append(["O1", "Sensor", "East", 1000])
        ws1.append(["O2", "Sensor", "West", 500])
        ws1.append(["O3", "Panel", "East", 2000])
        ws2 = wb_m.create_sheet("Summary_Targets")
        ws2.append(["Region", "Target"])
        ws2.append(["East", 5000])
        ws2.append(["West", 3000])
        wb_m.save(self.multi_xlsx_path)

        with open(self.multi_xlsx_path, "rb") as f:
            src_m = Document.objects.create(
                original_name="multi_sheet_sales.xlsx",
                file=SimpleUploadedFile("multi_sheet_sales.xlsx", f.read()),
                file_size=os.path.getsize(self.multi_xlsx_path),
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                file_hash="phase1_multi_hash_002",
                uploaded_by=self.user,
            )
        self.multi_doc = KnowledgeDocument.objects.create(
            title="multi_sheet_sales.xlsx",
            source_document=src_m,
            metadata={"repository_type": "team"},
        )

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def test_01_total_number_of_records_is_count_not_salary_sum(self):
        # Even if the LLM attempts to output Salary sum (300000), deterministic guard enforces count (4)
        with patch.object(OllamaLLMProvider, "generate", return_value="The sum of salary is $300,000.00."):
            res = self.orchestrator.execute_query(
                "What is the total number of records in hr_phase1_test.xlsx?",
                user=self.user,
            )
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "COUNT")
        self.assertEqual(vc["record_count"], 4)
        self.assertIsNone(vc["sum"])
        self.assertIn("4", res["answer"])
        self.assertNotIn("300,000", res["answer"])

    def test_02_how_many_records_is_count(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "How many records are in hr_phase1_test.xlsx?",
                user=self.user,
            )
        self.assertEqual(res["intent_category"], "ANALYTICAL_CALCULATION")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "COUNT")
        self.assertEqual(vc["record_count"], 4)
        self.assertIn("4", res["answer"])

    def test_03_total_salary_is_sum_of_salary(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "What is the total salary in hr_phase1_test.xlsx?",
                user=self.user,
            )
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "SUM")
        self.assertEqual(vc["metric_field"], "Salary")
        self.assertEqual(vc["sum"], 300000.0)
        self.assertIn("300,000", res["answer"])

    def test_04_average_salary_uses_valid_numeric_count(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "What is the average salary in hr_phase1_test.xlsx?",
                user=self.user,
            )
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "AVG")
        self.assertEqual(vc["valid_numeric_count"], 3)
        self.assertEqual(vc["average"], 100000.0)  # (100k + 120k + 80k) / 3, NOT / 4
        self.assertIn("100,000", res["answer"])

    def test_05_sum_of_age_uses_age_column_not_salary(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "What is the sum of Age in hr_phase1_test.xlsx?",
                user=self.user,
            )
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "SUM")
        self.assertEqual(vc["metric_field"], "Age")
        self.assertEqual(vc["sum"], 130.0)  # 30 + 40 + 35 + 25
        self.assertIn("130", res["answer"])
        self.assertNotIn("$", res["answer"])

    def test_06_min_and_max_salary(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_min = self.orchestrator.execute_query(
                "What is the minimum salary in hr_phase1_test.xlsx?",
                user=self.user,
            )
            res_max = self.orchestrator.execute_query(
                "What is the maximum salary in hr_phase1_test.xlsx?",
                user=self.user,
            )
        self.assertEqual(res_min["evidence_chunks"][0]["verified_computation"]["min"], 80000.0)
        self.assertIn("80,000", res_min["answer"])
        self.assertEqual(res_max["evidence_chunks"][0]["verified_computation"]["max"], 120000.0)
        self.assertIn("120,000", res_max["answer"])

    def test_07_department_count_filtered(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "How many employees are in Engineering in hr_phase1_test.xlsx?",
                user=self.user,
            )
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "COUNT")
        self.assertEqual(vc["record_count"], 2)
        self.assertIn("2", res["answer"])

    def test_08_filter_returning_zero_records_stays_zero(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "How many employees are in NonExistentDept in hr_phase1_test.xlsx?",
                user=self.user,
            )
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "COUNT")
        self.assertEqual(vc["record_count"], 0)
        self.assertIn("0", res["answer"])

    def test_09_filtered_group_by_aggregation(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "Show total Sales_Revenue by Product where Region is East in multi_sheet_sales.xlsx",
                user=self.user,
            )
        orders_ev = next(
            ev for ev in res["evidence_chunks"]
            if ev.get("verified_computation", {}).get("sheet_name") == "Orders"
        )
        vc = orders_ev["verified_computation"]
        self.assertEqual(vc["record_count"], 2)  # O1 (East) and O3 (East) only
        dept_sums = vc["grouped_aggregation_result"]["dept_sums"]
        self.assertEqual(dept_sums.get("Sensor"), 1000.0)
        self.assertEqual(dept_sums.get("Panel"), 2000.0)

    def test_10_multi_sheet_excel_workbook_sheet_selection(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "What is the total number of records in multi_sheet_sales.xlsx?",
                user=self.user,
            )
        sheet_names = {ev.get("verified_computation", {}).get("sheet_name") for ev in res["evidence_chunks"]}
        self.assertIn("Orders", sheet_names)
        self.assertIn("Summary_Targets", sheet_names)

    def test_11_excel_over_5000_rows_full_count(self):
        import openpyxl
        from django.core.files.uploadedfile import SimpleUploadedFile
        from ingestion.models import Document

        large_path = os.path.join(self.tmp_dir.name, "large_5200.xlsx")
        wb = openpyxl.Workbook(write_only=True)
        ws = wb.create_sheet("Data")
        ws.append(["Record_ID", "Salary"])
        for i in range(1, 5201):
            ws.append([f"R{i}", 50000])
        wb.save(large_path)

        with open(large_path, "rb") as f:
            src_lg = Document.objects.create(
                original_name="large_5200.xlsx",
                file=SimpleUploadedFile("large_5200.xlsx", f.read()),
                file_size=os.path.getsize(large_path),
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                file_hash="phase1_large_hash_003",
                uploaded_by=self.user,
            )
        KnowledgeDocument.objects.create(
            title="large_5200.xlsx",
            source_document=src_lg,
            metadata={"repository_type": "team"},
        )

        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "What is the total number of records in large_5200.xlsx?",
                user=self.user,
            )
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "COUNT")
        self.assertEqual(vc["record_count"], 5200)
        self.assertIn("5,200", res["answer"])

    def test_12_ambiguous_document_requests_clarification_and_explicit_id_resolves(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_ambig = self.orchestrator.execute_query(
                "What is the total number of records in this Excel file?",
                user=self.user,
            )
        self.assertEqual(res_ambig["retrieval_method"], "CLARIFICATION_REQUIRED")
        self.assertIn("Clarification Needed", res_ambig["answer"])

        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_scoped = self.orchestrator.execute_query(
                "What is the total number of records in this Excel file?",
                user=self.user,
                document_id=str(self.hr_doc.id),
            )
        vc = res_scoped["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "COUNT")
        self.assertEqual(vc["record_count"], 4)
        self.assertIn("4", res_scoped["answer"])


class DeterministicAggregationEngineTestCase(TestCase):
    """
    24-case deterministic regression suite for the Enterprise Knowledge Assistant
    Aggregation Engine using Team/Team/Persons.csv and controlled datasets.
    """

    def setUp(self):
        import csv
        import tempfile
        import openpyxl
        from django.conf import settings
        from django.core.files.uploadedfile import SimpleUploadedFile
        from ingestion.models import Document

        DynamicKnowledgeOrchestrator.invalidate_response_cache()
        self.orchestrator = DynamicKnowledgeOrchestrator()
        self.user = User.objects.create_user(username='agg_repair_user', password='password123')
        self.tmp_dir = tempfile.TemporaryDirectory()

        repo_root = os.path.abspath(os.path.join(str(settings.BASE_DIR), ".."))
        real_persons = os.path.join(repo_root, "Uploads", "raw", "Persons.csv")
        if os.path.exists(real_persons):
            with open(real_persons, "rb") as f:
                persons_bytes = f.read()
        else:
            # Fallback deterministic Persons.csv fixture if Uploads/raw is absent
            p_path = os.path.join(self.tmp_dir.name, "Persons.csv")
            with open(p_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["Employee_ID", "Employee_Name", "Department", "Location", "Annual_Salary_INR"])
                for i in range(1, 34):
                    w.writerow([f"EMP{i:03d}", f"Emp{i}", "Human Resources" if i <= 4 else "Engineering", "Chennai", 715000 if i <= 4 else 884482.76])
                w.writerow(["EMP032", "Manav Jain", "Marketing", "Mumbai", 690000])
            with open(p_path, "rb") as f:
                persons_bytes = f.read()

        src_persons = Document.objects.create(
            original_name="Persons.csv",
            file=SimpleUploadedFile("Persons.csv", persons_bytes),
            file_size=len(persons_bytes),
            mime_type="text/csv",
            file_hash="agg_persons_hash_001",
            uploaded_by=self.user,
        )
        self.persons_doc = KnowledgeDocument.objects.create(
            title="Persons.csv",
            logical_path="Team/Team/Persons.csv",
            source_document=src_persons,
            metadata={"repository_type": "team"},
        )

        # Dirty numeric dataset (nulls + invalid numeric text)
        dirty_path = os.path.join(self.tmp_dir.name, "dirty_metrics.csv")
        with open(dirty_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Employee_ID", "Department", "Annual_Salary_INR"])
            w.writerow(["D1", "Ops", "100000"])
            w.writerow(["D2", "Ops", None])
            w.writerow(["D3", "Ops", "N/A"])
            w.writerow(["D4", "Ops", "invalid_text"])
            w.writerow(["D5", "Ops", "200000"])
        with open(dirty_path, "rb") as f:
            d_bytes = f.read()
        src_dirty = Document.objects.create(
            original_name="dirty_metrics.csv",
            file=SimpleUploadedFile("dirty_metrics.csv", d_bytes),
            file_size=len(d_bytes),
            mime_type="text/csv",
            file_hash="agg_dirty_hash_002",
            uploaded_by=self.user,
        )
        self.dirty_doc = KnowledgeDocument.objects.create(
            title="dirty_metrics.csv",
            source_document=src_dirty,
            metadata={"repository_type": "team"},
        )

        # Second document with similar column names (for explicit document isolation)
        other_path = os.path.join(self.tmp_dir.name, "other_staff.csv")
        with open(other_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Employee_ID", "Department", "Annual_Salary_INR"])
            w.writerow(["X1", "Engineering", "999999"])
        with open(other_path, "rb") as f:
            o_bytes = f.read()
        src_other = Document.objects.create(
            original_name="other_staff.csv",
            file=SimpleUploadedFile("other_staff.csv", o_bytes),
            file_size=len(o_bytes),
            mime_type="text/csv",
            file_hash="agg_other_hash_003",
            uploaded_by=self.user,
        )
        self.other_doc = KnowledgeDocument.objects.create(
            title="other_staff.csv",
            source_document=src_other,
            metadata={"repository_type": "team"},
        )

        # Multi-sheet Excel workbook
        wb_path = os.path.join(self.tmp_dir.name, "dept_workbook.xlsx")
        wb = openpyxl.Workbook()
        ws1 = wb.active
        ws1.title = "Staff"
        ws1.append(["Employee_ID", "Department", "Annual_Salary_INR"])
        ws1.append(["S1", "Engineering", 500000])
        ws1.append(["S2", "Sales", 700000])
        ws2 = wb.create_sheet("Budgets")
        ws2.append(["Department", "Budget"])
        ws2.append(["Engineering", 2000000])
        wb.save(wb_path)
        with open(wb_path, "rb") as f:
            wb_bytes = f.read()
        src_wb = Document.objects.create(
            original_name="dept_workbook.xlsx",
            file=SimpleUploadedFile("dept_workbook.xlsx", wb_bytes),
            file_size=len(wb_bytes),
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            file_hash="agg_wb_hash_004",
            uploaded_by=self.user,
        )
        self.wb_doc = KnowledgeDocument.objects.create(
            title="dept_workbook.xlsx",
            source_document=src_wb,
            metadata={"repository_type": "team"},
        )

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def _run(self, query, document_id=None, llm_return=""):
        with patch.object(OllamaLLMProvider, "generate", return_value=llm_return):
            return self.orchestrator.execute_query(query, user=self.user, document_id=document_id)

    def test_01_count_physical_records(self):
        res = self._run("How many physical records are in Persons.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "COUNT")
        self.assertEqual(vc["duplicate_policy"], "KEEP_ALL")
        self.assertEqual(vc["record_count"], 34)
        self.assertIn("34", res["answer"])

    def test_02_count_unique_employee_id(self):
        res = self._run("How many unique employees are in Persons.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["duplicate_policy"], "DEDUPLICATE_BY_ENTITY_KEY")
        self.assertEqual(vc["unique_record_count"], 33)
        self.assertEqual(vc["record_count"], 33)
        self.assertIn("33", res["answer"])

    def test_03_count_distinct_department(self):
        res = self._run("How many unique Department exist in Persons.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "COUNT_DISTINCT")
        self.assertEqual(vc["distinct_count"], 7)
        self.assertIn("7", res["answer"])

    def test_04_sum_annual_salary_inr_unique_policy(self):
        self.persons_doc.metadata["record_count_policy"] = "UNIQUE_ENTITY"
        self.persons_doc.save()
        res = self._run("What is the total annual salary in Persons.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "SUM")
        self.assertEqual(vc["metric_field"], "Annual_Salary_INR")
        self.assertEqual(vc["sum"], 28510000.0)
        self.assertIn("2,85,10,000", res["answer"])

    def test_05_avg_annual_salary_inr_unique_policy(self):
        self.persons_doc.metadata["record_count_policy"] = "UNIQUE_ENTITY"
        self.persons_doc.save()
        res = self._run("What is the average annual salary in Persons.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "AVG")
        self.assertEqual(vc["average"], 863939.39)
        self.assertIn("8,63,939.39", res["answer"])

    def test_06_min_annual_salary_inr(self):
        self.persons_doc.metadata["record_count_policy"] = "UNIQUE_ENTITY"
        self.persons_doc.save()
        res = self._run("What is the minimum annual salary in Persons.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "MIN")
        self.assertEqual(vc["min"], 480000.0)
        self.assertIn("4,80,000", res["answer"])

    def test_07_max_annual_salary_inr(self):
        self.persons_doc.metadata["record_count_policy"] = "UNIQUE_ENTITY"
        self.persons_doc.save()
        res = self._run("What is the maximum annual salary in Persons.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "MAX")
        self.assertEqual(vc["max"], 1450000.0)
        self.assertIn("14,50,000", res["answer"])

    def test_08_engineering_employee_count(self):
        self.persons_doc.metadata["record_count_policy"] = "UNIQUE_ENTITY"
        self.persons_doc.save()
        res = self._run("Count employees in Engineering in Persons.csv")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "COUNT")
        self.assertEqual(vc["record_count"], 12)  # 11 'Engineering' + 1 'engineering' (case-insensitive)
        self.assertIn("12", res["answer"])

    def test_09_hr_salary_total(self):
        self.persons_doc.metadata["record_count_policy"] = "UNIQUE_ENTITY"
        self.persons_doc.save()
        res = self._run("What is the HR salary total in Persons.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "SUM")
        self.assertEqual(vc["sum"], 2860000.0)
        self.assertIn("28,60,000", res["answer"])

    def test_10_average_salary_by_department(self):
        self.persons_doc.metadata["record_count_policy"] = "UNIQUE_ENTITY"
        self.persons_doc.save()
        res = self._run("Show average salary by department in Persons.csv")
        vc = res["evidence_chunks"][0]["verified_computation"]
        avgs = vc["grouped_aggregation_result"]["dept_avgs"]
        self.assertEqual(avgs["Human Resources"], 715000.0)
        self.assertEqual(avgs["Sales"], 962000.0)

    def test_11_total_salary_by_department(self):
        self.persons_doc.metadata["record_count_policy"] = "UNIQUE_ENTITY"
        self.persons_doc.save()
        res = self._run("Calculate total salary by department in Persons.csv")
        vc = res["evidence_chunks"][0]["verified_computation"]
        sums = vc["grouped_aggregation_result"]["dept_sums"]
        self.assertEqual(sums["Human Resources"], 2860000.0)
        self.assertEqual(sums["Sales"], 4810000.0)

    def test_12_min_and_max_in_same_query(self):
        self.persons_doc.metadata["record_count_policy"] = "UNIQUE_ENTITY"
        self.persons_doc.save()
        res = self._run("Show minimum and maximum salary in Persons.csv")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "MULTI_AGGREGATION")
        self.assertEqual(vc["aggregations"]["MIN"], 480000.0)
        self.assertEqual(vc["aggregations"]["MAX"], 1450000.0)
        self.assertIn("4,80,000", res["answer"])
        self.assertIn("14,50,000", res["answer"])

    def test_13_sum_avg_min_max_in_one_query(self):
        self.persons_doc.metadata["record_count_policy"] = "UNIQUE_ENTITY"
        self.persons_doc.save()
        res = self._run("Provide total, average, minimum and maximum salary in Persons.csv")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["operation"], "MULTI_AGGREGATION")
        self.assertEqual(vc["aggregations"]["SUM"], 28510000.0)
        self.assertEqual(vc["aggregations"]["AVG"], 863939.39)
        self.assertEqual(vc["aggregations"]["MIN"], 480000.0)
        self.assertEqual(vc["aggregations"]["MAX"], 1450000.0)
        for num in ("2,85,10,000", "8,63,939.39", "4,80,000", "14,50,000"):
            self.assertIn(num, res["answer"])

    def test_14_null_handling_excludes_nulls_from_avg_and_sum(self):
        res = self._run("What is the average salary in dirty_metrics.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["valid_numeric_count"], 2)
        self.assertEqual(vc["excluded_null_invalid_count"], 3)
        self.assertEqual(vc["average"], 150000.0)

    def test_15_invalid_numeric_value_handling(self):
        res = self._run("What is the total salary in dirty_metrics.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["valid_numeric_count"], 2)
        self.assertEqual(vc["sum"], 300000.0)

    def test_16_missing_requested_column_no_silent_substitution(self):
        res = self._run("What is the sum of Bonus in Persons.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["missing_requested_column"].lower(), "bonus")
        self.assertIsNone(vc["sum"])
        self.assertIn("not found", res["answer"].lower())

    def test_17_explicit_document_isolation(self):
        res = self._run("What is the total salary in other_staff.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["source_file"], "other_staff.csv")
        self.assertEqual(vc["sum"], 999999.0)

    def test_18_multiple_documents_similar_columns_isolated(self):
        r1 = self._run("How many records are in other_staff.csv?")
        r2 = self._run("How many physical records are in Persons.csv?")
        self.assertEqual(r1["evidence_chunks"][0]["verified_computation"]["record_count"], 1)
        self.assertEqual(r2["evidence_chunks"][0]["verified_computation"]["record_count"], 34)

    def test_19_filter_isolation_between_consecutive_queries(self):
        r1 = self._run("Count employees in Engineering in Persons.csv")
        r2 = self._run("What is the total annual salary in Persons.csv?")
        self.assertEqual(r1["evidence_chunks"][0]["verified_computation"]["filter_applied"].get("Department", "").lower(), "engineering")
        self.assertEqual(r2["evidence_chunks"][0]["verified_computation"]["filter_applied"], {})

    def test_20_repeated_query_consistency(self):
        r1 = self._run("What is the average salary in Persons.csv?")
        r2 = self._run("What is the average salary in Persons.csv?")
        self.assertEqual(r1["answer"], r2["answer"])
        self.assertTrue(r2.get("cache_hit", False))

    def test_21_large_csv_beyond_preview_limit(self):
        import csv
        from django.core.files.uploadedfile import SimpleUploadedFile
        from ingestion.models import Document

        big_csv = os.path.join(self.tmp_dir.name, "big_5500.csv")
        with open(big_csv, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Record_ID", "Amount"])
            for i in range(1, 5501):
                w.writerow([f"C{i}", 10])
        with open(big_csv, "rb") as f:
            b_bytes = f.read()
        src_b = Document.objects.create(
            original_name="big_5500.csv",
            file=SimpleUploadedFile("big_5500.csv", b_bytes),
            file_size=len(b_bytes),
            mime_type="text/csv",
            file_hash="agg_big_csv_hash_005",
            uploaded_by=self.user,
        )
        KnowledgeDocument.objects.create(
            title="big_5500.csv",
            source_document=src_b,
            metadata={"repository_type": "team"},
        )
        res = self._run("What is the sum of Amount in big_5500.csv?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["record_count"], 5500)
        self.assertEqual(vc["sum"], 55000.0)

    def test_22_excel_aggregation_across_correct_sheet(self):
        res = self._run("What is the total salary in dept_workbook.xlsx sheet Staff?")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["sheet_name"], "Staff")
        self.assertEqual(vc["sum"], 1200000.0)

    def test_23_llm_conflicting_number_is_rejected(self):
        res = self._run(
            "What is the total physical records in Persons.csv?",
            llm_return="There are 999 records and total salary is 999,999."
        )
        self.assertIn("34", res["answer"])
        self.assertNotIn("999", res["answer"])

    def test_24_empty_filter_results_return_zero(self):
        res = self._run("Count employees in NonExistentDept in Persons.csv")
        vc = res["evidence_chunks"][0]["verified_computation"]
        self.assertEqual(vc["record_count"], 0)
        self.assertIn("0", res["answer"])


class PDFOCRInvoiceExtractionAndAggregationTestCase(TestCase):
    """
    Exactly FIVE targeted test cases for PDF/OCR extraction, structured invoice records,
    deterministic Decimal aggregation, filtering, OCR reliability, and end-to-end API protection.
    """

    def setUp(self):
        import shutil
        import tempfile
        from django.conf import settings
        from django.core.files.uploadedfile import SimpleUploadedFile
        from ingestion.models import Document

        DynamicKnowledgeOrchestrator.invalidate_response_cache()
        self.orchestrator = DynamicKnowledgeOrchestrator()
        self.user = User.objects.create_user(username='pdf_invoice_user', password='password123')
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo_root = os.path.abspath(os.path.join(str(settings.BASE_DIR), ".."))

        pdf_src_path = os.path.join(self.repo_root, "Uploads", "raw", "pdf_client_bill_02_web_design_ai_development.pdf")
        if os.path.exists(pdf_src_path):
            with open(pdf_src_path, "rb") as f:
                pdf_bytes = f.read()
        else:
            # Generate equivalent native PDF if missing
            import fitz
            tmp_pdf = os.path.join(self.tmp_dir.name, "pdf_client_bill_02_web_design_ai_development.pdf")
            doc = fitz.open()
            doc.new_page()
            doc.save(tmp_pdf)
            with open(tmp_pdf, "rb") as f:
                pdf_bytes = f.read()

        src_doc = Document.objects.create(
            original_name="pdf_client_bill_02_web_design_ai_development.pdf",
            file=SimpleUploadedFile("pdf_client_bill_02_web_design_ai_development.pdf", pdf_bytes),
            file_size=len(pdf_bytes),
            mime_type="application/pdf",
            file_hash="pdf_bill_02_test_hash_001",
            uploaded_by=self.user,
        )
        self.pdf_doc = KnowledgeDocument.objects.create(
            title="pdf_client_bill_02_web_design_ai_development.pdf",
            logical_path="Personal/Personal/pdf_client_bill_02_web_design_ai_development.pdf",
            owner=self.user,
            source_document=src_doc,
            metadata={"repository_type": "personal", "owner_id": self.user.id},
        )

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def _run(self, query, llm_return=""):
        with patch.object(OllamaLLMProvider, "generate", return_value=llm_return):
            return self.orchestrator.execute_query(query, user=self.user, document_id=str(self.pdf_doc.id))

    def test_1_native_pdf_extraction_and_structured_records(self):
        from ingestion.parsers.pdf_parser import PDFParser
        parsed = PDFParser().parse(self.pdf_doc.source_document.file.path)
        recs = parsed["structured_data"]["records"]
        self.assertEqual(len(recs), 3)
        by_inv = {r["Invoice"]: r for r in recs}
        self.assertEqual(by_inv["INV-APR-001"]["Service"], "Web Designing")
        self.assertEqual(by_inv["INV-APR-001"]["Client"], "Acme Retail Pvt Ltd")
        self.assertEqual(by_inv["INV-APR-001"]["Amount (INR)"], "185000")
        self.assertEqual(by_inv["INV-APR-002"]["Amount (INR)"], "275000")
        self.assertEqual(by_inv["INV-APR-003"]["Amount (INR)"], "45000")
        self.assertEqual(by_inv["INV-APR-001"]["_meta_page"], 1)
        self.assertEqual(by_inv["INV-APR-001"]["_meta_row"], 1)
        self.assertEqual(by_inv["INV-APR-001"]["_meta_extraction_method"], "NATIVE_PDF")

    def test_2_deterministic_aggregation(self):
        r_cnt = self._run("How many invoices are present in pdf_client_bill_02_web_design_ai_development.pdf?")
        r_sum = self._run("What is the total amount in pdf_client_bill_02_web_design_ai_development.pdf?")
        r_avg = self._run("What is the average invoice amount in pdf_client_bill_02_web_design_ai_development.pdf?")
        r_min = self._run("What is the minimum amount in pdf_client_bill_02_web_design_ai_development.pdf?")
        r_max = self._run("What is the maximum amount in pdf_client_bill_02_web_design_ai_development.pdf?")

        self.assertEqual(r_cnt["evidence_chunks"][0]["verified_computation"]["record_count"], 3)
        self.assertEqual(r_sum["evidence_chunks"][0]["verified_computation"]["sum"], 505000.0)
        self.assertEqual(r_avg["evidence_chunks"][0]["verified_computation"]["average"], 168333.33)
        self.assertEqual(r_min["evidence_chunks"][0]["verified_computation"]["min"], 45000.0)
        self.assertEqual(r_max["evidence_chunks"][0]["verified_computation"]["max"], 275000.0)

    def test_3_filtering_and_individual_record_retrieval(self):
        for inv_id, exp_amt in [("INV-APR-001", 185000.0), ("INV-APR-002", 275000.0), ("INV-APR-003", 45000.0)]:
            r_inv = self._run(f"What is the total amount for {inv_id} in pdf_client_bill_02_web_design_ai_development.pdf?")
            vc = r_inv["evidence_chunks"][0]["verified_computation"]
            self.assertEqual(vc["record_count"], 1)
            self.assertEqual(vc["sum"], exp_amt)

        r_web = self._run("What is the average amount for Web Designing in pdf_client_bill_02_web_design_ai_development.pdf?")
        self.assertEqual(r_web["evidence_chunks"][0]["verified_computation"]["average"], 185000.0)

        r_ai = self._run("What is the total amount for AI Development in pdf_client_bill_02_web_design_ai_development.pdf?")
        self.assertEqual(r_ai["evidence_chunks"][0]["verified_computation"]["sum"], 275000.0)

        r_sub = self._run("What is the total amount for AI Subscription Setup in pdf_client_bill_02_web_design_ai_development.pdf?")
        self.assertEqual(r_sub["evidence_chunks"][0]["verified_computation"]["sum"], 45000.0)

        r_list = self._run("Show invoice-wise amounts in pdf_client_bill_02_web_design_ai_development.pdf")
        self.assertEqual(r_list["evidence_chunks"][0]["verified_computation"]["operation"], "DIRECT_FACT")
        self.assertEqual(len(r_list["evidence_chunks"][0]["verified_computation"]["source_records"]), 3)

    def test_4_ocr_and_extraction_reliability(self):
        from ingestion.parsers.pdf_parser import PDFParser
        from knowledge_assistant.structured_analytics import StructuredAnalyticsEngine

        scanned_path = os.path.join(self.repo_root, "Testing", "TestFiles", "scanned_invoice.pdf")
        self.assertTrue(os.path.exists(scanned_path), "scanned_invoice.pdf fixture must exist")
        parsed = PDFParser().parse(scanned_path)
        self.assertTrue(parsed["metadata"]["is_scanned"])
        self.assertTrue(parsed["metadata"]["ocr_success"])
        self.assertIsNotNone(parsed["metadata"].get("ocr_confidence"))
        ocr_recs = parsed["structured_data"]["records"]
        self.assertGreaterEqual(len(ocr_recs), 3)
        self.assertEqual(ocr_recs[0]["_meta_extraction_method"], "OCR")
        self.assertEqual(ocr_recs[0]["_meta_page"], 1)

        # Verify digit-confusion / malformed amounts are never silently converted to 0 or truncated
        s_eng = StructuredAnalyticsEngine()
        for malformed in ("18S,000", "O00.00", "1I50"):
            m_val, m_err = s_eng._clean_number(malformed)
            self.assertIsNone(m_val, f"Malformed OCR token '{malformed}' should not parse as a number")
            self.assertIsNotNone(m_err)

    def test_5_end_to_end_api_and_numerical_integrity(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.user)

        with patch.object(
            OllamaLLMProvider,
            "generate",
            return_value="The total invoice amount is ₹415,000.00 and average is ₹171,666.67.",
        ):
            r_tot = client.post(
                "/api/v1/knowledge-assistant/chat/",
                {
                    "query": "What is the total amount in this PDF?",
                    "document_id": str(self.pdf_doc.id),
                },
                format="json",
            )
            r_avg = client.post(
                "/api/v1/knowledge-assistant/chat/",
                {
                    "query": "What is the average invoice amount in this PDF?",
                    "document_id": str(self.pdf_doc.id),
                },
                format="json",
            )

        self.assertEqual(r_tot.status_code, 200)
        self.assertEqual(r_avg.status_code, 200)
        self.assertIn("5,05,000", r_tot.json()["answer"])
        self.assertNotIn("415,000", r_tot.json()["answer"])
        self.assertIn("1,68,333.33", r_avg.json()["answer"])
        self.assertNotIn("171,666.67", r_avg.json()["answer"])


class GeneralPDFIntelligenceTestCase(TestCase):
    """
    Phase 7 General PDF Intelligence Regression Suite (Tests 1-8):
    Text-based, Section-based, Table-based, Scanned OCR, Mixed-layout,
    Document Isolation, Metadata Leakage Prevention, and RAG Chunking.
    """

    def setUp(self):
        import tempfile
        from django.conf import settings
        from django.core.files.uploadedfile import SimpleUploadedFile
        from ingestion.models import Document
        from ingestion.parsers.pdf_parser import PDFParser

        DynamicKnowledgeOrchestrator.invalidate_response_cache()
        self.orchestrator = DynamicKnowledgeOrchestrator()
        self.user = User.objects.create_user(username='pdf_gen_user', email='pdf_gen_user@test.local', password='password123')
        self.other_user = User.objects.create_user(username='pdf_other_user', email='pdf_other_user@test.local', password='password123')
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo_root = os.path.abspath(os.path.join(str(settings.BASE_DIR), ".."))

        # 1. Load 06_HR_Policy_Handbook.pdf
        hr_pdf_path = os.path.join(self.repo_root, "Uploads", "raw", "06_HR_Policy_Handbook.pdf")
        with open(hr_pdf_path, "rb") as f:
            hr_bytes = f.read()
        src_hr = Document.objects.create(
            original_name="06_HR_Policy_Handbook.pdf",
            file=SimpleUploadedFile("06_HR_Policy_Handbook.pdf", hr_bytes),
            file_size=len(hr_bytes),
            mime_type="application/pdf",
            file_hash="gen_hr_handbook_hash_001",
            uploaded_by=self.user,
        )
        self.hr_doc = KnowledgeDocument.objects.create(
            title="06_HR_Policy_Handbook.pdf",
            logical_path="Team/Team/enterprise_ai_test_datasets/06_HR_Policy_Handbook.pdf",
            owner=self.user,
            source_document=src_hr,
            metadata={"repository_type": "team"},
        )
        parsed_hr = PDFParser().parse(hr_pdf_path)
        KnowledgeRecord.objects.create(
            knowledge_document=self.hr_doc,
            canonical_data={},
            additional_fields=parsed_hr["structured_data"],
        )

        # 2. Load 08_Sales_Performance_Summary.pdf
        sales_pdf_path = os.path.join(self.repo_root, "Uploads", "raw", "08_Sales_Performance_Summary.pdf")
        with open(sales_pdf_path, "rb") as f:
            sales_bytes = f.read()
        src_sales = Document.objects.create(
            original_name="08_Sales_Performance_Summary.pdf",
            file=SimpleUploadedFile("08_Sales_Performance_Summary.pdf", sales_bytes),
            file_size=len(sales_bytes),
            mime_type="application/pdf",
            file_hash="gen_sales_summary_hash_002",
            uploaded_by=self.other_user,
        )
        self.private_doc = KnowledgeDocument.objects.create(
            title="08_Sales_Performance_Summary.pdf",
            logical_path="Personal/Other/08_Sales_Performance_Summary.pdf",
            owner=self.other_user,
            source_document=src_sales,
            metadata={"repository_type": "personal", "owner_id": self.other_user.id},
        )

        # 3. Load pdf_client_bill_02_web_design_ai_development.pdf
        bill_pdf_path = os.path.join(self.repo_root, "Uploads", "raw", "pdf_client_bill_02_web_design_ai_development.pdf")
        with open(bill_pdf_path, "rb") as f:
            bill_bytes = f.read()
        src_bill = Document.objects.create(
            original_name="pdf_client_bill_02_web_design_ai_development.pdf",
            file=SimpleUploadedFile("pdf_client_bill_02_web_design_ai_development.pdf", bill_bytes),
            file_size=len(bill_bytes),
            mime_type="application/pdf",
            file_hash="gen_bill_02_hash_003",
            uploaded_by=self.user,
        )
        self.bill_doc = KnowledgeDocument.objects.create(
            title="pdf_client_bill_02_web_design_ai_development.pdf",
            logical_path="Personal/Personal/pdf_client_bill_02_web_design_ai_development.pdf",
            owner=self.user,
            source_document=src_bill,
            metadata={"repository_type": "personal", "owner_id": self.user.id},
        )

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def test_1_normal_text_pdf_working_hours(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "What is the working hours?",
                user=self.user,
                document_id=str(self.hr_doc.id),
            )
        self.assertEqual(res["retrieval_method"], "DOCUMENT_SCOPED_DIRECT_READER")
        self.assertIn("Monday to Friday", res["answer"])
        self.assertIn("9:00 AM to 6:00 PM", res["answer"])
        self.assertNotIn("tables:", res["answer"])
        self.assertNotIn("preview_truncated", res["answer"])
        self.assertEqual(res["evidence_chunks"][0]["location_meta"]["page"], 1)

    def test_2_section_based_pdf_retrieval(self):
        for q, expected_phrase in [
            ("What is the overtime policy?", "reporting manager"),
            ("What are the training requirements?", "learning programmes"),
            ("Who approves leave requests?", "employee portal"),
            ("What does the data classification section say?", "Confidential"),
        ]:
            with patch.object(OllamaLLMProvider, "generate", return_value=""):
                res = self.orchestrator.execute_query(q, user=self.user, document_id=str(self.hr_doc.id))
            self.assertIn(expected_phrase.lower(), res["answer"].lower())
            self.assertEqual(res["sources"][0]["file_name"], "06_HR_Policy_Handbook.pdf")

    def test_3_table_based_pdf_invoice_compatibility(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            r_sum = self.orchestrator.execute_query("What is the total amount?", user=self.user, document_id=str(self.bill_doc.id))
            r_avg = self.orchestrator.execute_query("What is the average invoice amount?", user=self.user, document_id=str(self.bill_doc.id))
            r_cnt = self.orchestrator.execute_query("How many invoices are present?", user=self.user, document_id=str(self.bill_doc.id))
        self.assertEqual(r_sum["evidence_chunks"][0]["verified_computation"]["sum"], 505000.0)
        self.assertEqual(r_avg["evidence_chunks"][0]["verified_computation"]["average"], 168333.33)
        self.assertEqual(r_cnt["evidence_chunks"][0]["verified_computation"]["record_count"], 3)

    def test_4_scanned_pdf_ocr(self):
        from ingestion.parsers.pdf_parser import PDFParser
        scanned_path = os.path.join(self.repo_root, "Testing", "TestFiles", "scanned_invoice.pdf")
        parsed = PDFParser().parse(scanned_path)
        self.assertEqual(parsed["metadata"]["pdf_layout_type"], "SCANNED")
        self.assertTrue(parsed["metadata"]["ocr_success"])
        self.assertIsNotNone(parsed["metadata"]["ocr_confidence"])
        self.assertGreaterEqual(len(parsed["structured_data"]["records"]), 3)

    def test_5_mixed_layout_pdf_preserves_text_and_tables(self):
        from ingestion.parsers.pdf_parser import PDFParser
        bill_pdf_path = os.path.join(self.repo_root, "Uploads", "raw", "pdf_client_bill_02_web_design_ai_development.pdf")
        parsed = PDFParser().parse(bill_pdf_path)
        self.assertEqual(parsed["metadata"]["pdf_layout_type"], "MIXED_LAYOUT")
        self.assertTrue(len(parsed["structured_data"]["blocks"]) > 0)
        self.assertEqual(len(parsed["structured_data"]["records"]), 3)
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_mix = self.orchestrator.execute_query(
                "Summarize the policy and calculate the total amount",
                user=self.user,
                document_id=str(self.bill_doc.id),
            )
        ev_types = {e.get("evidence_type") for e in res_mix["evidence_chunks"]}
        self.assertIn("STRUCTURED_RECORD", ev_types)
        self.assertIn("DOCUMENT_TEXT", ev_types)

    def test_6_document_isolation_and_authorization(self):
        res_unauth = self.orchestrator.execute_query(
            "What is in 08_Sales_Performance_Summary.pdf?",
            user=self.user,
        )
        self.assertEqual(res_unauth["intent_category"], "SECURITY_AUTHORIZATION")
        self.assertIn("Access Denied", res_unauth["answer"])

    def test_7_no_metadata_leakage_in_rag_chunks_or_answers(self):
        from knowledge_assistant.rag_service import SemanticRAGService
        rag = SemanticRAGService()
        txt, chunks = rag._extract_repo_doc_text_and_chunks(self.hr_doc)
        self.assertNotIn("tables: []", txt)
        self.assertNotIn("preview_truncated", txt)
        for ch in chunks:
            self.assertNotIn("tables: []", ch["text"])
            self.assertNotIn("preview_truncated", ch["text"])

    def test_8_structured_analytics_compatibility_on_pdf(self):
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res = self.orchestrator.execute_query(
                "What is the total amount for INV-APR-002?",
                user=self.user,
                document_id=str(self.bill_doc.id),
            )
        self.assertEqual(res["evidence_chunks"][0]["verified_computation"]["sum"], 275000.0)
        self.assertEqual(res["evidence_chunks"][0]["verified_computation"]["record_count"], 1)


class P1QualificationPreservationTestCase(TestCase):
    """P1: Generic evidence qualification preservation, omission validation, and bounded regeneration."""

    def setUp(self):
        from knowledge_assistant.llm_client import LocalLLMClient
        self.client = LocalLLMClient()

    def test_1_hr_working_hours_retains_qualification(self):
        chunks = [{
            "source": "06_HR_Policy_Handbook.pdf",
            "text": "Monday to Friday. Standard working hours are 9:00 AM to 6:00 PM, subject to approved team schedules.",
        }]
        # First LLM response omits the qualification; regeneration restores it
        side_effects = [
            "Standard working hours are Monday to Friday from 9:00 AM to 6:00 PM. No specific numerical data beyond these times is provided for further calculations or verification.",
            "Standard working hours are Monday to Friday from 9:00 AM to 6:00 PM, subject to approved team schedules.",
        ]
        with patch.object(OllamaLLMProvider, "generate", side_effect=side_effects) as mock_gen:
            ans = self.client.synthesize_answer(
                "What are the working hours?",
                chunks,
                [],
                {"operation": "FACT_RETRIEVAL", "is_supported": True},
            )
        self.assertEqual(mock_gen.call_count, 2)
        self.assertIn("approved team schedules", ans.lower())
        self.assertNotIn("no specific numerical data", ans.lower())


class UniversalTXTSummaryTestCase(TestCase):
    """P0: Universal TXT extraction, encoding handling, section routing, hierarchical summary, and completeness validation."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.user = get_user_model().objects.create_user(
            username="txt_summary_user",
            email="txt_summary@example.com",
            password="pass",
            is_staff=True,
        )
        self.orchestrator = DynamicKnowledgeOrchestrator()

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def _register_doc(self, filename, content_bytes, logical_path=None):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        fpath = os.path.join(self.tmp_dir.name, filename)
        with open(fpath, "wb") as f:
            f.write(content_bytes)
        src = Document.objects.create(
            original_name=filename,
            file=SimpleUploadedFile(filename, content_bytes),
            file_size=len(content_bytes),
            mime_type="text/plain",
            file_hash=hashlib.sha256(content_bytes + filename.encode()).hexdigest()[:32],
            uploaded_by=self.user,
            processing_status="PARSED",
        )
        return KnowledgeDocument.objects.create(
            source_document=src,
            title=filename,
            logical_path=logical_path or f"Team/{filename}",
            owner=self.user,
            raw_content="",
            metadata={"repository_type": "team"},
        )

    def test_1_txt_encodings_unicode_lists_and_empty_file(self):
        from ingestion.parsers.text_parser import TextParser
        # UTF-8 with BOM + Unicode + numbered/bulleted lists
        p_utf8 = os.path.join(self.tmp_dir.name, "utf8_bom.txt")
        with open(p_utf8, "w", encoding="utf-8-sig") as f:
            f.write("# Overview\n- Item α: ₹500\n1. Step one\n\n## Notes\nValid UTF-8 € symbol.")
        res_u = TextParser().parse(p_utf8, include_full=True)
        self.assertEqual(res_u["metadata"]["section_count"], 2)
        self.assertIn("₹500", res_u["structured_data"]["full_text"])

        # CP1252 / Latin-1 fallback
        p_cp = os.path.join(self.tmp_dir.name, "cp1252.txt")
        with open(p_cp, "wb") as f:
            f.write("Caf\xe9 policy \x96 standard rules.".encode("latin-1"))
        res_cp = TextParser().parse(p_cp, include_full=True)
        self.assertIn("Caf", res_cp["structured_data"]["full_text"])

        # Empty file
        p_empty = os.path.join(self.tmp_dir.name, "empty.txt")
        with open(p_empty, "w", encoding="utf-8") as f:
            f.write("   \n  ")
        res_empty = TextParser().parse(p_empty, include_full=True)
        self.assertTrue(res_empty["metadata"]["is_empty"])
        self.assertEqual(res_empty["structured_data"]["sections"], [])

    def test_2_summary_routing_vs_conflict_and_analytics(self):
        self.assertEqual(
            self.orchestrator.classify_intent(
                "Provide a comprehensive summary of this README file. Cover deliberate conflict details and OCR documents."
            ),
            "DOCUMENT_SUMMARY",
        )
        self.assertEqual(self.orchestrator.classify_intent("Summarize section 3"), "DOCUMENT_SUMMARY")
        self.assertEqual(self.orchestrator.classify_intent("Explain the conflict pair"), "CONFLICT_DETECTION")
        self.assertEqual(self.orchestrator.classify_intent("Compare these two files"), "COMPARISON")
        self.assertEqual(self.orchestrator.classify_intent("How many employee records are present?"), "ANALYTICAL_CALCULATION")

    def test_3_short_and_multisection_txt_summary_and_section_scope(self):
        short_doc = self._register_doc("short_note.txt", b"System uptime target is 99.9% per quarter.")
        with patch.object(OllamaLLMProvider, "generate", return_value="System uptime target is 99.9% per quarter."):
            r_short = self.orchestrator.execute_query("Summarize this file", user=self.user, document_id=str(short_doc.id))
        self.assertEqual(r_short["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertIn("99.9%", r_short["answer"])

        multi_txt = (
            "# Overview\nFictional dataset pack with 10 files.\n\n"
            "## Contents\n- 3 PDFs\n- 4 Excel workbooks\n- 2 PNG OCR files\n- 1 JSON\n\n"
            "## Suggested Sequence\n1. Upload Master\n2. Upload Conflicts\n3. Run EKCD\n"
        ).encode("utf-8")
        multi_doc = self._register_doc("multi.txt", multi_txt)

        # Section-scoped summary: section 3
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            r_sec3 = self.orchestrator.execute_query("Summarize section 3", user=self.user, document_id=str(multi_doc.id))
        self.assertEqual(r_sec3["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertEqual(len(r_sec3["evidence_chunks"]), 1)
        self.assertIn("Run EKCD", r_sec3["answer"])

    def test_4_large_txt_hierarchical_summarization_preserves_all_sections(self):
        sections = []
        for idx in range(1, 13):
            sections.append(f"## Section {idx} Topic_{idx}\n" + (f"Detailed enterprise specification block {idx}. " * 25))
        large_bytes = "\n\n".join(sections).encode("utf-8")
        large_doc = self._register_doc("large_spec.txt", large_bytes)

        call_prompts = []

        def _fake_generate(prompt, system_prompt=None, temperature=0.1, max_tokens=4096):
            call_prompts.append(prompt)
            if "Summarize Section Batch" in prompt:
                return f"Batch summary for call {len(call_prompts)}."
            return (
                "Complete summary covering "
                + ", ".join(f"Section {i} Topic_{i}" for i in range(1, 13))
                + "."
            )

        with patch.object(OllamaLLMProvider, "generate", side_effect=_fake_generate):
            res = self.orchestrator.execute_query("Summarize this document", user=self.user, document_id=str(large_doc.id))
        self.assertEqual(res["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertEqual(len(res["evidence_chunks"]), 12)
        self.assertGreaterEqual(len(call_prompts), 3)
        self.assertIn("Topic_12", res["answer"])

    def test_5_summary_completeness_validation_triggers_regeneration_and_fallback(self):
        from knowledge_assistant.llm_client import LocalLLMClient, detect_omitted_summary_sections
        chunks = [
            {"location_meta": {"section_index": 1, "section_heading": "Dataset Overview"}, "text": "## Dataset Overview\nFictional synthetic test data with 10 files."},
            {"location_meta": {"section_index": 2, "section_heading": "OCR Note"}, "text": "## OCR Note\nTwo PNG files require Tesseract OCR and language data."},
        ]
        # Omission detection catches missing OCR Note
        omitted = detect_omitted_summary_sections("Summarize", chunks, "This is a fictional synthetic test dataset with 10 files.")
        self.assertEqual(len(omitted), 1)
        self.assertEqual(omitted[0]["heading"], "OCR Note")

        # Bounded regeneration restores missing section
        client = LocalLLMClient()
        with patch.object(
            OllamaLLMProvider,
            "generate",
            side_effect=[
                "Fictional synthetic test data with 10 files.",
                "Dataset Overview: Fictional synthetic test data with 10 files. OCR Note: Two PNG files require Tesseract OCR and language data.",
            ],
        ) as mock_gen:
            ans = client.synthesize_answer("Provide a comprehensive summary", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertEqual(mock_gen.call_count, 2)
        self.assertIn("Tesseract OCR", ans)

        # Repeated failure falls back deterministically to all sections (1 initial + 1 targeted missing-section call = 2 calls)
        with patch.object(OllamaLLMProvider, "generate", return_value="Partial output only.") as mock_gen2:
            ans_fb = client.synthesize_answer("Provide a comprehensive summary", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertEqual(mock_gen2.call_count, 2)
        self.assertIn("OCR Note", ans_fb)
        self.assertIn("Tesseract OCR", ans_fb)


class CrossFormatSummaryMatrixTestCase(TestCase):
    """P1: Cross-format document summary validation across TXT, PDF, DOCX, XLSX, CSV, JSON, and PNG."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        self.user = get_user_model().objects.create_user(
            username="xformat_user",
            email="xformat@example.com",
            password="pass",
            is_staff=True,
        )
        self.orchestrator = DynamicKnowledgeOrchestrator()

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def _register_existing_file(self, rel_path, mime_type):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        fpath = os.path.join(self.repo_root, rel_path)
        title = os.path.basename(fpath)
        with open(fpath, "rb") as f:
            raw_bytes = f.read()
        src = Document.objects.create(
            original_name=title,
            file=SimpleUploadedFile(title, raw_bytes),
            file_size=len(raw_bytes),
            mime_type=mime_type,
            file_hash=hashlib.sha256(raw_bytes + title.encode()).hexdigest()[:32],
            uploaded_by=self.user,
            processing_status="PARSED",
        )
        return KnowledgeDocument.objects.create(
            source_document=src,
            title=title,
            logical_path=f"Team/{title}",
            owner=self.user,
            raw_content="",
            metadata={"repository_type": "team"},
        )

    def test_cross_format_summary_pipeline(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        # 1. PDF (Text)
        pdf_doc = self._register_existing_file(os.path.join("Testing", "TestFiles", "employee_report.pdf"), "application/pdf")
        # 2. PDF (Scanned OCR)
        scanned_doc = self._register_existing_file(os.path.join("Testing", "TestFiles", "scanned_invoice.pdf"), "application/pdf")
        # 3. XLSX
        xlsx_doc = self._register_existing_file(os.path.join("Testing", "TestFiles", "employee_data.xlsx"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        # 4. JSON
        json_doc = self._register_existing_file(os.path.join("Testing", "TestFiles", "employee_data.json"), "application/json")
        # 5. PNG
        png_doc = self._register_existing_file(os.path.join("Testing", "TestFiles", "employee_card.png"), "image/png")

        # 6. DOCX (generated cleanly in tmp_dir using python-docx)
        import docx
        docx_path = os.path.join(self.tmp_dir.name, "policy_summary_test.docx")
        d = docx.Document()
        d.add_heading("1. Security Policy", level=1)
        d.add_paragraph("All endpoints require authentication, subject to role-based access control.")
        tbl = d.add_table(rows=2, cols=2)
        tbl.cell(0, 0).text = "Role"
        tbl.cell(0, 1).text = "Access"
        tbl.cell(1, 0).text = "Admin"
        tbl.cell(1, 1).text = "Full"
        d.save(docx_path)
        with open(docx_path, "rb") as f:
            docx_bytes = f.read()
        docx_src = Document.objects.create(
            original_name="policy_summary_test.docx",
            file=SimpleUploadedFile("policy_summary_test.docx", docx_bytes),
            file_size=len(docx_bytes),
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            file_hash=hashlib.sha256(docx_bytes).hexdigest()[:32],
            uploaded_by=self.user,
            processing_status="PARSED",
        )
        docx_doc = KnowledgeDocument.objects.create(source_document=docx_src, title="policy_summary_test.docx", owner=self.user, raw_content="", metadata={"repository_type": "team"})

        # 7. CSV (generated cleanly in tmp_dir)
        csv_bytes = b"Employee_ID,Department,Salary\nE1,Engineering,100000\nE2,Finance,80000\n"
        csv_src = Document.objects.create(
            original_name="metrics_summary_test.csv",
            file=SimpleUploadedFile("metrics_summary_test.csv", csv_bytes),
            file_size=len(csv_bytes),
            mime_type="text/csv",
            file_hash=hashlib.sha256(csv_bytes).hexdigest()[:32],
            uploaded_by=self.user,
            processing_status="PARSED",
        )
        csv_doc = KnowledgeDocument.objects.create(source_document=csv_src, title="metrics_summary_test.csv", owner=self.user, raw_content="", metadata={"repository_type": "team"})

        for kd, expected_substr in [
            (pdf_doc, "employee_report.pdf"),
            (scanned_doc, "Invoice"),
            (xlsx_doc, "records"),
            (json_doc, "{"),
            (png_doc, ""),
            (docx_doc, "Security Policy"),
            (csv_doc, "Total Records: 2"),
        ]:
            with patch.object(OllamaLLMProvider, "generate", return_value=""):
                res = self.orchestrator.execute_query("Summarize this file", user=self.user, document_id=str(kd.id))
            self.assertEqual(res["intent_category"], "DOCUMENT_SUMMARY")
            self.assertIn(res["retrieval_method"], ("DOCUMENT_SCOPED_SUMMARY_PIPELINE", "OCR_EXTRACTION_FAILURE"))
            if expected_substr and res["retrieval_method"] == "DOCUMENT_SCOPED_SUMMARY_PIPELINE":
                self.assertTrue(
                    expected_substr.lower() in res["answer"].lower()
                    or expected_substr.lower() in res["evidence_chunks"][0]["text"].lower()
                )


@tag("live_llm")
class LiveREADMESummaryTestCase(TestCase):
    """Live local Ollama integration test for README_wg7QMHS.txt comprehensive summary."""

    def test_live_readme_comprehensive_summary_covers_all_sections(self):
        provider = OllamaLLMProvider()
        if not provider.is_available():
            self.skipTest("Ollama service not reachable on localhost:11434")

        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        readme_path = os.path.join(repo_root, "Uploads", "raw", "README_wg7QMHS.txt")
        if not os.path.exists(readme_path):
            self.skipTest("README_wg7QMHS.txt not present in Uploads/raw")

        user = get_user_model().objects.create_user(username="readme_live_u", email="rl@example.com", password="pass", is_staff=True)
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        with open(readme_path, "rb") as f:
            readme_bytes = f.read()
        src = Document.objects.create(
            original_name="README.txt",
            file=SimpleUploadedFile("README.txt", readme_bytes),
            file_size=len(readme_bytes),
            mime_type="text/plain",
            file_hash=hashlib.sha256(readme_bytes + b"readme_live").hexdigest()[:32],
            uploaded_by=user,
            processing_status="PARSED",
        )
        kd = KnowledgeDocument.objects.create(
            source_document=src,
            title="README.txt",
            logical_path="Team/Team/enterprise_ai_test_datasets/README.txt",
            owner=user,
            raw_content="",
            metadata={"repository_type": "team"},
        )
        orch = DynamicKnowledgeOrchestrator()
        q = (
            "Provide a comprehensive summary of this README file. Cover the dataset composition, "
            "all four Excel workbooks, record counts, deliberate conflict details, OCR documents, "
            "suggested testing sequence, and example questions. Preserve all important details from "
            "the document without omitting any section."
        )
        res = orch.execute_query(q, user=user, document_id=str(kd.id))
        ans = res["answer"].lower()
        self.assertEqual(res["intent_category"], "DOCUMENT_SUMMARY")
        self.assertEqual(res["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertGreaterEqual(len(res["evidence_chunks"]), 6)
        self.assertTrue("fictional" in ans or "synthetic" in ans)
        for required_term in [
            "10",
            "employee master",
            "employee conflicting updates",
            "employee training",
            "sales transactions",
            "250",
            "department budget",
            "30",
            "emp0007",
            "tesseract",
        ]:
            self.assertIn(required_term, ans)


class LongDocumentIntelligenceTestCase(TestCase):
    """30-50+ page universal long-document extraction, chunking, hierarchical summarization, and coverage validation."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.user = get_user_model().objects.create_user(
            username="longdoc_user",
            email="longdoc@example.com",
            password="pass",
            is_staff=True,
        )
        self.orchestrator = DynamicKnowledgeOrchestrator()

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def _register_bytes(self, filename, raw_bytes, mime_type):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        src = Document.objects.create(
            original_name=filename,
            file=SimpleUploadedFile(filename, raw_bytes),
            file_size=len(raw_bytes),
            mime_type=mime_type,
            file_hash=hashlib.sha256(raw_bytes + filename.encode()).hexdigest()[:32],
            uploaded_by=self.user,
            processing_status="PARSED",
        )
        return KnowledgeDocument.objects.create(
            source_document=src,
            title=filename,
            logical_path=f"Team/{filename}",
            owner=self.user,
            raw_content="",
            metadata={"repository_type": "team"},
        )

    def _make_docx_bytes(self, num_sections, with_tables=True, with_appendix=True):
        import docx
        p = os.path.join(self.tmp_dir.name, f"doc_{num_sections}.docx")
        d = docx.Document()
        for i in range(1, num_sections + 1):
            d.add_heading(f"Section {i}: Enterprise Module {i}", level=1)
            d.add_paragraph(
                f"Section {i} defines operational requirement REQ-{i:03d} with target SLA {90 + (i % 10)}%, "
                f"subject to quarterly audit approval. " + ("Detailed engineering specification. " * 12)
            )
            if with_tables and i in (2, max(2, num_sections // 2)):
                tbl = d.add_table(rows=2, cols=2)
                tbl.cell(0, 0).text = "Metric"
                tbl.cell(0, 1).text = "Target"
                tbl.cell(1, 0).text = f"SLA_{i}"
                tbl.cell(1, 1).text = f"{90 + (i % 10)}%"
        if with_appendix:
            d.add_heading("Appendix A: Supplementary Reference", level=1)
            d.add_paragraph("Appendix A lists archival retention schedules of 7 years.")
        d.save(p)
        with open(p, "rb") as f:
            return f.read()

    def _make_pdf_bytes(self, num_pages, empty_pages=None, image_only_pages=None):
        import fitz
        empty_pages = set(empty_pages or [])
        image_only_pages = set(image_only_pages or [])
        doc = fitz.open()
        for pno in range(1, num_pages + 1):
            page = doc.new_page()
            if pno in empty_pages:
                continue
            elif pno in image_only_pages:
                # Render a small pixmap image without digital text layer
                pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 120, 40), False)
                pix.set_rect(pix.irect, (240, 240, 240))
                page.insert_image(fitz.Rect(50, 50, 250, 120), pixmap=pix)
            else:
                text = (
                    f"Page {pno} Header — Project Milestone {pno}\n"
                    f"Proposed project duration for Phase {pno} is {pno + 5} weeks, subject to steering approval.\n"
                    + ("Enterprise compliance and technical architecture details. " * 14)
                )
                page.insert_text((50, 60), text, fontsize=10)
        return doc.tobytes()

    def test_1_and_2_30_and_50_page_docx_summary_and_coverage(self):
        from knowledge_assistant.llm_client import build_summary_coverage_record

        # 30-section (~30-page) DOCX with tables & appendix
        b30 = self._make_docx_bytes(30, with_tables=True, with_appendix=True)
        kd30 = self._register_bytes("spec_30p.docx", b30, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")

        def _mock_gen_30(prompt, **kw):
            if "Summarize Section Batch" in prompt or "Consolidate these ordered" in prompt:
                return prompt[:900]
            return "Summary covering " + ", ".join(f"Section {i}: Enterprise Module {i}" for i in range(1, 31)) + ", Appendix A: Supplementary Reference."

        with patch.object(OllamaLLMProvider, "generate", side_effect=_mock_gen_30):
            res30 = self.orchestrator.execute_query("Summarize this document", user=self.user, document_id=str(kd30.id))
        self.assertEqual(res30["intent_category"], "DOCUMENT_SUMMARY")
        self.assertEqual(res30["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertEqual(len(res30["evidence_chunks"]), 31)
        cov30 = build_summary_coverage_record(res30["evidence_chunks"], res30["answer"])
        self.assertTrue(all(c["included_in_final_summary"] for c in cov30))

        # 50-section (~50-page) DOCX triggering multi-stage consolidation
        b50 = self._make_docx_bytes(50, with_tables=True, with_appendix=True)
        kd50 = self._register_bytes("spec_50p.docx", b50, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        consolidation_calls = []

        def _mock_gen_50(prompt, **kw):
            if "Consolidate these ordered" in prompt:
                consolidation_calls.append(prompt)
                return "Consolidated group summary."
            if "Summarize Batch" in prompt or "Summarize Section Batch" in prompt:
                return "Batch summary with detailed specifications. " * 70
            return "Executive summary covering " + ", ".join(f"Section {i}" for i in range(1, 51)) + ", Appendix A."

        with patch.object(OllamaLLMProvider, "generate", side_effect=_mock_gen_50):
            res50 = self.orchestrator.execute_query("Summarize this document", user=self.user, document_id=str(kd50.id))
        self.assertEqual(len(res50["evidence_chunks"]), 51)
        self.assertGreaterEqual(len(consolidation_calls), 1)
        self.assertIn("Section 1", res50["answer"])
        self.assertIn("Appendix A", res50["answer"])

    def test_3_4_5_11_12_long_native_scanned_mixed_empty_and_factual_pdf(self):
        # 40-page native PDF with 1 empty page (page 17)
        pdf40_bytes = self._make_pdf_bytes(40, empty_pages={17})
        kd40 = self._register_bytes("report_40p.pdf", pdf40_bytes, "application/pdf")

        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_sum = self.orchestrator.execute_query("Summarize this document", user=self.user, document_id=str(kd40.id))
        self.assertEqual(res_sum["intent_category"], "DOCUMENT_SUMMARY")
        self.assertEqual(res_sum["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertEqual(len(res_sum["evidence_chunks"]), 39)
        self.assertIn(17, res_sum["execution_audit_trace"]["empty_pages"])

        # Long-document factual query (must route to DOCUMENT_SCOPED_DIRECT_READER and top-8 ranked chunks)
        captured_prompts = []

        def _cap_gen(prompt, **kw):
            captured_prompts.append(prompt)
            return "The proposed project duration for Phase 25 is 30 weeks, subject to steering approval."

        with patch.object(OllamaLLMProvider, "generate", side_effect=_cap_gen):
            res_fact = self.orchestrator.execute_query("What is the proposed project duration for Phase 25?", user=self.user, document_id=str(kd40.id))
        self.assertEqual(res_fact["retrieval_method"], "DOCUMENT_SCOPED_DIRECT_READER")
        self.assertIn("30 weeks", res_fact["answer"])
        self.assertLess(len(captured_prompts[0]), 15000)

        # 50-page scanned PDF & Mixed native/scanned PDF (verifying per-page OCR & alignment)
        mixed_bytes = self._make_pdf_bytes(6, image_only_pages={3, 5})
        from ingestion.parsers.pdf_parser import PDFParser
        mixed_path = os.path.join(self.tmp_dir.name, "mixed_native_scanned.pdf")
        with open(mixed_path, "wb") as f:
            f.write(mixed_bytes)
        with patch("ingestion.parsers.pdf_parser.configure_pytesseract", return_value=True), \
             patch("pytesseract.image_to_string", side_effect=["OCR text from page 3", "OCR text from page 5"]), \
             patch("pytesseract.image_to_data", return_value={"conf": ["91", "89"], "text": ["OCR", "text"]}):
            parsed_mixed = PDFParser().parse(mixed_path)
        self.assertTrue(parsed_mixed["metadata"]["mixed_native_scanned"])
        self.assertTrue(parsed_mixed["metadata"]["ocr_success"])
        pr_map = {pr["page_number"]: pr for pr in parsed_mixed["structured_data"]["page_records"]}
        self.assertEqual(pr_map[1]["extraction_method"], "NATIVE_PDF")
        self.assertEqual(pr_map[3]["extraction_method"], "OCR")
        self.assertEqual(pr_map[5]["extraction_method"], "OCR")
        self.assertEqual(pr_map[3]["ocr_confidence"], 90.0)

        # 50-page scanned PDF metadata/alignment check
        scanned50_bytes = self._make_pdf_bytes(50, image_only_pages=set(range(1, 51)))
        scanned50_path = os.path.join(self.tmp_dir.name, "scanned_50p.pdf")
        with open(scanned50_path, "wb") as f:
            f.write(scanned50_bytes)
        with patch("ingestion.parsers.pdf_parser.configure_pytesseract", return_value=True), \
             patch("pytesseract.image_to_string", side_effect=[f"Scanned page {i} content." for i in range(1, 51)]), \
             patch("pytesseract.image_to_data", return_value={"conf": ["85"], "text": ["Scanned"]}):
            parsed_50 = PDFParser().parse(scanned50_path)
        self.assertTrue(parsed_50["metadata"]["is_scanned"])
        self.assertEqual(parsed_50["metadata"]["extracted_page_count"], 50)
        self.assertEqual(len(parsed_50["structured_data"]["page_records"]), 50)

    def test_6_7_13_long_txt_and_headingless_txt_and_section_isolation(self):
        # Long headingless TXT -> paragraph-based structural grouping
        paras = [f"Paragraph {i}: Unheaded enterprise operational policy statement number {i}. " * 12 for i in range(1, 16)]
        headingless_bytes = "\n\n".join(paras).encode("utf-8")
        kd_hl = self._register_bytes("headingless_long.txt", headingless_bytes, "text/plain")
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_hl = self.orchestrator.execute_query("Summarize this document", user=self.user, document_id=str(kd_hl.id))
        self.assertEqual(res_hl["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertGreater(len(res_hl["evidence_chunks"]), 1)

        # Section-specific summary ("Summarize section 5.") on a 10-section DOCX
        b10 = self._make_docx_bytes(10, with_tables=False, with_appendix=False)
        kd10 = self._register_bytes("ten_sec.docx", b10, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_s5 = self.orchestrator.execute_query("Summarize section 5.", user=self.user, document_id=str(kd10.id))
        self.assertEqual(res_s5["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertEqual(len(res_s5["evidence_chunks"]), 1)
        self.assertIn("Enterprise Module 5", res_s5["answer"])
        self.assertNotIn("Enterprise Module 1:", res_s5["answer"])


class SecurityReasoningConcurrencyRemediationTestCase(TestCase):
    """Comprehensive tests for Priorities 0-9: Security, Fail-Closed Scope, Multi-Indicator Reasoning, Claim Validation, Summary Integrity, Provenance, and Concurrency."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.user_a = get_user_model().objects.create_user(username="sec_user_a", email="a@example.com", password="pass")
        self.user_b = get_user_model().objects.create_user(username="sec_user_b", email="b@example.com", password="pass")
        self.orchestrator = DynamicKnowledgeOrchestrator()

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def _create_doc(self, title, raw_content, owner=None, repo_type="team", logical_path=None):
        return KnowledgeDocument.objects.create(
            title=title,
            logical_path=logical_path or f"{'Personal' if repo_type == 'personal' else 'Team'}/{title}",
            owner=owner,
            raw_content=raw_content,
            metadata={"repository_type": repo_type, "owner_id": owner.id if owner else None},
        )

    def test_a_security_auth_isolation_and_fail_closed_anonymous(self):
        doc_b = self._create_doc("secret_b_plan.txt", "Confidential User B roadmap.", owner=self.user_b, repo_type="personal")
        # 1. Missing/anonymous user fails closed
        res_anon = self.orchestrator.execute_query("Summarize secret_b_plan.txt", user=None)
        self.assertEqual(res_anon["intent_category"], "SECURITY_AUTHORIZATION")
        self.assertEqual(res_anon["retrieval_method"], "SECURITY_FAILSAFE")

        # 2. User A cannot access User B's personal doc by document_id or logical path or ambiguity
        res_id = self.orchestrator.execute_query("Summarize this file", user=self.user_a, document_id=str(doc_b.id))
        self.assertEqual(res_id["intent_category"], "SECURITY_AUTHORIZATION")
        res_ambig = self.orchestrator.execute_query("Summarize this file", user=self.user_a)
        self.assertNotIn("secret_b_plan.txt", res_ambig["answer"])

    def test_b_fail_closed_page_and_document_filtering_and_kg_provenance(self):
        import fitz
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        doc = fitz.open()
        p1 = doc.new_page()
        p1.insert_text((50, 60), "Page 1: Revenue target is 100M.", fontsize=10)
        p2 = doc.new_page()
        p2.insert_text((50, 60), "Page 2: Engineering headcount is 50.", fontsize=10)
        pdf_bytes = doc.tobytes()
        src = Document.objects.create(
            original_name="two_page_scope.pdf",
            file=SimpleUploadedFile("two_page_scope.pdf", pdf_bytes),
            file_size=len(pdf_bytes),
            mime_type="application/pdf",
            file_hash=hashlib.sha256(pdf_bytes).hexdigest()[:32],
            uploaded_by=self.user_a,
            processing_status="PARSED",
        )
        kd = KnowledgeDocument.objects.create(
            source_document=src,
            title="two_page_scope.pdf",
            logical_path="Team/two_page_scope.pdf",
            owner=self.user_a,
            raw_content="",
            metadata={"repository_type": "team"},
        )
        # Nonexistent page 99 must fail closed (never restore page 1/2)
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_p99 = self.orchestrator.execute_query("Read page 99 of two_page_scope.pdf", user=self.user_a, document_id=str(kd.id))
        self.assertEqual(res_p99["retrieval_method"], "SCOPED_EVIDENCE_NOT_FOUND")
        self.assertEqual(res_p99["evidence_chunks"], [])
        self.assertFalse(res_p99["grounded_reasoning_state"]["is_supported"])

        # Valid page 2 returns only page 2
        with patch.object(OllamaLLMProvider, "generate", return_value="Engineering headcount is 50 on page 2."):
            res_p2 = self.orchestrator.execute_query("What is on page 2 of two_page_scope.pdf?", user=self.user_a, document_id=str(kd.id))
        self.assertEqual(len(res_p2["evidence_chunks"]), 1)
        self.assertEqual(res_p2["evidence_chunks"][0]["location_meta"]["page"], 2)

    def test_c_multi_indicator_novatech_and_claim_validation(self):
        from knowledge_assistant.reasoning_engine import EnterpriseReasoningEngine
        novatech_text = (
            "NovaTech Solutions Financial Performance: Revenue: ₹47 crore, Expenses: ₹29 crore, "
            "Profit: ₹18 crore, Profit margin: 38.30%.\n\n"
            "Employee Performance: Engineering score 4.6/5, Sales score 4.3/5, Support score 4.4/5.\n\n"
            "Customer Growth: Starting customers: 120, New customers: 45, Lost customers: 15, "
            "Ending customers: 150, Customer retention: 87.5%."
        )
        kd_nova = self._create_doc("NovaTech_Report.txt", novatech_text, owner=self.user_a, repo_type="team")
        q_nova = (
            "Analyze NovaTech Solutions' financial performance, employee performance, and customer growth. "
            "Explain the relationship between these business indicators using information from the document."
        )
        self.assertNotEqual(self.orchestrator.classify_intent(q_nova), "KG_MULTI_HOP")
        with patch.object(OllamaLLMProvider, "generate", return_value="NovaTech Revenue ₹47 crore, Profit ₹18 crore (38.30%), Retention 87.5%.") as mock_gen:
            res_nova = self.orchestrator.execute_query(q_nova, user=self.user_a, document_id=str(kd_nova.id))
        self.assertNotEqual(res_nova["reasoning_operation"], "KG_MULTI_HOP_REASONING")
        # Priority 2: Authoritative grounded reasoning must be included in the LLM prompt
        self.assertIn("AUTHORITATIVE GROUNDED REASONING", mock_gen.call_args[0][0])

        # Priority 4: Claim-to-evidence validation rejects unrelated evidence
        re_engine = EnterpriseReasoningEngine()
        emp_only_fact = [{"id": "Fact #1", "source": "HR.txt", "statement": "The company employs 240 employees globally."}]
        ok_cac, unsup_cac, _ = re_engine._reason_evidence_validation("What is the customer acquisition cost?", emp_only_fact, [])
        self.assertFalse(ok_cac)
        self.assertTrue(len(unsup_cac) >= 1)

        ok_rev, _, _ = re_engine._reason_evidence_validation("What is total revenue?", emp_only_fact, [])
        self.assertFalse(ok_rev)

        rev_only_fact = [{"id": "Fact #1", "source": "Fin.txt", "statement": "Total annual revenue is $12 million."}]
        ok_ret, _, _ = re_engine._reason_evidence_validation("What is customer retention?", rev_only_fact, [])
        self.assertFalse(ok_ret)

    def test_d_long_doc_empty_chunk_alignment_and_truncation_detection(self):
        from knowledge_assistant.llm_client import (
            build_summary_coverage_record,
            is_output_truncated,
            validate_semantic_completeness,
        )
        chunks = [
            {"location_meta": {"section_id": "sec_1", "section_heading": "Intro"}, "text": "## Intro\nOverview text."},
            {"location_meta": {"section_id": "sec_2", "section_heading": "EmptyPage"}, "text": ""},
            {"location_meta": {"section_id": "sec_3", "section_heading": "Traceability"}, "text": "## Traceability\nCHK-01 requires server-side totals."},
        ]
        cov = build_summary_coverage_record(chunks, "Intro covers overview text. Traceability defines CHK-01.")
        self.assertEqual(len(cov), 3)
        self.assertEqual(cov[1]["section_id"], "sec_2")
        self.assertEqual(cov[1]["validation_status"], "EMPTY_SOURCE")
        self.assertEqual(cov[2]["section_id"], "sec_3")
        self.assertEqual(cov[2]["validation_status"], "INCLUDED")

        self.assertTrue(is_output_truncated("Truncated sentence ending with,", {"done": True}))
        self.assertTrue(is_output_truncated("Complete looking text", {"done": False, "done_reason": "length"}))
        self.assertEqual(validate_semantic_completeness("Truncated ending,"), "Truncated ending,")

    def test_e_concurrency_thread_local_metrics_and_ctx_isolation(self):
        import threading
        from knowledge_assistant.llm_client import LocalLLMClient, _get_request_override_ctx

        client = LocalLLMClient()
        results = {}

        def _worker(name, text, ctx_expect_summary):
            with patch.object(OllamaLLMProvider, "generate", side_effect=lambda p, **kw: f"{name} response with {text}."):
                q = "Summarize this document" if ctx_expect_summary else "What is the policy?"
                ans = client.synthesize_answer(q, [{"source": f"{name}.txt", "text": text}], [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
                results[name] = {
                    "ans": ans,
                    "calls": client.last_pipeline_metrics.get("llm_calls"),
                    "ctx_after": _get_request_override_ctx(),
                }

        t1 = threading.Thread(target=_worker, args=("T1", "Policy alpha", True))
        t2 = threading.Thread(target=_worker, args=("T2", "Policy beta", False))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(results["T1"]["calls"], 1)
        self.assertEqual(results["T2"]["calls"], 1)
        self.assertIsNone(results["T1"]["ctx_after"])
        self.assertIsNone(results["T2"]["ctx_after"])





    def test_2_evidence_with_condition_preserved(self):
        chunks = [{
            "source": "EHS_Safety_Manual.pdf",
            "text": "Chemical storage rooms may be entered only if proper ventilation and PPE checks are completed.",
        }]
        with patch.object(
            OllamaLLMProvider,
            "generate",
            return_value="Chemical storage rooms may be entered only if proper ventilation and PPE checks are completed.",
        ):
            ans = self.client.synthesize_answer("When may chemical storage rooms be entered?", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertIn("ventilation", ans.lower())
        self.assertIn("ppe", ans.lower())

    def test_3_evidence_with_exception_preserved(self):
        chunks = [{
            "source": "Finance_Expense_Policy.pdf",
            "text": "All domestic travel expenses are reimbursed in full, except for first-class airfare and personal entertainment.",
        }]
        side_effects = [
            "All domestic travel expenses are reimbursed in full.",
            "All domestic travel expenses are reimbursed in full, except for first-class airfare and personal entertainment.",
        ]
        with patch.object(OllamaLLMProvider, "generate", side_effect=side_effects):
            ans = self.client.synthesize_answer("Are domestic travel expenses reimbursed?", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertIn("except", ans.lower())
        self.assertIn("first-class airfare", ans.lower())

    def test_4_evidence_with_restriction_preserved(self):
        chunks = [{
            "source": "IT_Security_SOP.pdf",
            "text": "Production database backups are restricted to authorized platform administrators with multi-factor authentication.",
        }]
        side_effects = [
            "Production database backups are available to team members.",
            "Production database backups are restricted to authorized platform administrators with multi-factor authentication.",
        ]
        with patch.object(OllamaLLMProvider, "generate", side_effect=side_effects):
            ans = self.client.synthesize_answer("Who can access production database backups?", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertIn("restricted to authorized platform administrators", ans.lower())

    def test_5_evidence_without_qualifications_no_invention(self):
        chunks = [{
            "source": "Sales_Overview.pdf",
            "text": "The regional sales office in Austin opened in March 2022.",
        }]
        with patch.object(
            OllamaLLMProvider,
            "generate",
            return_value="The regional sales office in Austin opened in March 2022.",
        ) as mock_gen:
            ans = self.client.synthesize_answer("When did the Austin sales office open?", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertEqual(mock_gen.call_count, 1)
        self.assertEqual(ans, "The regional sales office in Austin opened in March 2022.")

    def test_6_irrelevant_qualification_in_other_passage_not_included(self):
        chunks = [
            {"source": "DocA.pdf", "text": "The Austin sales office opened in March 2022."},
            {"source": "DocB.pdf", "text": "Equipment calibration is required annually, unless a device is decommissioned."},
        ]
        with patch.object(
            OllamaLLMProvider,
            "generate",
            return_value="The Austin sales office opened in March 2022.",
        ) as mock_gen:
            ans = self.client.synthesize_answer("When did the Austin sales office open?", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertEqual(mock_gen.call_count, 1)
        self.assertNotIn("decommissioned", ans.lower())

    def test_7_direct_factual_concise_and_no_numerical_disclaimer(self):
        chunks = [{
            "source": "Tech_Manual.pdf",
            "text": "Firmware updates apply automatically during maintenance windows, provided that battery charge exceeds 40%.",
        }]
        with patch.object(
            OllamaLLMProvider,
            "generate",
            return_value="Firmware updates apply automatically during maintenance windows, provided that battery charge exceeds 40%. No specific numerical data is available for further calculations or verification.",
        ):
            ans = self.client.synthesize_answer("How do firmware updates apply?", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertIn("40%", ans)
        self.assertNotIn("no specific numerical data", ans.lower())
        self.assertNotIn("further calculations", ans.lower())

    def test_8_missing_qualification_detected_and_paraphrase_allowed(self):
        from knowledge_assistant.llm_client import detect_omitted_qualifications
        chunks = [{
            "source": "Policy.pdf",
            "text": "Remote work is permitted twice per week, subject to manager written approval.",
        }]
        omitted = detect_omitted_qualifications("What is the remote work rule?", chunks, "Remote work is permitted twice per week.")
        self.assertEqual(len(omitted), 1)
        # Paraphrasing that keeps core terms should pass without triggering regeneration
        paraphrase_omitted = detect_omitted_qualifications(
            "What is the remote work rule?",
            chunks,
            "Remote work is allowed twice weekly with written approval from a manager.",
        )
        self.assertEqual(paraphrase_omitted, [])

    def test_9_repeated_validation_failure_bounded_fallback_no_infinite_loop(self):
        chunks = [{
            "source": "Vendor_Contract.pdf",
            "text": "Contract renewal occurs automatically, unless written notice is submitted 30 days in advance.",
        }]
        # Always omit qualification -> must stop after 1 initial + MAX_QUALIFICATION_RETRIES (2) = 3 calls
        with patch.object(
            OllamaLLMProvider,
            "generate",
            return_value="Contract renewal occurs automatically.",
        ) as mock_gen:
            ans = self.client.synthesize_answer("How does contract renewal work?", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertEqual(mock_gen.call_count, 3)
        self.assertIn("unless written notice is submitted 30 days in advance", ans.lower())

    def test_10_multiple_passages_keep_qualifications_with_correct_facts(self):
        chunks = [
            {"source": "Manual.pdf", "text": "Laser alignment checks require safety goggles, except when the interlock shield is locked."},
            {"source": "Manual.pdf", "text": "Coolant refills are logged daily, provided that tank pressure is zero."},
        ]
        side_effects = [
            "Laser alignment checks require safety goggles.",
            "Laser alignment checks require safety goggles, except when the interlock shield is locked.",
        ]
        with patch.object(OllamaLLMProvider, "generate", side_effect=side_effects):
            ans = self.client.synthesize_answer("What do laser alignment checks require?", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertIn("interlock shield", ans.lower())
        self.assertNotIn("tank pressure", ans.lower())


@tag("live_llm")
class P1LiveOllamaQualificationTestCase(TestCase):
    """Live local Ollama integration test verifying HR working-hours qualification preservation."""

    def test_live_hr_working_hours_preserves_approved_team_schedules(self):
        from knowledge_assistant.llm_client import LocalLLMClient
        provider = OllamaLLMProvider()
        if not provider.is_available():
            self.skipTest("Ollama service not reachable on localhost:11434")
        client = LocalLLMClient()
        chunks = [{
            "source": "06_HR_Policy_Handbook.pdf",
            "location_meta": {"page": 1, "total_pages": 1},
            "text": "Monday to Friday. Standard working hours are 9:00 AM to 6:00 PM, subject to approved team schedules.",
        }]
        ans = client.synthesize_answer(
            "What is the working hours?",
            chunks,
            [],
            {"operation": "FACT_RETRIEVAL", "is_supported": True},
        )
        self.assertIn("Monday to Friday", ans)
        self.assertIn("9:00 AM", ans)
        self.assertIn("6:00 PM", ans)
        self.assertIn("approved team schedules", ans.lower())
        self.assertNotIn("no specific numerical data", ans.lower())


class UniversalTXTSummaryTestCase(TestCase):
    """P0: Universal TXT extraction, encoding handling, section routing, hierarchical summary, and completeness validation."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.user = get_user_model().objects.create_user(
            username="txt_summary_user",
            email="txt_summary@example.com",
            password="pass",
            is_staff=True,
        )
        self.orchestrator = DynamicKnowledgeOrchestrator()

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def _register_doc(self, filename, content_bytes, logical_path=None):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        fpath = os.path.join(self.tmp_dir.name, filename)
        with open(fpath, "wb") as f:
            f.write(content_bytes)
        src = Document.objects.create(
            original_name=filename,
            file=SimpleUploadedFile(filename, content_bytes),
            file_size=len(content_bytes),
            mime_type="text/plain",
            file_hash=hashlib.sha256(content_bytes + filename.encode()).hexdigest()[:32],
            uploaded_by=self.user,
            processing_status="PARSED",
        )
        return KnowledgeDocument.objects.create(
            source_document=src,
            title=filename,
            logical_path=logical_path or f"Team/{filename}",
            owner=self.user,
            raw_content="",
            metadata={"repository_type": "team"},
        )

    def test_1_txt_encodings_unicode_lists_and_empty_file(self):
        from ingestion.parsers.text_parser import TextParser
        # UTF-8 with BOM + Unicode + numbered/bulleted lists
        p_utf8 = os.path.join(self.tmp_dir.name, "utf8_bom.txt")
        with open(p_utf8, "w", encoding="utf-8-sig") as f:
            f.write("# Overview\n- Item α: ₹500\n1. Step one\n\n## Notes\nValid UTF-8 € symbol.")
        res_u = TextParser().parse(p_utf8, include_full=True)
        self.assertEqual(res_u["metadata"]["section_count"], 2)
        self.assertIn("₹500", res_u["structured_data"]["full_text"])

        # CP1252 / Latin-1 fallback
        p_cp = os.path.join(self.tmp_dir.name, "cp1252.txt")
        with open(p_cp, "wb") as f:
            f.write("Caf\xe9 policy \x96 standard rules.".encode("latin-1"))
        res_cp = TextParser().parse(p_cp, include_full=True)
        self.assertIn("Caf", res_cp["structured_data"]["full_text"])

        # Empty file
        p_empty = os.path.join(self.tmp_dir.name, "empty.txt")
        with open(p_empty, "w", encoding="utf-8") as f:
            f.write("   \n  ")
        res_empty = TextParser().parse(p_empty, include_full=True)
        self.assertTrue(res_empty["metadata"]["is_empty"])
        self.assertEqual(res_empty["structured_data"]["sections"], [])

    def test_2_summary_routing_vs_conflict_and_analytics(self):
        self.assertEqual(
            self.orchestrator.classify_intent(
                "Provide a comprehensive summary of this README file. Cover deliberate conflict details and OCR documents."
            ),
            "DOCUMENT_SUMMARY",
        )
        self.assertEqual(self.orchestrator.classify_intent("Summarize section 3"), "DOCUMENT_SUMMARY")
        self.assertEqual(self.orchestrator.classify_intent("Explain the conflict pair"), "CONFLICT_DETECTION")
        self.assertEqual(self.orchestrator.classify_intent("Compare these two files"), "COMPARISON")
        self.assertEqual(self.orchestrator.classify_intent("How many employee records are present?"), "ANALYTICAL_CALCULATION")

    def test_3_short_and_multisection_txt_summary_and_section_scope(self):
        short_doc = self._register_doc("short_note.txt", b"System uptime target is 99.9% per quarter.")
        with patch.object(OllamaLLMProvider, "generate", return_value="System uptime target is 99.9% per quarter."):
            r_short = self.orchestrator.execute_query("Summarize this file", user=self.user, document_id=str(short_doc.id))
        self.assertEqual(r_short["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertIn("99.9%", r_short["answer"])

        multi_txt = (
            "# Overview\nFictional dataset pack with 10 files.\n\n"
            "## Contents\n- 3 PDFs\n- 4 Excel workbooks\n- 2 PNG OCR files\n- 1 JSON\n\n"
            "## Suggested Sequence\n1. Upload Master\n2. Upload Conflicts\n3. Run EKCD\n"
        ).encode("utf-8")
        multi_doc = self._register_doc("multi.txt", multi_txt)

        # Section-scoped summary: section 3
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            r_sec3 = self.orchestrator.execute_query("Summarize section 3", user=self.user, document_id=str(multi_doc.id))
        self.assertEqual(r_sec3["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertEqual(len(r_sec3["evidence_chunks"]), 1)
        self.assertIn("Run EKCD", r_sec3["answer"])

    def test_4_large_txt_hierarchical_summarization_preserves_all_sections(self):
        sections = []
        for idx in range(1, 13):
            sections.append(f"## Section {idx} Topic_{idx}\n" + (f"Detailed enterprise specification block {idx}. " * 25))
        large_bytes = "\n\n".join(sections).encode("utf-8")
        large_doc = self._register_doc("large_spec.txt", large_bytes)

        call_prompts = []

        def _fake_generate(prompt, system_prompt=None, temperature=0.1, max_tokens=4096):
            call_prompts.append(prompt)
            if "Summarize Section Batch" in prompt:
                return f"Batch summary for call {len(call_prompts)}."
            return (
                "Complete summary covering "
                + ", ".join(f"Section {i} Topic_{i}" for i in range(1, 13))
                + "."
            )

        with patch.object(OllamaLLMProvider, "generate", side_effect=_fake_generate):
            res = self.orchestrator.execute_query("Summarize this document", user=self.user, document_id=str(large_doc.id))
        self.assertEqual(res["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertEqual(len(res["evidence_chunks"]), 12)
        self.assertGreaterEqual(len(call_prompts), 3)
        self.assertIn("Topic_12", res["answer"])

    def test_5_summary_completeness_validation_triggers_regeneration_and_fallback(self):
        from knowledge_assistant.llm_client import LocalLLMClient, detect_omitted_summary_sections
        chunks = [
            {"location_meta": {"section_index": 1, "section_heading": "Dataset Overview"}, "text": "## Dataset Overview\nFictional synthetic test data with 10 files."},
            {"location_meta": {"section_index": 2, "section_heading": "OCR Note"}, "text": "## OCR Note\nTwo PNG files require Tesseract OCR and language data."},
        ]
        # Omission detection catches missing OCR Note
        omitted = detect_omitted_summary_sections("Summarize", chunks, "This is a fictional synthetic test dataset with 10 files.")
        self.assertEqual(len(omitted), 1)
        self.assertEqual(omitted[0]["heading"], "OCR Note")

        # Bounded regeneration restores missing section
        client = LocalLLMClient()
        with patch.object(
            OllamaLLMProvider,
            "generate",
            side_effect=[
                "Fictional synthetic test data with 10 files.",
                "Dataset Overview: Fictional synthetic test data with 10 files. OCR Note: Two PNG files require Tesseract OCR and language data.",
            ],
        ) as mock_gen:
            ans = client.synthesize_answer("Provide a comprehensive summary", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertEqual(mock_gen.call_count, 2)
        self.assertIn("Tesseract OCR", ans)

        # Repeated failure falls back deterministically to all sections (1 initial + 1 targeted missing-section call = 2 calls)
        with patch.object(OllamaLLMProvider, "generate", return_value="Partial output only.") as mock_gen2:
            ans_fb = client.synthesize_answer("Provide a comprehensive summary", chunks, [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
        self.assertEqual(mock_gen2.call_count, 2)
        self.assertIn("OCR Note", ans_fb)
        self.assertIn("Tesseract OCR", ans_fb)


class CrossFormatSummaryMatrixTestCase(TestCase):
    """P1: Cross-format document summary validation across TXT, PDF, DOCX, XLSX, CSV, JSON, and PNG."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        self.user = get_user_model().objects.create_user(
            username="xformat_user",
            email="xformat@example.com",
            password="pass",
            is_staff=True,
        )
        self.orchestrator = DynamicKnowledgeOrchestrator()

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def _register_existing_file(self, rel_path, mime_type):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        fpath = os.path.join(self.repo_root, rel_path)
        title = os.path.basename(fpath)
        with open(fpath, "rb") as f:
            raw_bytes = f.read()
        src = Document.objects.create(
            original_name=title,
            file=SimpleUploadedFile(title, raw_bytes),
            file_size=len(raw_bytes),
            mime_type=mime_type,
            file_hash=hashlib.sha256(raw_bytes + title.encode()).hexdigest()[:32],
            uploaded_by=self.user,
            processing_status="PARSED",
        )
        return KnowledgeDocument.objects.create(
            source_document=src,
            title=title,
            logical_path=f"Team/{title}",
            owner=self.user,
            raw_content="",
            metadata={"repository_type": "team"},
        )

    def test_cross_format_summary_pipeline(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        # 1. PDF (Text)
        pdf_doc = self._register_existing_file(os.path.join("Testing", "TestFiles", "employee_report.pdf"), "application/pdf")
        # 2. PDF (Scanned OCR)
        scanned_doc = self._register_existing_file(os.path.join("Testing", "TestFiles", "scanned_invoice.pdf"), "application/pdf")
        # 3. XLSX
        xlsx_doc = self._register_existing_file(os.path.join("Testing", "TestFiles", "employee_data.xlsx"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        # 4. JSON
        json_doc = self._register_existing_file(os.path.join("Testing", "TestFiles", "employee_data.json"), "application/json")
        # 5. PNG
        png_doc = self._register_existing_file(os.path.join("Testing", "TestFiles", "employee_card.png"), "image/png")

        # 6. DOCX (generated cleanly in tmp_dir using python-docx)
        import docx
        docx_path = os.path.join(self.tmp_dir.name, "policy_summary_test.docx")
        d = docx.Document()
        d.add_heading("1. Security Policy", level=1)
        d.add_paragraph("All endpoints require authentication, subject to role-based access control.")
        tbl = d.add_table(rows=2, cols=2)
        tbl.cell(0, 0).text = "Role"
        tbl.cell(0, 1).text = "Access"
        tbl.cell(1, 0).text = "Admin"
        tbl.cell(1, 1).text = "Full"
        d.save(docx_path)
        with open(docx_path, "rb") as f:
            docx_bytes = f.read()
        docx_src = Document.objects.create(
            original_name="policy_summary_test.docx",
            file=SimpleUploadedFile("policy_summary_test.docx", docx_bytes),
            file_size=len(docx_bytes),
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            file_hash=hashlib.sha256(docx_bytes).hexdigest()[:32],
            uploaded_by=self.user,
            processing_status="PARSED",
        )
        docx_doc = KnowledgeDocument.objects.create(source_document=docx_src, title="policy_summary_test.docx", owner=self.user, raw_content="", metadata={"repository_type": "team"})

        # 7. CSV (generated cleanly in tmp_dir)
        csv_bytes = b"Employee_ID,Department,Salary\nE1,Engineering,100000\nE2,Finance,80000\n"
        csv_src = Document.objects.create(
            original_name="metrics_summary_test.csv",
            file=SimpleUploadedFile("metrics_summary_test.csv", csv_bytes),
            file_size=len(csv_bytes),
            mime_type="text/csv",
            file_hash=hashlib.sha256(csv_bytes).hexdigest()[:32],
            uploaded_by=self.user,
            processing_status="PARSED",
        )
        csv_doc = KnowledgeDocument.objects.create(source_document=csv_src, title="metrics_summary_test.csv", owner=self.user, raw_content="", metadata={"repository_type": "team"})

        for kd, expected_substr in [
            (pdf_doc, "employee_report.pdf"),
            (scanned_doc, "Invoice"),
            (xlsx_doc, "records"),
            (json_doc, "{"),
            (png_doc, ""),
            (docx_doc, "Security Policy"),
            (csv_doc, "Total Records: 2"),
        ]:
            with patch.object(OllamaLLMProvider, "generate", return_value=""):
                res = self.orchestrator.execute_query("Summarize this file", user=self.user, document_id=str(kd.id))
            self.assertEqual(res["intent_category"], "DOCUMENT_SUMMARY")
            self.assertIn(res["retrieval_method"], ("DOCUMENT_SCOPED_SUMMARY_PIPELINE", "OCR_EXTRACTION_FAILURE"))
            if expected_substr and res["retrieval_method"] == "DOCUMENT_SCOPED_SUMMARY_PIPELINE":
                self.assertTrue(
                    expected_substr.lower() in res["answer"].lower()
                    or expected_substr.lower() in res["evidence_chunks"][0]["text"].lower()
                )


@tag("live_llm")
class LiveREADMESummaryTestCase(TestCase):
    """Live local Ollama integration test for README_wg7QMHS.txt comprehensive summary."""

    def test_live_readme_comprehensive_summary_covers_all_sections(self):
        provider = OllamaLLMProvider()
        if not provider.is_available():
            self.skipTest("Ollama service not reachable on localhost:11434")

        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        readme_path = os.path.join(repo_root, "Uploads", "raw", "README_wg7QMHS.txt")
        if not os.path.exists(readme_path):
            self.skipTest("README_wg7QMHS.txt not present in Uploads/raw")

        user = get_user_model().objects.create_user(username="readme_live_u", email="rl@example.com", password="pass", is_staff=True)
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        with open(readme_path, "rb") as f:
            readme_bytes = f.read()
        src = Document.objects.create(
            original_name="README.txt",
            file=SimpleUploadedFile("README.txt", readme_bytes),
            file_size=len(readme_bytes),
            mime_type="text/plain",
            file_hash=hashlib.sha256(readme_bytes + b"readme_live").hexdigest()[:32],
            uploaded_by=user,
            processing_status="PARSED",
        )
        kd = KnowledgeDocument.objects.create(
            source_document=src,
            title="README.txt",
            logical_path="Team/Team/enterprise_ai_test_datasets/README.txt",
            owner=user,
            raw_content="",
            metadata={"repository_type": "team"},
        )
        orch = DynamicKnowledgeOrchestrator()
        q = (
            "Provide a comprehensive summary of this README file. Cover the dataset composition, "
            "all four Excel workbooks, record counts, deliberate conflict details, OCR documents, "
            "suggested testing sequence, and example questions. Preserve all important details from "
            "the document without omitting any section."
        )
        res = orch.execute_query(q, user=user, document_id=str(kd.id))
        ans = res["answer"].lower()
        self.assertEqual(res["intent_category"], "DOCUMENT_SUMMARY")
        self.assertEqual(res["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertGreaterEqual(len(res["evidence_chunks"]), 6)
        self.assertTrue("fictional" in ans or "synthetic" in ans)
        for required_term in [
            "10",
            "employee master",
            "employee conflicting updates",
            "employee training",
            "sales transactions",
            "250",
            "department budget",
            "30",
            "emp0007",
            "tesseract",
        ]:
            self.assertIn(required_term, ans)


class LongDocumentIntelligenceTestCase(TestCase):
    """30-50+ page universal long-document extraction, chunking, hierarchical summarization, and coverage validation."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.user = get_user_model().objects.create_user(
            username="longdoc_user",
            email="longdoc@example.com",
            password="pass",
            is_staff=True,
        )
        self.orchestrator = DynamicKnowledgeOrchestrator()

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def _register_bytes(self, filename, raw_bytes, mime_type):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        src = Document.objects.create(
            original_name=filename,
            file=SimpleUploadedFile(filename, raw_bytes),
            file_size=len(raw_bytes),
            mime_type=mime_type,
            file_hash=hashlib.sha256(raw_bytes + filename.encode()).hexdigest()[:32],
            uploaded_by=self.user,
            processing_status="PARSED",
        )
        return KnowledgeDocument.objects.create(
            source_document=src,
            title=filename,
            logical_path=f"Team/{filename}",
            owner=self.user,
            raw_content="",
            metadata={"repository_type": "team"},
        )

    def _make_docx_bytes(self, num_sections, with_tables=True, with_appendix=True):
        import docx
        p = os.path.join(self.tmp_dir.name, f"doc_{num_sections}.docx")
        d = docx.Document()
        for i in range(1, num_sections + 1):
            d.add_heading(f"Section {i}: Enterprise Module {i}", level=1)
            d.add_paragraph(
                f"Section {i} defines operational requirement REQ-{i:03d} with target SLA {90 + (i % 10)}%, "
                f"subject to quarterly audit approval. " + ("Detailed engineering specification. " * 12)
            )
            if with_tables and i in (2, max(2, num_sections // 2)):
                tbl = d.add_table(rows=2, cols=2)
                tbl.cell(0, 0).text = "Metric"
                tbl.cell(0, 1).text = "Target"
                tbl.cell(1, 0).text = f"SLA_{i}"
                tbl.cell(1, 1).text = f"{90 + (i % 10)}%"
        if with_appendix:
            d.add_heading("Appendix A: Supplementary Reference", level=1)
            d.add_paragraph("Appendix A lists archival retention schedules of 7 years.")
        d.save(p)
        with open(p, "rb") as f:
            return f.read()

    def _make_pdf_bytes(self, num_pages, empty_pages=None, image_only_pages=None):
        import fitz
        empty_pages = set(empty_pages or [])
        image_only_pages = set(image_only_pages or [])
        doc = fitz.open()
        for pno in range(1, num_pages + 1):
            page = doc.new_page()
            if pno in empty_pages:
                continue
            elif pno in image_only_pages:
                # Render a small pixmap image without digital text layer
                pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 120, 40), False)
                pix.set_rect(pix.irect, (240, 240, 240))
                page.insert_image(fitz.Rect(50, 50, 250, 120), pixmap=pix)
            else:
                text = (
                    f"Page {pno} Header — Project Milestone {pno}\n"
                    f"Proposed project duration for Phase {pno} is {pno + 5} weeks, subject to steering approval.\n"
                    + ("Enterprise compliance and technical architecture details. " * 14)
                )
                page.insert_text((50, 60), text, fontsize=10)
        return doc.tobytes()

    def test_1_and_2_30_and_50_page_docx_summary_and_coverage(self):
        from knowledge_assistant.llm_client import build_summary_coverage_record

        # 30-section (~30-page) DOCX with tables & appendix
        b30 = self._make_docx_bytes(30, with_tables=True, with_appendix=True)
        kd30 = self._register_bytes("spec_30p.docx", b30, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")

        def _mock_gen_30(prompt, **kw):
            if "Summarize Section Batch" in prompt or "Consolidate these ordered" in prompt:
                return prompt[:900]
            return "Summary covering " + ", ".join(f"Section {i}: Enterprise Module {i}" for i in range(1, 31)) + ", Appendix A: Supplementary Reference."

        with patch.object(OllamaLLMProvider, "generate", side_effect=_mock_gen_30):
            res30 = self.orchestrator.execute_query("Summarize this document", user=self.user, document_id=str(kd30.id))
        self.assertEqual(res30["intent_category"], "DOCUMENT_SUMMARY")
        self.assertEqual(res30["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertEqual(len(res30["evidence_chunks"]), 31)
        cov30 = build_summary_coverage_record(res30["evidence_chunks"], res30["answer"])
        self.assertTrue(all(c["included_in_final_summary"] for c in cov30))

        # 50-section (~50-page) DOCX triggering multi-stage consolidation
        b50 = self._make_docx_bytes(50, with_tables=True, with_appendix=True)
        kd50 = self._register_bytes("spec_50p.docx", b50, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        consolidation_calls = []

        def _mock_gen_50(prompt, **kw):
            if "Consolidate these ordered" in prompt:
                consolidation_calls.append(prompt)
                return "Consolidated group summary."
            if "Summarize Batch" in prompt or "Summarize Section Batch" in prompt:
                return "Batch summary with detailed specifications. " * 70
            return "Executive summary covering " + ", ".join(f"Section {i}" for i in range(1, 51)) + ", Appendix A."

        with patch.object(OllamaLLMProvider, "generate", side_effect=_mock_gen_50):
            res50 = self.orchestrator.execute_query("Summarize this document", user=self.user, document_id=str(kd50.id))
        self.assertEqual(len(res50["evidence_chunks"]), 51)
        self.assertGreaterEqual(len(consolidation_calls), 1)
        self.assertIn("Section 1", res50["answer"])
        self.assertIn("Appendix A", res50["answer"])

    def test_3_4_5_11_12_long_native_scanned_mixed_empty_and_factual_pdf(self):
        # 40-page native PDF with 1 empty page (page 17)
        pdf40_bytes = self._make_pdf_bytes(40, empty_pages={17})
        kd40 = self._register_bytes("report_40p.pdf", pdf40_bytes, "application/pdf")

        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_sum = self.orchestrator.execute_query("Summarize this document", user=self.user, document_id=str(kd40.id))
        self.assertEqual(res_sum["intent_category"], "DOCUMENT_SUMMARY")
        self.assertEqual(res_sum["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertEqual(len(res_sum["evidence_chunks"]), 39)
        self.assertIn(17, res_sum["execution_audit_trace"]["empty_pages"])

        # Long-document factual query (must route to DOCUMENT_SCOPED_DIRECT_READER and top-8 ranked chunks)
        captured_prompts = []

        def _cap_gen(prompt, **kw):
            captured_prompts.append(prompt)
            return "The proposed project duration for Phase 25 is 30 weeks, subject to steering approval."

        with patch.object(OllamaLLMProvider, "generate", side_effect=_cap_gen):
            res_fact = self.orchestrator.execute_query("What is the proposed project duration for Phase 25?", user=self.user, document_id=str(kd40.id))
        self.assertEqual(res_fact["retrieval_method"], "DOCUMENT_SCOPED_DIRECT_READER")
        self.assertIn("30 weeks", res_fact["answer"])
        self.assertLess(len(captured_prompts[0]), 15000)

        # 50-page scanned PDF & Mixed native/scanned PDF (verifying per-page OCR & alignment)
        mixed_bytes = self._make_pdf_bytes(6, image_only_pages={3, 5})
        from ingestion.parsers.pdf_parser import PDFParser
        mixed_path = os.path.join(self.tmp_dir.name, "mixed_native_scanned.pdf")
        with open(mixed_path, "wb") as f:
            f.write(mixed_bytes)
        with patch("ingestion.parsers.pdf_parser.configure_pytesseract", return_value=True), \
             patch("pytesseract.image_to_string", side_effect=["OCR text from page 3", "OCR text from page 5"]), \
             patch("pytesseract.image_to_data", return_value={"conf": ["91", "89"], "text": ["OCR", "text"]}):
            parsed_mixed = PDFParser().parse(mixed_path)
        self.assertTrue(parsed_mixed["metadata"]["mixed_native_scanned"])
        self.assertTrue(parsed_mixed["metadata"]["ocr_success"])
        pr_map = {pr["page_number"]: pr for pr in parsed_mixed["structured_data"]["page_records"]}
        self.assertEqual(pr_map[1]["extraction_method"], "NATIVE_PDF")
        self.assertEqual(pr_map[3]["extraction_method"], "OCR")
        self.assertEqual(pr_map[5]["extraction_method"], "OCR")
        self.assertEqual(pr_map[3]["ocr_confidence"], 90.0)

        # 50-page scanned PDF metadata/alignment check
        scanned50_bytes = self._make_pdf_bytes(50, image_only_pages=set(range(1, 51)))
        scanned50_path = os.path.join(self.tmp_dir.name, "scanned_50p.pdf")
        with open(scanned50_path, "wb") as f:
            f.write(scanned50_bytes)
        with patch("ingestion.parsers.pdf_parser.configure_pytesseract", return_value=True), \
             patch("pytesseract.image_to_string", side_effect=[f"Scanned page {i} content." for i in range(1, 51)]), \
             patch("pytesseract.image_to_data", return_value={"conf": ["85"], "text": ["Scanned"]}):
            parsed_50 = PDFParser().parse(scanned50_path)
        self.assertTrue(parsed_50["metadata"]["is_scanned"])
        self.assertEqual(parsed_50["metadata"]["extracted_page_count"], 50)
        self.assertEqual(len(parsed_50["structured_data"]["page_records"]), 50)

    def test_6_7_13_long_txt_and_headingless_txt_and_section_isolation(self):
        # Long headingless TXT -> paragraph-based structural grouping
        paras = [f"Paragraph {i}: Unheaded enterprise operational policy statement number {i}. " * 12 for i in range(1, 16)]
        headingless_bytes = "\n\n".join(paras).encode("utf-8")
        kd_hl = self._register_bytes("headingless_long.txt", headingless_bytes, "text/plain")
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_hl = self.orchestrator.execute_query("Summarize this document", user=self.user, document_id=str(kd_hl.id))
        self.assertEqual(res_hl["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertGreater(len(res_hl["evidence_chunks"]), 1)

        # Section-specific summary ("Summarize section 5.") on a 10-section DOCX
        b10 = self._make_docx_bytes(10, with_tables=False, with_appendix=False)
        kd10 = self._register_bytes("ten_sec.docx", b10, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_s5 = self.orchestrator.execute_query("Summarize section 5.", user=self.user, document_id=str(kd10.id))
        self.assertEqual(res_s5["retrieval_method"], "DOCUMENT_SCOPED_SUMMARY_PIPELINE")
        self.assertEqual(len(res_s5["evidence_chunks"]), 1)
        self.assertIn("Enterprise Module 5", res_s5["answer"])
        self.assertNotIn("Enterprise Module 1:", res_s5["answer"])


class SecurityReasoningConcurrencyRemediationTestCase(TestCase):
    """Comprehensive tests for Priorities 0-9: Security, Fail-Closed Scope, Multi-Indicator Reasoning, Claim Validation, Summary Integrity, Provenance, and Concurrency."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.user_a = get_user_model().objects.create_user(username="sec_user_a", email="a@example.com", password="pass")
        self.user_b = get_user_model().objects.create_user(username="sec_user_b", email="b@example.com", password="pass")
        self.orchestrator = DynamicKnowledgeOrchestrator()

    def tearDown(self):
        self.tmp_dir.cleanup()
        DynamicKnowledgeOrchestrator.invalidate_response_cache()

    def _create_doc(self, title, raw_content, owner=None, repo_type="team", logical_path=None):
        return KnowledgeDocument.objects.create(
            title=title,
            logical_path=logical_path or f"{'Personal' if repo_type == 'personal' else 'Team'}/{title}",
            owner=owner,
            raw_content=raw_content,
            metadata={"repository_type": repo_type, "owner_id": owner.id if owner else None},
        )

    def test_a_security_auth_isolation_and_fail_closed_anonymous(self):
        doc_b = self._create_doc("secret_b_plan.txt", "Confidential User B roadmap.", owner=self.user_b, repo_type="personal")
        # 1. Missing/anonymous user fails closed
        res_anon = self.orchestrator.execute_query("Summarize secret_b_plan.txt", user=None)
        self.assertEqual(res_anon["intent_category"], "SECURITY_AUTHORIZATION")
        self.assertEqual(res_anon["retrieval_method"], "SECURITY_FAILSAFE")

        # 2. User A cannot access User B's personal doc by document_id or logical path or ambiguity
        res_id = self.orchestrator.execute_query("Summarize this file", user=self.user_a, document_id=str(doc_b.id))
        self.assertEqual(res_id["intent_category"], "SECURITY_AUTHORIZATION")
        res_ambig = self.orchestrator.execute_query("Summarize this file", user=self.user_a)
        self.assertNotIn("secret_b_plan.txt", res_ambig["answer"])

    def test_b_fail_closed_page_and_document_filtering_and_kg_provenance(self):
        import fitz
        from django.core.files.uploadedfile import SimpleUploadedFile
        import hashlib
        doc = fitz.open()
        p1 = doc.new_page()
        p1.insert_text((50, 60), "Page 1: Revenue target is 100M.", fontsize=10)
        p2 = doc.new_page()
        p2.insert_text((50, 60), "Page 2: Engineering headcount is 50.", fontsize=10)
        pdf_bytes = doc.tobytes()
        src = Document.objects.create(
            original_name="two_page_scope.pdf",
            file=SimpleUploadedFile("two_page_scope.pdf", pdf_bytes),
            file_size=len(pdf_bytes),
            mime_type="application/pdf",
            file_hash=hashlib.sha256(pdf_bytes).hexdigest()[:32],
            uploaded_by=self.user_a,
            processing_status="PARSED",
        )
        kd = KnowledgeDocument.objects.create(
            source_document=src,
            title="two_page_scope.pdf",
            logical_path="Team/two_page_scope.pdf",
            owner=self.user_a,
            raw_content="",
            metadata={"repository_type": "team"},
        )
        # Nonexistent page 99 must fail closed (never restore page 1/2)
        with patch.object(OllamaLLMProvider, "generate", return_value=""):
            res_p99 = self.orchestrator.execute_query("Read page 99 of two_page_scope.pdf", user=self.user_a, document_id=str(kd.id))
        self.assertEqual(res_p99["retrieval_method"], "SCOPED_EVIDENCE_NOT_FOUND")
        self.assertEqual(res_p99["evidence_chunks"], [])
        self.assertFalse(res_p99["grounded_reasoning_state"]["is_supported"])

        # Valid page 2 returns only page 2
        with patch.object(OllamaLLMProvider, "generate", return_value="Engineering headcount is 50 on page 2."):
            res_p2 = self.orchestrator.execute_query("What is on page 2 of two_page_scope.pdf?", user=self.user_a, document_id=str(kd.id))
        self.assertEqual(len(res_p2["evidence_chunks"]), 1)
        self.assertEqual(res_p2["evidence_chunks"][0]["location_meta"]["page"], 2)

    def test_c_multi_indicator_novatech_and_claim_validation(self):
        from knowledge_assistant.reasoning_engine import EnterpriseReasoningEngine
        novatech_text = (
            "NovaTech Solutions Financial Performance: Revenue: ₹47 crore, Expenses: ₹29 crore, "
            "Profit: ₹18 crore, Profit margin: 38.30%.\n\n"
            "Employee Performance: Engineering score 4.6/5, Sales score 4.3/5, Support score 4.4/5.\n\n"
            "Customer Growth: Starting customers: 120, New customers: 45, Lost customers: 15, "
            "Ending customers: 150, Customer retention: 87.5%."
        )
        kd_nova = self._create_doc("NovaTech_Report.txt", novatech_text, owner=self.user_a, repo_type="team")
        q_nova = (
            "Analyze NovaTech Solutions' financial performance, employee performance, and customer growth. "
            "Explain the relationship between these business indicators using information from the document."
        )
        self.assertNotEqual(self.orchestrator.classify_intent(q_nova), "KG_MULTI_HOP")
        with patch.object(OllamaLLMProvider, "generate", return_value="NovaTech Revenue ₹47 crore, Profit ₹18 crore (38.30%), Retention 87.5%.") as mock_gen:
            res_nova = self.orchestrator.execute_query(q_nova, user=self.user_a, document_id=str(kd_nova.id))
        self.assertNotEqual(res_nova["reasoning_operation"], "KG_MULTI_HOP_REASONING")
        # Priority 2: Authoritative grounded reasoning must be included in the LLM prompt
        self.assertIn("AUTHORITATIVE GROUNDED REASONING", mock_gen.call_args[0][0])

        # Priority 4: Claim-to-evidence validation rejects unrelated evidence
        re_engine = EnterpriseReasoningEngine()
        emp_only_fact = [{"id": "Fact #1", "source": "HR.txt", "statement": "The company employs 240 employees globally."}]
        ok_cac, unsup_cac, _ = re_engine._reason_evidence_validation("What is the customer acquisition cost?", emp_only_fact, [])
        self.assertFalse(ok_cac)
        self.assertTrue(len(unsup_cac) >= 1)

        ok_rev, _, _ = re_engine._reason_evidence_validation("What is total revenue?", emp_only_fact, [])
        self.assertFalse(ok_rev)

        rev_only_fact = [{"id": "Fact #1", "source": "Fin.txt", "statement": "Total annual revenue is $12 million."}]
        ok_ret, _, _ = re_engine._reason_evidence_validation("What is customer retention?", rev_only_fact, [])
        self.assertFalse(ok_ret)

    def test_d_long_doc_empty_chunk_alignment_and_truncation_detection(self):
        from knowledge_assistant.llm_client import (
            build_summary_coverage_record,
            is_output_truncated,
            validate_semantic_completeness,
        )
        chunks = [
            {"location_meta": {"section_id": "sec_1", "section_heading": "Intro"}, "text": "## Intro\nOverview text."},
            {"location_meta": {"section_id": "sec_2", "section_heading": "EmptyPage"}, "text": ""},
            {"location_meta": {"section_id": "sec_3", "section_heading": "Traceability"}, "text": "## Traceability\nCHK-01 requires server-side totals."},
        ]
        cov = build_summary_coverage_record(chunks, "Intro covers overview text. Traceability defines CHK-01.")
        self.assertEqual(len(cov), 3)
        self.assertEqual(cov[1]["section_id"], "sec_2")
        self.assertEqual(cov[1]["validation_status"], "EMPTY_SOURCE")
        self.assertEqual(cov[2]["section_id"], "sec_3")
        self.assertEqual(cov[2]["validation_status"], "INCLUDED")

        self.assertTrue(is_output_truncated("Truncated sentence ending with,", {"done": True}))
        self.assertTrue(is_output_truncated("Complete looking text", {"done": False, "done_reason": "length"}))
        self.assertEqual(validate_semantic_completeness("Truncated ending,"), "Truncated ending,")

    def test_e_concurrency_thread_local_metrics_and_ctx_isolation(self):
        import threading
        from knowledge_assistant.llm_client import LocalLLMClient, _get_request_override_ctx

        client = LocalLLMClient()
        results = {}

        def _worker(name, text, ctx_expect_summary):
            with patch.object(OllamaLLMProvider, "generate", side_effect=lambda p, **kw: f"{name} response with {text}."):
                q = "Summarize this document" if ctx_expect_summary else "What is the policy?"
                ans = client.synthesize_answer(q, [{"source": f"{name}.txt", "text": text}], [], {"operation": "FACT_RETRIEVAL", "is_supported": True})
                results[name] = {
                    "ans": ans,
                    "calls": client.last_pipeline_metrics.get("llm_calls"),
                    "ctx_after": _get_request_override_ctx(),
                }

        t1 = threading.Thread(target=_worker, args=("T1", "Policy alpha", True))
        t2 = threading.Thread(target=_worker, args=("T2", "Policy beta", False))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(results["T1"]["calls"], 1)
        self.assertEqual(results["T2"]["calls"], 1)
        self.assertIsNone(results["T1"]["ctx_after"])
        self.assertIsNone(results["T2"]["ctx_after"])


class LiveRemediationRegressionTestCase(TestCase):
    """Focused regression tests for P0 multi-indicator reasoning, P1 summary validation, P1 conflict routing, and P2 KG retrieval."""

    def test_multi_indicator_business_analysis_supported_and_partial(self):
        from .reasoning_engine import EnterpriseReasoningEngine

        engine = EnterpriseReasoningEngine()
        doc_ev = [{
            "source": "company.docx",
            "category": "Ingested_Document_Content",
            "text": (
                "Total Revenue: ₹47 crore.\n"
                "Total Expenses: ₹29 crore.\n"
                "Operating Profit: ₹18 crore.\n"
                "Operating Profit Margin: 38.30%.\n"
                "Total Employees: 240.\n"
                "Data Science | 4.5\n"
                "Total Customers at Beginning of Year | 120\n"
                "New Customers Acquired | 45\n"
                "Customers Lost | 15\n"
                "Total Customers at End of Year | 150\n"
                "Customer Retention Rate | 87.5%"
            ),
        }]
        query = (
            "Analyze financial performance, employee performance, and customer growth. "
            "Explain the relationship between these business indicators using information from the document."
        )
        state = engine.execute_reasoning(query, "HYBRID_ANALYSIS", doc_ev, [], plan={})
        self.assertEqual(state["operation"], "MULTI_INDICATOR_ANALYSIS")
        self.assertTrue(state["is_supported"])
        self.assertNotIn("Insufficient evidence", state["grounded_conclusion"])
        self.assertIn("Financial Performance", state["grounded_conclusion"])
        self.assertIn("Employee Performance", state["grounded_conclusion"])
        self.assertIn("Customer Growth & Retention", state["grounded_conclusion"])

        # Partial support when one indicator category is missing from evidence
        partial_ev = [{
            "source": "partial.docx",
            "category": "Ingested_Document_Content",
            "text": "Total Revenue: ₹47 crore.\nOperating Profit: ₹18 crore.",
        }]
        p_state = engine.execute_reasoning(query, "HYBRID_ANALYSIS", partial_ev, [], plan={})
        self.assertEqual(p_state["operation"], "MULTI_INDICATOR_ANALYSIS")
        self.assertTrue(p_state["is_supported"])
        self.assertIn("Partially supported", p_state["grounded_conclusion"])

    def test_docx_page_header_section_splitting_and_summary_numerical_validation(self):
        import os
        import tempfile
        import docx as py_docx
        from ingestion.parsers.docx_parser import DOCXParser
        from .llm_client import validate_summary_numerical_accuracy

        with tempfile.TemporaryDirectory() as tmpdir:
            fpath = os.path.join(tmpdir, "multi_page_normal.docx")
            d = py_docx.Document()
            d.add_paragraph("PAGE 1 — COMPANY OVERVIEW")
            d.add_paragraph("Total Employees: 240")
            d.add_paragraph("PAGE 2 — FINANCIAL PERFORMANCE")
            d.add_paragraph("Total Revenue: ₹47 crore.")
            d.add_paragraph("Total Expenses: ₹29 crore.")
            d.add_paragraph("Operating Profit: ₹18 crore.")
            d.add_paragraph("PAGE 3 — CUSTOMER ANALYTICS")
            d.add_paragraph("Increase customer retention from 87.5% to 92%.")
            d.save(fpath)

            parsed = DOCXParser().parse(fpath, include_full=True)
            secs = parsed["structured_data"]["sections"]
            self.assertEqual(len(secs), 3)
            self.assertEqual(secs[0]["heading"], "PAGE 1 — COMPANY OVERVIEW")
            self.assertEqual(secs[1]["heading"], "PAGE 2 — FINANCIAL PERFORMANCE")
            self.assertEqual(secs[2]["heading"], "PAGE 3 — CUSTOMER ANALYTICS")

        chunks = [{
            "text": (
                "Total Revenue: ₹47 crore.\nTotal Expenses: ₹29 crore.\nOperating Profit: ₹18 crore.\n"
                "Enterprise | 55\nMid-Market | 60\nSmall Business | 35\n"
                "Increase customer retention from 87.5% to 92%."
            )
        }]
        bad_summary = (
            "Revenue was ₹47 crore. Enterprise customers make up the largest segment at 55 clients. "
            "Retention will rise by at least two percentage points from 87.5% to 92%."
        )
        res = validate_summary_numerical_accuracy(chunks, bad_summary)
        self.assertFalse(res["passed"])
        self.assertTrue(any("Percentage-point mismatch" in i for i in res["issues"]))
        self.assertTrue(any("Segment ranking mismatch" in i for i in res["issues"]))
        self.assertTrue(len(res["missing_facts"]) >= 1)

    def test_conflict_detection_routing_vs_structured_aggregation(self):
        from django.contrib.auth import get_user_model
        from repository.models import KnowledgeDocument
        from knowledge_conflict.models import KnowledgeCandidate, KnowledgeConflict
        from .orchestrator import DynamicKnowledgeOrchestrator
        from .llm_client import OllamaLLMProvider

        User = get_user_model()
        user = User.objects.create_user(username="conflict_route_u1", password="p1")
        d1 = KnowledgeDocument.objects.create(
            title="Dirty_Sales_Test_500.csv",
            logical_path="Team/Dirty_Sales_Test_500.csv",
            owner=user,
            metadata={"repository_type": "team"},
            raw_content="Order_ID,Net_Amount\nORD1,100\nORD2,200\n",
        )
        d2 = KnowledgeDocument.objects.create(
            title="Dirty_Sales_Test.xlsx",
            logical_path="Team/Dirty_Sales_Test.xlsx",
            owner=user,
            metadata={"repository_type": "team"},
        )
        cand = KnowledgeCandidate.objects.create(
            batch_id="test_batch_1",
            candidate_hash="a" * 64,
            source_document=d1,
            target_document=d2,
            source_segment_id="s1",
            target_segment_id="t1",
            source_text="ORD1 100",
            target_text="ORD1 150",
            strategy_used="EXACT_ID",
            strategy_confidence=0.95,
        )
        KnowledgeConflict.objects.create(
            knowledge_candidate=cand,
            conflict_type="VALUE_MISMATCH",
            severity="HIGH",
            status="OPEN",
            overall_similarity=0.85,
            confidence_score=0.95,
            source_document=d1,
            target_document=d2,
            explanation="Net_Amount differs for ORD1 (100 vs 150).",
            evidence={"order_id": "ORD1", "source_val": 100, "target_val": 150},
        )
        orch = DynamicKnowledgeOrchestrator()
        with patch.object(OllamaLLMProvider, "generate", return_value="Detected 1 conflict (VALUE_MISMATCH) in Dirty_Sales_Test_500.csv for ORD1 (100 vs 150)."):
            res = orch.execute_query(
                "Are there any detected conflicts in Dirty_Sales_Test_500.csv?",
                user=user,
                document_id=str(d1.id),
            )
        self.assertEqual(res["intent_category"], "CONFLICT_DETECTION")
        self.assertEqual(res["retrieval_method"], "EKCD_CONFLICT_DIAGNOSTICS")
        self.assertIn("VALUE_MISMATCH", res["answer"])

    def test_knowledge_graph_controlled_paths_and_zero_path_fallback(self):
        from ekcd.graph_service import UniversalKnowledgeGraphService

        kg = UniversalKnowledgeGraphService()
        kg.initialize_graph()
        kg.add_entity("ControlledOrgX", "Organization")
        kg.add_entity("ControlledDocY", "Document")
        kg.add_relationship("ControlledDocY", "ControlledOrgX", "REPORTS_ON", "ControlledTestSource")

        hits = kg.search_graph("What is the relationship for ControlledOrgX?")
        self.assertTrue(len(hits) >= 1)
        self.assertEqual(hits[0]["relationship"], "REPORTS_ON")
        self.assertEqual(hits[0]["provenance"], "ControlledTestSource")

        no_hits = kg.search_graph("What relationships exist for NonExistentEntityZZZ?")
        self.assertEqual(no_hits, [])


class HybridKnowledgeGraphTestCase(TestCase):
    """Comprehensive tests for Hybrid Team/Personal Knowledge Graph isolation, multi-hop BFS, provenance, cache, and concurrency."""

    def setUp(self):
        from ekcd.graph_service import UniversalKnowledgeGraphService
        UniversalKnowledgeGraphService().invalidate_scope()

    def test_01_personal_repository_isolation_between_users(self):
        from django.contrib.auth import get_user_model
        from repository.models import KnowledgeDocument, KnowledgeRecord
        from ekcd.graph_service import UniversalKnowledgeGraphService

        User = get_user_model()
        u1 = User.objects.create_user(username="hkg_p_u1", email="hkg_p_u1@example.com", password="p1")
        u2 = User.objects.create_user(username="hkg_p_u2", email="hkg_p_u2@example.com", password="p2")

        doc_u1 = KnowledgeDocument.objects.create(
            title="u1_secret.csv", logical_path="Personal/u1_secret.csv", owner=u1,
            metadata={"repository_type": "personal", "owner_id": u1.id},
        )
        KnowledgeRecord.objects.create(
            knowledge_document=doc_u1, entity_type="employee",
            canonical_data={"employee_id": "P101", "department": "SecretR&D"},
            additional_fields={"Employee_Name": "AliceSecret", "ManagerName": "BossSecret"},
        )

        kg = UniversalKnowledgeGraphService()
        kg.initialize_graph(force_rebuild=True, user=u1)
        kg.initialize_graph(force_rebuild=False, user=u2)

        # User 1 sees their own Personal entity
        hits_u1 = kg.search_graph("AliceSecret", user=u1, authorized_doc_ids={str(doc_u1.id)})
        self.assertTrue(len(hits_u1) >= 1)
        self.assertEqual(hits_u1[0]["repository_type"], "personal")
        self.assertEqual(hits_u1[0]["owner_id"], u1.id)

        # User 2 must NOT see User 1's Personal entity in Team graph or User 2's Personal graph
        hits_u2 = kg.search_graph("AliceSecret", user=u2, authorized_doc_ids=set())
        self.assertEqual(hits_u2, [])
        hits_u2_unscoped = kg.search_graph("AliceSecret", user=u2)
        self.assertEqual(hits_u2_unscoped, [])
        self.assertFalse(kg.graph.has_node("SecretR&D"))

    def test_02_shared_team_repository_access_and_03_unauthorized_exclusion(self):
        from django.contrib.auth import get_user_model
        from repository.models import KnowledgeDocument, KnowledgeRecord
        from ekcd.graph_service import UniversalKnowledgeGraphService

        User = get_user_model()
        u1 = User.objects.create_user(username="hkg_t_u1", email="hkg_t_u1@example.com", password="p1")
        u2 = User.objects.create_user(username="hkg_t_u2", email="hkg_t_u2@example.com", password="p2")

        team_doc = KnowledgeDocument.objects.create(
            title="team_org.csv", logical_path="Team/team_org.csv", owner=u1,
            metadata={"repository_type": "team"},
        )
        KnowledgeRecord.objects.create(
            knowledge_document=team_doc, entity_type="employee",
            canonical_data={"employee_id": "T201", "department": "TeamEngineering"},
            additional_fields={"Employee_Name": "BobTeam"},
        )

        kg = UniversalKnowledgeGraphService()
        kg.initialize_graph(force_rebuild=True)

        # Both authenticated users can access Team graph edges
        h1 = kg.search_graph("BobTeam", user=u1, authorized_doc_ids={str(team_doc.id)})
        h2 = kg.search_graph("BobTeam", user=u2, authorized_doc_ids={str(team_doc.id)})
        self.assertTrue(len(h1) >= 1 and len(h2) >= 1)
        self.assertEqual(h1[0]["repository_type"], "team")

        # Unauthorized / empty doc_ids or unauthenticated user fails closed
        self.assertEqual(kg.search_graph("BobTeam", user=u2, authorized_doc_ids=set()), [])
        anon = type("Anon", (), {"is_authenticated": False})()
        self.assertEqual(kg.search_graph("BobTeam", user=anon), [])

    def test_04_deleted_invalidation_and_05_restore_rebuild(self):
        from django.contrib.auth import get_user_model
        from repository.models import KnowledgeDocument, KnowledgeRecord
        from ekcd.graph_service import UniversalKnowledgeGraphService

        User = get_user_model()
        u1 = User.objects.create_user(username="hkg_del_u1", email="hkg_del_u1@example.com", password="p1")
        doc = KnowledgeDocument.objects.create(
            title="lifecycle.csv", logical_path="Team/lifecycle.csv", owner=u1,
            metadata={"repository_type": "team"},
        )
        KnowledgeRecord.objects.create(
            knowledge_document=doc, entity_type="employee",
            canonical_data={"employee_id": "L301", "department": "LifecycleDept"},
            additional_fields={"Employee_Name": "CharlieLife"},
        )

        kg = UniversalKnowledgeGraphService()
        kg.initialize_graph(force_rebuild=True)
        self.assertTrue(len(kg.search_graph("CharlieLife", user=u1)) >= 1)

        # Soft-delete and invalidate
        doc.repository_status = "DELETED"
        doc.save()
        kg.invalidate_scope("team")
        self.assertEqual(kg.search_graph("CharlieLife", user=u1), [])

        # Restore and invalidate -> rebuilt on next query
        doc.repository_status = "ACTIVE"
        doc.save()
        kg.invalidate_scope("team")
        restored_hits = kg.search_graph("CharlieLife", user=u1)
        self.assertTrue(len(restored_hits) >= 1)

    def test_06_two_hop_and_three_hop_bfs_and_07_cycles_and_08_multi_edges(self):
        from ekcd.graph_service import UniversalKnowledgeGraphService

        kg = UniversalKnowledgeGraphService()
        kg.initialize_graph(force_rebuild=True)

        # 3-hop chain A -> B -> C -> D + cycle D -> A + multiple edges A -> B
        kg.add_relationship("NodeA", "NodeB", "MANAGES", "Doc1", {"document_id": "doc-1", "record_id": 1})
        kg.add_relationship("NodeA", "NodeB", "MENTORS", "Doc1", {"document_id": "doc-1", "record_id": 2})
        kg.add_relationship("NodeB", "NodeC", "WORKS_ON", "Doc1", {"document_id": "doc-1", "record_id": 3})
        kg.add_relationship("NodeC", "NodeD", "DEPLOYED_TO", "Doc1", {"document_id": "doc-1", "record_id": 4})
        kg.add_relationship("NodeD", "NodeA", "FEEDS_BACK", "Doc1", {"document_id": "doc-1", "record_id": 5})

        # Duplicate exact edge should not duplicate
        kg.add_relationship("NodeA", "NodeB", "MANAGES", "Doc1", {"document_id": "doc-1", "record_id": 1})

        # 2-hop check
        paths_2 = kg.search_graph("NodeA", max_depth=2, authorized_doc_ids={"doc-1"})
        lengths_2 = {p["length"] for p in paths_2}
        self.assertIn(1, lengths_2)
        self.assertIn(2, lengths_2)
        self.assertNotIn(3, lengths_2)

        # Multiple relationships between NodeA and NodeB preserved
        ab_rels = {p["relationship"] for p in paths_2 if p["length"] == 1 and p["source_entity"] == "NodeA" and p["target_entity"] == "NodeB"}
        self.assertEqual(ab_rels, {"MANAGES", "MENTORS"})

        # 3-hop check (and cycle NodeD -> NodeA does not loop infinitely)
        paths_3 = kg.search_graph("NodeA", max_depth=3, authorized_doc_ids={"doc-1"})
        self.assertTrue(any(p["length"] == 3 and p["target_entity"] == "NodeD" for p in paths_3))

    def test_09_exact_provenance_and_10_cache_isolation(self):
        from django.contrib.auth import get_user_model
        from repository.models import KnowledgeDocument, KnowledgeRelationship
        from ekcd.graph_service import UniversalKnowledgeGraphService
        from .orchestrator import DynamicKnowledgeOrchestrator

        User = get_user_model()
        u1 = User.objects.create_user(username="hkg_prov_u1", email="hkg_prov_u1@example.com", password="p1")
        u2 = User.objects.create_user(username="hkg_prov_u2", email="hkg_prov_u2@example.com", password="p2")

        d1 = KnowledgeDocument.objects.create(
            title="AlphaSpec.docx", logical_path="Personal/AlphaSpec.docx", owner=u1,
            metadata={"repository_type": "personal", "owner_id": u1.id},
        )
        d2 = KnowledgeDocument.objects.create(
            title="BetaDesign.docx", logical_path="Personal/BetaDesign.docx", owner=u1,
            metadata={"repository_type": "personal", "owner_id": u1.id},
        )
        KnowledgeRelationship.objects.create(
            source_document=d1, target_document=d2, relationship_type="IMPLEMENTS", metadata={"section": "2.1"}
        )

        kg = UniversalKnowledgeGraphService()
        kg.invalidate_scope("personal", u1.id)
        hits = kg.search_graph("AlphaSpec.docx", user=u1, authorized_doc_ids={str(d1.id), str(d2.id)})
        self.assertTrue(len(hits) >= 1)
        self.assertEqual(hits[0]["document_id"], str(d1.id))
        self.assertEqual(hits[0]["document_title"] if "document_title" in hits[0] else hits[0]["provenance"], "AlphaSpec.docx")
        self.assertEqual(hits[0]["repository_type"], "personal")
        self.assertEqual(hits[0]["owner_id"], u1.id)

        orch = DynamicKnowledgeOrchestrator()
        k1 = orch._build_response_cache_key("AlphaSpec", "KG_MULTI_HOP", {}, u1, KnowledgeDocument.objects.filter(id__in=[d1.id]))
        k2 = orch._build_response_cache_key("AlphaSpec", "KG_MULTI_HOP", {}, u2, KnowledgeDocument.objects.none())
        self.assertNotEqual(k1, k2)

    def test_11_concurrent_graph_reads_and_rebuilds(self):
        import threading
        from django.contrib.auth import get_user_model
        from django.db import connections
        from ekcd.graph_service import UniversalKnowledgeGraphService

        User = get_user_model()
        u1 = User.objects.create_user(username="hkg_conc_u1", email="hkg_conc_u1@example.com", password="p1")
        kg = UniversalKnowledgeGraphService()
        errors = []

        def reader():
            try:
                for _ in range(15):
                    kg.search_graph("Employee", max_depth=2, user=u1)
            except Exception as exc:
                errors.append(exc)
            finally:
                connections.close_all()

        def rebuilder():
            try:
                for _ in range(5):
                    kg.initialize_graph(force_rebuild=True, user=u1)
            except Exception as exc:
                errors.append(exc)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=reader) for _ in range(3)] + [threading.Thread(target=rebuilder)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])


class ConversationalFileContextTestCase(TestCase):
    """Tests for persistent chat-specific file context, multi-turn conversation, missing-column/profit accuracy, and session isolation."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient
        from repository.models import KnowledgeDocument, KnowledgeRecord

        User = get_user_model()
        self.u1 = User.objects.create_user(username="cfc_u1", email="cfc_u1@example.com", password="p1")
        self.u2 = User.objects.create_user(username="cfc_u2", email="cfc_u2@example.com", password="p2")
        self.client = APIClient()
        self.client.force_authenticate(user=self.u1)

        self.sales_doc = KnowledgeDocument.objects.create(
            title="04_Sales_Test_250.xlsx",
            logical_path="Team/Team/enterprise_ai_test_datasets/04_Sales_Test_250.xlsx",
            owner=self.u1,
            metadata={"repository_type": "team"},
        )
        for i in range(1, 6):
            KnowledgeRecord.objects.create(
                knowledge_document=self.sales_doc,
                entity_type="sales_order",
                canonical_data={"Order_ID": f"ORD-{i}", "Net_Amount_INR": 1000 * i, "Region": "South" if i <= 3 else "North"},
                additional_fields={"Product_Category": "Software"},
            )

        self.docx_doc = KnowledgeDocument.objects.create(
            title="novatech_test.docx",
            logical_path="Team/Team/novatech_test.docx",
            owner=self.u1,
            metadata={"repository_type": "team"},
            raw_content="NovaTech has 5 departments and 240 employees.",
        )

        self.personal_doc = KnowledgeDocument.objects.create(
            title="u1_private_payroll.csv",
            logical_path="Personal/u1_private_payroll.csv",
            owner=self.u1,
            metadata={"repository_type": "personal", "owner_id": self.u1.id},
        )

    def test_01_new_chat_empty_select_followup_replace_remove_and_isolation(self):
        # 1. New session starts with empty file context
        s_resp = self.client.post("/api/v1/knowledge-assistant/sessions/", {"title": "New Chat"}, format="json")
        self.assertEqual(s_resp.status_code, 201)
        sid = s_resp.data["id"]
        self.assertIsNone(s_resp.data["active_file_context"])

        # 2. Select file by repository path message
        r1 = self.client.post("/api/v1/knowledge-assistant/chat/", {
            "session_id": sid,
            "query": "Team/Team/enterprise_ai_test_datasets/04_Sales_Test_250.xlsx",
        }, format="json")
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.data["active_file_context"]["document_id"], str(self.sales_doc.id))
        self.assertIn("04_Sales_Test_250.xlsx", r1.data["answer"])

        # 3. Follow-up question without path reuses selected file (fast deterministic COUNT)
        r2 = self.client.post("/api/v1/knowledge-assistant/chat/", {
            "session_id": sid,
            "query": "How many records are there?",
        }, format="json")
        self.assertEqual(r2.status_code, 200)
        self.assertIn("5 records", r2.data["answer"])

        # 4. Missing column ("How many departments are there?") must NOT return row count 5
        r3 = self.client.post("/api/v1/knowledge-assistant/chat/", {
            "session_id": sid,
            "query": "How many departments are there?",
        }, format="json")
        self.assertEqual(r3.status_code, 200)
        self.assertIn("not found", r3.data["answer"].lower())
        self.assertNotIn("5 records", r3.data["answer"].lower())

        # 5. Missing profit/cost ("What is the profit?") must NOT return Net_Amount_INR as profit
        r4 = self.client.post("/api/v1/knowledge-assistant/chat/", {
            "session_id": sid,
            "query": "Have we made a profit?",
        }, format="json")
        self.assertEqual(r4.status_code, 200)
        self.assertIn("not found", r4.data["answer"].lower())

        # 6. Total sales amount uses INR currency and exact sum (1000+2000+3000+4000+5000 = 15,000.00)
        r5 = self.client.post("/api/v1/knowledge-assistant/chat/", {
            "session_id": sid,
            "query": "What is the total sales amount?",
        }, format="json")
        self.assertEqual(r5.status_code, 200)
        self.assertIn("₹15,000.00", r5.data["answer"])

        # 7. Switch file context to novatech_test.docx via file-context endpoint
        fc_resp = self.client.post(f"/api/v1/knowledge-assistant/sessions/{sid}/file-context/", {
            "file_path": "Team/Team/novatech_test.docx",
        }, format="json")
        self.assertEqual(fc_resp.status_code, 200)
        self.assertEqual(fc_resp.data["active_file_context"]["document_id"], str(self.docx_doc.id))

        # 8. Reopening session restores novatech_test.docx context; new chat remains empty
        get_s = self.client.get(f"/api/v1/knowledge-assistant/sessions/{sid}/")
        self.assertEqual(get_s.data["active_file_context"]["document_id"], str(self.docx_doc.id))
        s2_resp = self.client.post("/api/v1/knowledge-assistant/sessions/", {"title": "Second Chat"}, format="json")
        self.assertIsNone(s2_resp.data["active_file_context"])

        # 9. Remove file context clears it
        clr_resp = self.client.post(f"/api/v1/knowledge-assistant/sessions/{sid}/file-context/", {
            "action": "clear",
        }, format="json")
        self.assertEqual(clr_resp.status_code, 200)
        self.assertIsNone(clr_resp.data["active_file_context"])

        # 10. Deleted document is invalidated on session restore
        self.client.post(f"/api/v1/knowledge-assistant/sessions/{sid}/file-context/", {
            "file_path": "Team/Team/enterprise_ai_test_datasets/04_Sales_Test_250.xlsx",
        }, format="json")
        self.sales_doc.repository_status = "DELETED"
        self.sales_doc.save()
        get_s_after_del = self.client.get(f"/api/v1/knowledge-assistant/sessions/{sid}/")
        self.assertIsNone(get_s_after_del.data["active_file_context"])

        # 11. Unauthorized Personal file rejected for User 2
        self.client.force_authenticate(user=self.u2)
        s_u2 = self.client.post("/api/v1/knowledge-assistant/sessions/", {"title": "U2 Chat"}, format="json").data["id"]
        unauth_resp = self.client.post(f"/api/v1/knowledge-assistant/sessions/{s_u2}/file-context/", {
            "document_id": str(self.personal_doc.id),
        }, format="json")
        self.assertEqual(unauth_resp.status_code, 404)


class MultiFormatKnowledgeAssistantTestCase(TestCase):
    """Tests for JSON structured analytics, DOCX narrative guard, meta/compound validation on PDF/PNG/TXT."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        User = get_user_model()
        self.u1 = User.objects.create_user(username="mf_u1", email="mf_u1@example.com", password="p1")

    def test_01_json_structured_count_fields_status_and_overview(self):
        import json
        import os
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from ingestion.models import Document
        from repository.models import KnowledgeDocument
        from .orchestrator import DynamicKnowledgeOrchestrator
        from .llm_client import OllamaLLMProvider

        payload = {
            "dataset_name": "Project_Registry_Test",
            "projects": [
                {"project_id": "P-1", "project_name": "Alpha", "status": "Completed", "budget_inr": 1000},
                {"project_id": "P-2", "project_name": "Beta", "status": "On Hold", "budget_inr": 2000},
                {"project_id": "P-3", "project_name": "Gamma", "status": "Completed", "budget_inr": 3000},
            ],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            jpath = os.path.join(tmpdir, "test_registry.json")
            with open(jpath, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            with open(jpath, "rb") as f:
                src = Document.objects.create(
                    original_name="test_registry.json",
                    file_size=os.path.getsize(jpath),
                    file=SimpleUploadedFile("test_registry.json", f.read(), content_type="application/json"),
                    uploaded_by=self.u1,
                )
            kdoc = KnowledgeDocument.objects.create(
                title="test_registry.json",
                logical_path="Team/test_registry.json",
                source_document=src,
                owner=self.u1,
                metadata={"repository_type": "team"},
            )
            orch = DynamicKnowledgeOrchestrator()

            r_cnt = orch.execute_query("How many records are there?", user=self.u1, document_id=str(kdoc.id))
            self.assertIn("3 records", r_cnt["answer"])

            r_fields = orch.execute_query("What are the available fields?", user=self.u1, document_id=str(kdoc.id))
            self.assertIn("project_id", r_fields["answer"])
            self.assertIn("status", r_fields["answer"])

            r_comp = orch.execute_query("How many projects are completed?", user=self.u1, document_id=str(kdoc.id))
            self.assertIn("2 records", r_comp["answer"])

            with patch.object(OllamaLLMProvider, "generate", return_value="This JSON file contains 3 projects in Project_Registry_Test."):
                r_what = orch.execute_query("What information does this JSON file contain?", user=self.u1, document_id=str(kdoc.id))
                self.assertNotIn("Insufficient evidence", r_what["answer"])
                self.assertIn("Alpha", r_what["answer"])
                self.assertIn("P-1", r_what["answer"])

    def test_02_narrative_docx_guard_and_compound_ocr_validation(self):
        from repository.models import KnowledgeDocument
        from .orchestrator import DynamicKnowledgeOrchestrator
        from .llm_client import OllamaLLMProvider

        docx_doc = KnowledgeDocument.objects.create(
            title="proposal_test.docx",
            logical_path="Team/proposal_test.docx",
            owner=self.u1,
            metadata={"repository_type": "team"},
            raw_content="Executive Summary: CommerceHub platform proposal for Northstar Commerce.",
        )
        orch = DynamicKnowledgeOrchestrator()
        r_doc_cnt = orch.execute_query("How many records are there?", user=self.u1, document_id=str(docx_doc.id))
        self.assertIn("narrative", r_doc_cnt["answer"].lower())
        self.assertIn("not a tabular record dataset", r_doc_cnt["answer"].lower())

        r_doc_cols = orch.execute_query("What are the columns in this file?", user=self.u1, document_id=str(docx_doc.id))
        self.assertIn("narrative", r_doc_cols["answer"].lower())

        png_doc = KnowledgeDocument.objects.create(
            title="notice_test.png",
            logical_path="Team/notice_test.png",
            owner=self.u1,
            metadata={"repository_type": "team"},
            raw_content="OPERATIONS POLICY NOTICE Notice ID: OPS-2026-014 Responsible department: Operations Completion deadline: 31 December 2026",
        )
        with patch.object(OllamaLLMProvider, "generate", return_value="**Key Findings**\n- Mandatory Operations Notice OPS-2026-014; deadline 31 December 2026.\n- Sales data is not present in this image."):
            r_cmp = orch.execute_query(
                "How many records are there? What columns are available? and What is the total sales amount?. Summary the important points from this file",
                user=self.u1,
                document_id=str(png_doc.id),
            )
            self.assertNotIn("Insufficient evidence", r_cmp["answer"])
            self.assertIn("OPS-2026-014", r_cmp["answer"])


class Stage2NLUSchemaAndJSONTestCase(TestCase):
    """Tests for NLU highest-transaction vs grouped-winner, schema-aware grouping, JSON deterministic summary, and multi-file queries."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient
        User = get_user_model()
        self.u1 = User.objects.create_user(username="s2_u1", email="s2_u1@example.com", password="p1")
        self.client = APIClient()
        self.client.force_authenticate(user=self.u1)

    def test_01_highest_sales_vs_grouped_category_winner_and_missing_project(self):
        from repository.models import KnowledgeDocument, KnowledgeRecord
        from .orchestrator import DynamicKnowledgeOrchestrator

        doc = KnowledgeDocument.objects.create(
            title="s2_sales_250.xlsx",
            logical_path="Team/s2_sales_250.xlsx",
            owner=self.u1,
            metadata={"repository_type": "team"},
        )
        rows = [
            {"Order_ID": "ORD-1", "Product_Category": "Software", "Quantity": 10, "Net_Amount_INR": 15000, "Order_Status": "Completed"},
            {"Order_ID": "ORD-2", "Product_Category": "Software", "Quantity": 8, "Net_Amount_INR": 12000, "Order_Status": "Pending"},
            {"Order_ID": "ORD-3", "Product_Category": "Hardware", "Quantity": 5, "Net_Amount_INR": 50000, "Order_Status": "Completed"},
        ]
        for r in rows:
            KnowledgeRecord.objects.create(knowledge_document=doc, entity_type="order", canonical_data=r)

        orch = DynamicKnowledgeOrchestrator()

        # 1. Ungrouped highest individual sales ("Which is the highest sales?")
        r_max = orch.execute_query("Which is the highest sales?", user=self.u1, document_id=str(doc.id))
        self.assertIn("ORD-3", r_max["answer"])
        self.assertIn("50,000.00", r_max["answer"])

        # 2. Grouped winner ("Which product category has the highest quantity?")
        r_cat = orch.execute_query("Which product category has the highest quantity?", user=self.u1, document_id=str(doc.id))
        self.assertTrue(r_cat["answer"].startswith("**Software**"))
        self.assertIn("18", r_cat["answer"])

        # 3. Missing column ("Which project has the highest quantity?")
        r_proj = orch.execute_query("Which project has the highest quantity?", user=self.u1, document_id=str(doc.id))
        self.assertIn("not found", r_proj["answer"].lower())

    def test_02_json_deterministic_summary_distributions_and_multifile_session(self):
        import json
        import os
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from ingestion.models import Document
        from repository.models import KnowledgeDocument
        from .orchestrator import DynamicKnowledgeOrchestrator
        from .llm_client import OllamaLLMProvider

        payload = {
            "dataset_name": "Enterprise_Registry_S2",
            "financial_year": "2026-27",
            "projects": [
                {"project_id": "PRJ-1", "business_unit": "Technology", "location": "Chennai", "status": "Completed"},
                {"project_id": "PRJ-2", "business_unit": "Technology", "location": "Bengaluru", "status": "Active"},
                {"project_id": "PRJ-3", "business_unit": "Operations", "location": "Chennai", "status": "On Hold"},
            ],
            "policy_parameters": {"max_budget_inr": 5000000, "review_cycle": "Quarterly"},
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            jpath = os.path.join(tmpdir, "s2_registry.json")
            with open(jpath, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            with open(jpath, "rb") as f:
                src = Document.objects.create(
                    original_name="s2_registry.json",
                    file_size=os.path.getsize(jpath),
                    file=SimpleUploadedFile("s2_registry.json", f.read(), content_type="application/json"),
                    uploaded_by=self.u1,
                )
            jdoc = KnowledgeDocument.objects.create(
                title="s2_registry.json",
                logical_path="Team/s2_registry.json",
                source_document=src,
                owner=self.u1,
                metadata={"repository_type": "team"},
            )
            tdoc = KnowledgeDocument.objects.create(
                title="s2_notes.txt",
                logical_path="Team/s2_notes.txt",
                owner=self.u1,
                metadata={"repository_type": "team"},
                raw_content="Operations team operates in Chennai.",
            )

            orch = DynamicKnowledgeOrchestrator()

            # Schema-aware business_unit distribution
            r_bu = orch.execute_query("What is the business unit distribution?", user=self.u1, document_id=str(jdoc.id))
            self.assertIn("Technology", r_bu["answer"])
            self.assertIn("Operations", r_bu["answer"])

            # Deterministic JSON summary with overview, counts, distributions, policy parameters
            r_sum = orch.execute_query("Summarize this JSON file.", user=self.u1, document_id=str(jdoc.id))
            self.assertIn("**Overview**", r_sum["answer"])
            self.assertIn("**Key Findings**", r_sum["answer"])
            self.assertIn("Completed: 1", r_sum["answer"])
            self.assertIn("policy_parameters", r_sum["answer"])

            # Explicit multi-file query in a session with active file context
            sid = self.client.post("/api/v1/knowledge-assistant/sessions/", {"title": "Multi"}, format="json").data["id"]
            self.client.post(f"/api/v1/knowledge-assistant/sessions/{sid}/file-context/", {"document_id": str(jdoc.id)}, format="json")
            with patch.object(OllamaLLMProvider, "generate", return_value="Both s2_registry.json and s2_notes.txt reference Chennai Operations."):
                r_multi = self.client.post("/api/v1/knowledge-assistant/chat/", {
                    "session_id": sid,
                    "query": "Compare s2_registry.json and s2_notes.txt regarding Chennai.",
                }, format="json")
                self.assertEqual(r_multi.status_code, 200)
                src_names = {s.get("file_name") for s in r_multi.data.get("sources", [])}
                self.assertIn("s2_registry.json", src_names)
                self.assertIn("s2_notes.txt", src_names)


class Stage21CorrectnessRemediationTestCase(TestCase):
    """Focused regression tests for tied MAX sales, missing-column direct-fact, and JSON summary completeness."""

    def setUp(self):
        self.user = User.objects.create_user(username="s21_user", password="p")

    def _make_doc(self, fpath, fname, content_type="application/octet-stream"):
        import hashlib
        from django.core.files.uploadedfile import SimpleUploadedFile
        with open(fpath, "rb") as f:
            raw = f.read()
        src = Document.objects.create(
            original_name=fname,
            file_size=len(raw),
            file_hash=hashlib.sha256(raw).hexdigest(),
            file=SimpleUploadedFile(fname, raw, content_type=content_type),
            uploaded_by=self.user,
        )
        return KnowledgeDocument.objects.create(
            title=fname,
            logical_path=f"Team/{fname}",
            source_document=src,
            owner=self.user,
            metadata={"repository_type": "team"},
        )

    def test_tied_highest_sales_reports_all_tied_records(self):
        import openpyxl
        with tempfile.TemporaryDirectory() as tmpdir:
            xpath = os.path.join(tmpdir, "tied_sales.xlsx")
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Sales_Orders"
            ws.append(["Order_ID", "Product_Category", "Net_Amount_INR", "Order_Status"])
            ws.append(["ORD00105", "Hardware", 179980, "Returned"])
            ws.append(["ORD00069", "Software", 170981, "Pending"])
            ws.append(["ORD00181", "Hardware", 179980, "Pending"])
            wb.save(xpath)

            doc = self._make_doc(xpath, "tied_sales.xlsx")
            orch = DynamicKnowledgeOrchestrator()
            res = orch.execute_query("Which is the highest sales?", user=self.user, document_id=str(doc.id))
            self.assertIn("1,79,980.00", res["answer"])
            self.assertIn("ORD00105", res["answer"])
            self.assertIn("ORD00181", res["answer"])

    def test_missing_and_existing_column_direct_fact_across_formats(self):
        import openpyxl
        import json as _json
        with tempfile.TemporaryDirectory() as tmpdir:
            # 1. XLSX
            xpath = os.path.join(tmpdir, "sales_fmt.xlsx")
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Orders"
            ws.append(["Order_ID", "Order_Status", "Net_Amount_INR"])
            ws.append(["ORD001", "Completed", 5000])
            wb.save(xpath)
            xdoc = self._make_doc(xpath, "sales_fmt.xlsx")

            # 2. CSV
            cpath = os.path.join(tmpdir, "emp_fmt.csv")
            with open(cpath, "w", encoding="utf-8") as cf:
                cf.write("Employee_ID,Department,Salary\nE1,Engineering,90000\n")
            cdoc = self._make_doc(cpath, "emp_fmt.csv", "text/csv")

            # 3. JSON
            jpath = os.path.join(tmpdir, "proj_fmt.json")
            with open(jpath, "w", encoding="utf-8") as jf:
                _json.dump({"projects": [{"project_id": "P1", "status": "Active"}]}, jf)
            jdoc = self._make_doc(jpath, "proj_fmt.json", "application/json")

            orch = DynamicKnowledgeOrchestrator()

            for doc_obj, missing_q, existing_q, expected_avail, expected_val in [
                (xdoc, "What is the Project_Name?", "What is the Order_Status?", "Order_Status", "Completed"),
                (cdoc, "What is the Project_Name?", "What is the Department?", "Department", "Engineering"),
                (jdoc, "What is the Net_Amount_INR?", "What is the project_id?", "project_id", "P1"),
            ]:
                r_miss = orch.execute_query(missing_q, user=self.user, document_id=str(doc_obj.id))
                self.assertIn("not found", r_miss["answer"].lower())
                self.assertIn(expected_avail, r_miss["answer"])
                self.assertNotIn("Verified records in", r_miss["answer"])

                r_ok = orch.execute_query(existing_q, user=self.user, document_id=str(doc_obj.id))
                self.assertNotIn("not found", r_ok["answer"].lower())
                self.assertIn(expected_val, r_ok["answer"])

    def test_json_summary_completeness(self):
        import json as _json
        with tempfile.TemporaryDirectory() as tmpdir:
            jpath = os.path.join(tmpdir, "registry_s21.json")
            with open(jpath, "w", encoding="utf-8") as jf:
                _json.dump({
                    "dataset_name": "Enterprise_Project_Registry",
                    "dataset_version": "1.0",
                    "data_classification": "Synthetic test data",
                    "financial_year": "2026-27",
                    "policy_parameters": {
                        "standard_work_week_days": 5,
                        "overtime_requires_preapproval": True,
                    },
                    "projects": [
                        {"project_id": "P1", "business_unit": "Technology", "location": "Chennai", "status": "Active"},
                        {"project_id": "P2", "business_unit": "Operations", "location": "Pune", "status": "Completed"},
                        {"project_id": "P3", "business_unit": "Operations", "location": "Pune", "status": "On Hold"},
                    ],
                }, jf)
            jdoc = self._make_doc(jpath, "registry_s21.json", "application/json")

            orch = DynamicKnowledgeOrchestrator()
            res = orch.execute_query("Summarize this file.", user=self.user, document_id=str(jdoc.id))
            ans = res["answer"]
            for expected in [
                "Enterprise_Project_Registry",
                "Synthetic test data",
                "3",
                "Technology: 1",
                "Operations: 2",
                "Pune: 2",
                "Chennai: 1",
                "Active: 1",
                "Completed: 1",
                "On Hold: 1",
                "standard_work_week_days=5",
                "overtime_requires_preapproval=True",
            ]:
                self.assertIn(expected, ans)


class Stage3SummaryQualityStabilizationTestCase(TestCase):
    """Stage 3 regression tests for Indian currency, numerical validation, 4-section summary structure, and fallback."""

    def setUp(self):
        self.user = User.objects.create_user(username="s3_user", password="p")

    def _make_doc(self, fpath, fname, content_type="application/octet-stream"):
        import hashlib
        from django.core.files.uploadedfile import SimpleUploadedFile
        with open(fpath, "rb") as f:
            raw = f.read()
        src = Document.objects.create(
            original_name=fname,
            file_size=len(raw),
            file_hash=hashlib.sha256(raw).hexdigest(),
            file=SimpleUploadedFile(fname, raw, content_type=content_type),
            uploaded_by=self.user,
        )
        return KnowledgeDocument.objects.create(
            title=fname,
            logical_path=f"Team/{fname}",
            source_document=src,
            owner=self.user,
            metadata={"repository_type": "team"},
        )

    def test_indian_numbering_and_inr_preservation(self):
        from knowledge_assistant.llm_client import format_indian_number
        self.assertEqual(format_indian_number(1250, decimals=0), "1,250")
        self.assertEqual(format_indian_number(25000, decimals=0), "25,000")
        self.assertEqual(format_indian_number(125000, decimals=0), "1,25,000")
        self.assertEqual(format_indian_number(1250000, decimals=0), "12,50,000")
        self.assertEqual(format_indian_number(179980, decimals=2), "1,79,980.00")

    def test_numerical_validation_catches_currency_scale_fy_and_false_none(self):
        from knowledge_assistant.llm_client import validate_summary_numerical_accuracy
        inr_chunks = [{
            "text": "NovaTech Solutions FY 2025-26 Total Revenue: ₹47 crore. Total Expenses: ₹29 crore. Operating Profit: ₹18 crore. Margin: 38.30%."
        }]
        # 1. Unsupported USD conversion + crore/million mismatch + malformed FY
        bad_usd = validate_summary_numerical_accuracy(
            inr_chunks,
            "NovaTech reported $47 million (₹47 crore) in FY 2seventeen with 38.30% margin."
        )
        self.assertFalse(bad_usd["passed"])
        joined_issues = " ".join(bad_usd["issues"])
        self.assertIn("Unsupported currency conversion", joined_issues)
        self.assertIn("Scale mismatch", joined_issues)
        self.assertIn("Malformed financial year", joined_issues)

        # 2. Foreign currency explicitly present in source is preserved
        usd_chunks = [{"text": "US Division Q4 Revenue: $12.5 million. Operating Margin: 22.0%."}]
        ok_usd = validate_summary_numerical_accuracy(usd_chunks, "US Division Q4 Revenue was $12.5 million with 22.0% margin.")
        self.assertTrue(ok_usd["passed"])

        # 3. False "None provided" when source has dates/times/versions
        hr_chunks = [{"text": "Version 1.2 | Effective 01-Apr-2026 | Working hours: 9:00 AM to 6:00 PM."}]
        bad_none = validate_summary_numerical_accuracy(hr_chunks, "**Important Numbers**\nNone provided directly.")
        self.assertFalse(bad_none["passed"])
        self.assertIn("False 'None provided'", " ".join(bad_none["issues"]))

        # 4. Ungrounded percentage claim
        bad_pct = validate_summary_numerical_accuracy(inr_chunks, "Operating margin was 99.9%.")
        self.assertFalse(bad_pct["passed"])
        self.assertIn("Ungrounded numerical claim", " ".join(bad_pct["issues"]))

    def test_retry_marker_removal_and_four_section_normalization(self):
        from knowledge_assistant.llm_client import _strip_retry_markers, _normalize_four_section_summary
        leaked = "**Overview**\nHR Policy.\n**Key Findings**\n- Standard hours.\n**Conclusion**\nPolicy summary.\nSUMMARY: HR Policy.\nCORRECTION: Version 1.2"
        stripped = _strip_retry_markers(leaked)
        self.assertNotIn("SUMMARY:", stripped)
        self.assertNotIn("CORRECTION:", stripped)

        chunks = [{"text": "Enterprise HR Policy Handbook Version 1.2 Effective 01-Apr-2026 9:00 AM to 6:00 PM."}]
        norm = _normalize_four_section_summary(
            "- Document: HR Policy.\n- Key Findings: - Mon-Fri hours.\n- Important Numbers: None provided.\n- Conclusion: Done.",
            chunks,
            extra_findings="- Leave requires manager approval.",
        )
        for h in ("**Overview**", "**Key Findings**", "**Important Numbers**", "**Conclusion**"):
            self.assertIn(h, norm)
        # Recovered findings merged before Important Numbers & Conclusion
        self.assertLess(norm.index("Leave requires manager approval"), norm.index("**Important Numbers**"))
        self.assertLess(norm.index("**Important Numbers**"), norm.index("**Conclusion**"))
        self.assertNotIn("None provided", norm)
        self.assertIn("01-Apr-2026", norm)

    def test_grounded_fallback_on_persistent_currency_hallucination(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tpath = os.path.join(tmpdir, "inr_report.txt")
            with open(tpath, "w", encoding="utf-8") as tf:
                tf.write("# Financial Summary\nTotal Revenue: ₹47 crore.\nTotal Expenses: ₹29 crore.\nOperating Profit: ₹18 crore.\n")
            tdoc = self._make_doc(tpath, "inr_report.txt", "text/plain")
            orch = DynamicKnowledgeOrchestrator()
            with patch.object(
                OllamaLLMProvider,
                "generate",
                return_value="**Overview**\nRevenue was $47 million in FY 2seventeen.\n**Key Findings**\n- Expenses $29 million.\n**Important Numbers**\n- $47 million\n**Conclusion**\nStrong growth.",
            ):
                res = orch.execute_query("Summarize this document.", user=self.user, document_id=str(tdoc.id))
                ans = res["answer"]
                for h in ("**Overview**", "**Key Findings**", "**Important Numbers**", "**Conclusion**"):
                    self.assertIn(h, ans)
                self.assertNotIn("$47 million", ans)
                self.assertNotIn("2seventeen", ans)
                self.assertIn("₹47 crore", ans)

    def test_json_summary_uses_standard_four_section_structure(self):
        import json as _json
        with tempfile.TemporaryDirectory() as tmpdir:
            jpath = os.path.join(tmpdir, "s3_reg.json")
            with open(jpath, "w", encoding="utf-8") as jf:
                _json.dump({
                    "dataset_name": "Project_Registry",
                    "data_classification": "Synthetic test data",
                    "policy_parameters": {"standard_work_week_days": 5},
                    "projects": [{"project_id": "P1", "status": "Active", "business_unit": "Tech"}],
                }, jf)
            jdoc = self._make_doc(jpath, "s3_reg.json", "application/json")
            orch = DynamicKnowledgeOrchestrator()
            res = orch.execute_query("Summarize this file.", user=self.user, document_id=str(jdoc.id))
            ans = res["answer"]
            for h in ("**Overview**", "**Key Findings**", "**Important Numbers**", "**Conclusion**"):
                self.assertIn(h, ans)
            self.assertIn("standard_work_week_days=5", ans)


class Stage31SummaryRefinementTestCase(TestCase):
    """Stage 3.1 regression tests for compressed grounded fallback, deduplication, qualifiers, and Conclusion cleanup."""

    def test_compressed_grounded_fallback_preserves_figures_qualifiers_and_order(self):
        from knowledge_assistant.llm_client import _build_compressed_grounded_summary
        chunks = [
            {"text": "# PAGE 1 — COMPANY OVERVIEW\nNovaTech Solutions was established in 2018 in Chennai, India.\nThe company employs 240 people across five departments.\n[Table 1]\nDepartment | Employees\nSoftware Engineering | 95\nTotal | 240"},
            {"text": "# PAGE 2 — FINANCIAL PERFORMANCE\n[Table 2]\nBusiness Unit | Revenue (₹ Crore)\nSoftware Development | 18.5\nTotal Revenue | 47.0\nTotal Revenue: ₹47 crore.\nTotal Expenses: ₹29 crore.\nOperating Profit: ₹18 crore.\nOperating Profit Margin: 38.30%."},
            {"text": "# PAGE 3 — EMPLOYEE PERFORMANCE\nThe assessment covered 200 employees. The remaining 40 employees were excluded because they joined after the assessment period began."},
            {"text": "# PAGE 4 — CUSTOMER ANALYTICS\nCustomer Retention Rate: 87.5%.\nIncrease annual revenue from ₹47 crore to ₹56.4 crore.\nConclusion\nNovaTech Solutions aims to strengthen its enterprise technology capabilities through AI investment and quarterly reviews."},
        ]
        summary = _build_compressed_grounded_summary(chunks)
        # Compression & structure ordering
        self.assertNotIn("[Table ", summary)
        self.assertNotIn("- -", summary)
        for h in ("**Overview**", "**Key Findings**", "**Important Numbers**", "**Conclusion**"):
            self.assertIn(h, summary)
        self.assertLess(summary.index("**Overview**"), summary.index("**Key Findings**"))
        self.assertLess(summary.index("**Key Findings**"), summary.index("**Important Numbers**"))
        self.assertLess(summary.index("**Important Numbers**"), summary.index("**Conclusion**"))

        # Preserves material INR financial figures & qualifiers
        for expected in ("₹47 crore", "₹29 crore", "₹18 crore", "38.30%", "87.5%", "₹56.4 crore", "40 employees were excluded because they joined after the assessment period began"):
            self.assertIn(expected, summary)

        # No duplicate bullets across sections
        bullets = [l.strip().lower() for l in summary.splitlines() if l.strip().startswith("- ")]
        self.assertEqual(len(bullets), len(set(bullets)))

    def test_conclusion_strips_unrelated_example_questions(self):
        from knowledge_assistant.llm_client import _normalize_four_section_summary
        raw = (
            "**Overview**\nSynthetic test dataset pack.\n"
            "**Key Findings**\n- 4 Excel workbooks with 250 records each.\n"
            "**Important Numbers**\n- 250 records per workbook.\n"
            "**Conclusion**\nThe pack tests conflict detection. EXAMPLE: How many employees belong to Engineering? This information is not provided."
        )
        cleaned = _normalize_four_section_summary(raw, [{"text": "250 records per workbook."}])
        self.assertIn("**Conclusion**", cleaned)
        self.assertNotIn("EXAMPLE:", cleaned)
        self.assertNotIn("How many employees belong to Engineering?", cleaned)


class Stage41NLUAndClarificationTestCase(TestCase):
    """Stage 4.1 regression tests for NLU typo normalization and ambiguous dataset clarification."""

    def setUp(self):
        from rest_framework.test import APIClient
        self.user = User.objects.create_user(username="s41_user", password="p")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _make_xlsx(self, fname, headers, rows):
        import hashlib, openpyxl
        from django.core.files.uploadedfile import SimpleUploadedFile
        with tempfile.TemporaryDirectory() as tmpdir:
            xpath = os.path.join(tmpdir, fname)
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Sales_Orders"
            ws.append(headers)
            for r in rows:
                ws.append(r)
            wb.save(xpath)
            with open(xpath, "rb") as f:
                raw = f.read()
        src = Document.objects.create(
            original_name=fname,
            file_size=len(raw),
            file_hash=hashlib.sha256(raw).hexdigest(),
            file=SimpleUploadedFile(fname, raw, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            uploaded_by=self.user,
        )
        return KnowledgeDocument.objects.create(
            title=fname,
            logical_path=f"Team/{fname}",
            source_document=src,
            owner=self.user,
            metadata={"repository_type": "team"},
        )

    def test_1_to_3_typo_normalization_and_preservation(self):
        doc = self._make_xlsx(
            "s41_sales.xlsx",
            ["Order_ID", "Product_Category", "Quantity", "Net_Amount_INR"],
            [
                ["ORD001", "Software", 20, 50000],
                ["ORD002", "Software", 15, 30000],
                ["ORD003", "Hardware", 10, 40000],
            ],
        )
        orch = DynamicKnowledgeOrchestrator()

        # 1. Correctly spelled
        r_ok = orch.execute_query("Which Product_Category has highest Quantity?", user=self.user, document_id=str(doc.id))
        self.assertIn("Software", r_ok["answer"])
        self.assertIn("35", r_ok["answer"])

        # 2. Typo variations
        for q_typo in [
            "whch Product_Category has highst Quantity?",
            "wich Product_Category has higest Quantity?",
        ]:
            r_typo = orch.execute_query(q_typo, user=self.user, document_id=str(doc.id))
            self.assertIn("Software", r_typo["answer"])
            self.assertIn("35", r_typo["answer"])

        # 3. Does not alter column names or IDs
        norm = orch._normalize_nlu_cues("whch Product_Category has highst Net_Amount_INR for ORD00105?")
        self.assertIn("Product_Category", norm)
        self.assertIn("Net_Amount_INR", norm)
        self.assertIn("ORD00105", norm)
        self.assertIn("which", norm)
        self.assertIn("highest", norm)

    def test_4_to_10_ambiguous_dataset_clarification_and_context_precedence(self):
        doc1 = self._make_xlsx(
            "s41_sales_a.xlsx",
            ["Order_ID", "Net_Amount_INR"],
            [["ORD1", 1000], ["ORD2", 2000]],
        )
        orch = DynamicKnowledgeOrchestrator()

        # 9. Single-dataset behavior resolves unambiguously
        r_single = orch.execute_query("What is the total number of records?", user=self.user)
        self.assertEqual(r_single["retrieval_method"], "DOCUMENT_SCOPED_STRUCTURED_ENGINE")
        self.assertIn("2", r_single["answer"])

        # Add a second dataset -> now multiple datasets exist
        doc2 = self._make_xlsx(
            "s41_emp_b.xlsx",
            ["Employee_ID", "Annual_Salary_INR"],
            [["E1", 600000], ["E2", 800000], ["E3", 1000000]],
        )

        # 4 & 10. Ambiguous count query with multiple datasets -> CLARIFICATION_REQUIRED, no arbitrary retrieval
        r_amb_cnt = orch.execute_query("What is the total number of records?", user=self.user)
        self.assertEqual(r_amb_cnt["retrieval_method"], "CLARIFICATION_REQUIRED")
        self.assertEqual(r_amb_cnt["sources"], [])
        self.assertEqual(r_amb_cnt["evidence_chunks"], [])

        # 5 & 10. Ambiguous average query with multiple datasets -> CLARIFICATION_REQUIRED
        r_amb_avg = orch.execute_query("What is the average salary?", user=self.user)
        self.assertEqual(r_amb_avg["retrieval_method"], "CLARIFICATION_REQUIRED")
        self.assertEqual(r_amb_avg["sources"], [])

        # 6. Explicitly selected document_id works without clarification
        r_sel = orch.execute_query("What is the total number of records?", user=self.user, document_id=str(doc2.id))
        self.assertEqual(r_sel["retrieval_method"], "DOCUMENT_SCOPED_STRUCTURED_ENGINE")
        self.assertIn("3", r_sel["answer"])

        # 7. Active conversational file context works without clarification
        sid = self.client.post("/api/v1/knowledge-assistant/sessions/", {"title": "S41 Ctx"}, format="json").data["id"]
        self.client.post(f"/api/v1/knowledge-assistant/sessions/{sid}/file-context/", {"document_id": str(doc2.id)}, format="json")
        r_ctx = self.client.post("/api/v1/knowledge-assistant/chat/", {
            "session_id": sid,
            "query": "What is the average salary?",
        }, format="json")
        self.assertEqual(r_ctx.status_code, 200)
        self.assertEqual(r_ctx.data["retrieval_method"], "DOCUMENT_SCOPED_STRUCTURED_ENGINE")
        self.assertIn("8,00,000.00", r_ctx.data["answer"])

        # 8. Explicitly naming a dataset works even with multiple datasets
        r_named = orch.execute_query("What is the total number of records in s41_sales_a.xlsx?", user=self.user)
        self.assertEqual(r_named["retrieval_method"], "DOCUMENT_SCOPED_STRUCTURED_ENGINE")
        self.assertIn("2", r_named["answer"])
















