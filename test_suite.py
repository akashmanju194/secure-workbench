"""
AegisWorkbench Automated Verification Test Suite
Validates all system components programmatically without requiring manual browser interaction:
1. Dynamic Task Router
2. Code Sandbox & Socket Network Blocker
3. PSU Note for Approval Word (.docx) Generator
4. Engineering Calculation Excel (.xlsx) Generator
5. Executive Review Presentation (.pptx) Generator
6. Local RAG SOP Retriever
7. Zero-Egress Sovereign Network Monitor
"""

import os
import sys
import unittest

class TestAegisWorkbench(unittest.TestCase):
    def test_01_router_multimodal(self):
        from server.router import task_router
        res = task_router.route_task(
            prompt="Analyze this scanned P&ID drawing for leaks",
            files=[{"filename": "flowsheet.png"}]
        )
        self.assertEqual(res["model_key"], "multimodal")
        self.assertIn("qwen2.5-vl", res["model_id"])

    def test_02_router_computation(self):
        from server.router import task_router
        res = task_router.route_task(
            prompt="Calculate ASME B31.3 minimum wall thickness and allowable stress",
            files=[]
        )
        self.assertEqual(res["model_key"], "coder")
        self.assertIn("coder", res["model_id"])

    def test_03_sandbox_execution_and_plot(self):
        from server.tools.sandbox import local_sandbox, WORKSPACE_DIR
        test_img = os.path.join(WORKSPACE_DIR, "test_plot.png")
        if os.path.exists(test_img):
            os.remove(test_img)
        code = """
import numpy as np
import matplotlib.pyplot as plt
x = np.linspace(0, 10, 20)
y = x ** 2
print('SUCCESS_COMPUTATION_DONE')
plt.figure()
plt.plot(x, y)
plt.savefig('test_plot.png')
plt.close()
"""
        res = local_sandbox.execute(code)
        self.assertTrue(res["success"])
        self.assertIn("SUCCESS_COMPUTATION_DONE", res["stdout"])
        self.assertTrue(any(a["filename"] == "test_plot.png" for a in res["artifacts"]))

    def test_04_sandbox_network_blocking(self):
        from server.tools.sandbox import local_sandbox
        code = """
import urllib.request
urllib.request.urlopen('http://example.com')
"""
        res = local_sandbox.execute(code)
        self.assertFalse(res["success"])
        self.assertIn("PermissionError", res["stderr"])

    def test_05_docx_generator(self):
        from server.tools.docx_generator import docx_generator
        res = docx_generator.generate_note(
            ref_no="TEST/REF/2026",
            department="Testing Department",
            subject="Automated Test Note",
            background="Background text.",
            findings_table_data=[{"Point": "PT-01", "Reading": "6.5 mm"}],
            recommendation="Approval sought.",
            filename_prefix="test_note"
        )
        self.assertTrue(res["success"])
        self.assertTrue(os.path.exists(res["file_path"]))
        self.assertGreater(res["file_size_bytes"], 1000)

    def test_06_excel_generator(self):
        from server.tools.excel_generator import excel_generator
        res = excel_generator.generate_calculation_workbook(
            title="Test Excel Workbook",
            system_tag="TAG-101",
            design_parameters={"design_pressure": "4.0 MPa"},
            calculation_rows=[{
                "point_id": "PT-01", "desc": "Shell", "nominal_thk": 12.0,
                "t_min_req": 4.5, "measured_thk": 6.0, "corrosion_rate": 0.5
            }],
            filename_prefix="test_excel"
        )
        self.assertTrue(res["success"])
        self.assertTrue(os.path.exists(res["file_path"]))
        self.assertGreater(res["file_size_bytes"], 1000)

    def test_07_pptx_generator(self):
        from server.tools.pptx_generator import pptx_generator
        res = pptx_generator.generate_inspection_deck(
            title="Test P&ID Presentation",
            subtitle="Unit Review",
            slides_data=[{
                "title": "Observation 1",
                "bullets": ["Point A", "Point B"],
                "recommendation": "Correct valve tag."
            }],
            filename_prefix="test_deck"
        )
        self.assertTrue(res["success"])
        self.assertTrue(os.path.exists(res["file_path"]))
        self.assertGreater(res["file_size_bytes"], 1000)

    def test_08_local_rag_search(self):
        from server.rag.retriever import local_retriever
        matches = local_retriever.search("API 570 remaining life calculation", top_k=3)
        self.assertGreater(len(matches), 0)
        has_api_570 = any("api_570" in m["source_file"] for m in matches)
        self.assertTrue(has_api_570)

    def test_09_sovereign_network_monitor(self):
        from server.network_monitor import sovereign_monitor
        status = sovereign_monitor.get_status()
        self.assertTrue(status["is_airgapped"])
        self.assertEqual(status["wan_egress_bytes"], 0)
        self.assertEqual(status["external_connections_detected"], 0)

if __name__ == "__main__":
    unittest.main()
