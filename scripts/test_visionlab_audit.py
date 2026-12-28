"""Run with python scripts/test_visionlab_audit.py (offline)."""
import unittest
from unittest.mock import patch

from visionlab_audit import audit


def package(name):
    return {"name": name, "version": "1.0", "license": "MIT"}


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.items = {
            "app": [package("label-studio"), package("pillow")],
            "trainer": [package("pillow"), dict(package("torch"), version="2.13.0+cpu")],
            "frontend": [dict(package("get-document"), license="UNKNOWN")],
        }

    @patch("visionlab_audit.request")
    def test_pagination_and_deduplication(self, request):
        hit = {"vulns": [{"id": "test-id"}]}
        request.side_effect = [
            {"results": [{"next_page_token": "second"}, hit, {}, {}]},
            {"results": [hit]},
            {"database_specific": {"severity": "HIGH"}},
        ]
        result = audit(self.items)
        queries = request.call_args_list[0].args[1]["queries"]
        self.assertEqual(queries[2]["version"], "2.13.0")
        self.assertEqual(queries[3]["package"]["ecosystem"], "npm")
        self.assertEqual(result["skipped"], [("app", "label-studio", "1.0")])
        self.assertEqual(result["unknown_licenses"], [("frontend", "get-document", "1.0")])
        self.assertEqual(request.call_args_list[1].args[1]["queries"][0]["page_token"], "second")
        self.assertEqual(len(result["matches"]), 2)
        self.assertEqual(result["unique_severity"], {"HIGH": 1})

    @patch("visionlab_audit.request", return_value={"results": []})
    def test_short_response_is_not_clean(self, request):
        with self.assertRaises(ValueError):
            audit(self.items)

    @patch("visionlab_audit.request", return_value={"results": [{}] * 4})
    def test_local_dom_adapter_not_sent_to_registry(self, request):
        self.items["frontend"].append(package("@visionlab/owner-document"))
        report = audit(self.items)
        self.assertIn(("frontend", "@visionlab/owner-document", "1.0"), report["skipped"])
        self.assertNotIn("@visionlab/owner-document", str(request.call_args))

    def test_conflict_blocks_audit(self):
        self.items["trainer"][0]["conflicts"] = ["missing"]
        with self.assertRaises(ValueError):
            audit(self.items)

    @patch("visionlab_audit.request", return_value={"results": [{}] * 4})
    def test_no_matches(self, request):
        self.assertEqual(audit(self.items)["advisories"], {})


if __name__ == "__main__":
    unittest.main()
