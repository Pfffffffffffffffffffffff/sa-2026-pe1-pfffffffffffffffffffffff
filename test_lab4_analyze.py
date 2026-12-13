"""Independent expected results and regression cases for the route analysis."""
import copy
import tempfile
import unittest
from pathlib import Path
import lab4_analyze as lab

class GraphTests(unittest.TestCase):
    def setUp(self):
        self.nodes, self.matrix, self.edges, self.timing = lab.read_inputs()

    def test_baseline_requires_processing_edges_for_response(self):
        self.assertEqual(lab.find_path(self.nodes, self.edges, "intake"),
                         ["resident", "dispatcher", "requests", "uk"])
        self.assertEqual(lab.find_path(self.nodes, self.edges, "response"),
                         ["uk", "requests", "dispatcher", "resident"])
        self.assertEqual(lab.analyze_failures(self.nodes, self.edges)[0]["system_operational"], "true")

    def test_expected_degrees_and_internal_failures(self):
        degrees = lab.calculate_degrees(self.nodes, self.matrix)
        self.assertEqual([(r["in_degree"], r["out_degree"], r["total_degree"]) for r in degrees],
                         [(1, 1, 2), (2, 2, 4), (2, 2, 4), (1, 1, 2)])
        result = lab.analyze_failures(self.nodes, self.edges)
        self.assertEqual([r["removed_node"] for r in result[1:]], ["dispatcher", "requests", "uk"])
        self.assertTrue(all(r["system_operational"] == "false" for r in result[1:]))

    def test_two_way_bypass_removes_dispatcher_as_failure_point(self):
        edges = self.edges + [
            {"source": "resident", "target": "requests", "flow": "Резервная подача", "mission": "intake"},
            {"source": "requests", "target": "resident", "flow": "Резервный статус", "mission": "response"},
        ]
        rows = {r["removed_node"]: r for r in lab.analyze_failures(self.nodes, edges)}
        self.assertEqual(rows["dispatcher"]["system_operational"], "true")
        self.assertEqual(rows["requests"]["system_operational"], "false")
        self.assertEqual(rows["uk"]["system_operational"], "false")

    def test_one_way_bypass_does_not_restore_full_cycle(self):
        edges = self.edges + [
            {"source": "resident", "target": "requests", "flow": "Резервная подача", "mission": "intake"}
        ]
        row = next(r for r in lab.analyze_failures(self.nodes, edges) if r["removed_node"] == "dispatcher")
        self.assertEqual(row["intake_path"], "true")
        self.assertEqual(row["response_path"], "false")
        self.assertEqual(row["system_operational"], "false")

    def test_broken_baseline_is_not_mislabeled_as_caused_by_removal(self):
        edges = [e for e in self.edges if (e["source"], e["target"]) != ("uk", "requests")]
        result = lab.analyze_failures(self.nodes, edges)
        self.assertEqual(result[0]["response_path"], "false")
        self.assertTrue(all(r["result"] != "Критическая точка отказа" for r in result[1:]))

    def test_csv_mismatch_fails_clearly(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            for name in ("lab4_adjacency.csv", "lab4_edges.csv", "lab4_timing_assumptions.csv"):
                (base / name).write_bytes((lab.BASE_DIR / name).read_bytes())
            text = (base / "lab4_adjacency.csv").read_text(encoding="utf-8")
            (base / "lab4_adjacency.csv").write_text(text.replace("resident,0,1,0,0", "resident,0,0,0,0"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Matrix and edge list differ"):
                lab.read_inputs(base)

    def test_timing_assumptions_and_zero_remaining(self):
        rows = lab.calculate_timing(self.timing)
        self.assertEqual([r["activity_outlasts_detection_min"] for r in rows], [465, 475, 1410])
        modified = copy.deepcopy(self.timing)
        modified[0]["detect_after_min"] = "500"
        self.assertEqual(lab.calculate_timing(modified)[0]["activity_outlasts_detection_min"], 0)

    def test_complete_recalculation_from_changed_csv(self):
        matrix = copy.deepcopy(self.matrix)
        matrix["resident"]["requests"] = 1
        matrix["requests"]["resident"] = 1
        edges = self.edges + [
            {"source": "resident", "target": "requests", "flow": "Резервная подача", "mission": "intake"},
            {"source": "requests", "target": "resident", "flow": "Резервный статус", "mission": "response"},
        ]
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            lab.write_csv(base / "lab4_adjacency.csv", ["node"] + self.nodes,
                          [{"node": node, **matrix[node]} for node in self.nodes])
            lab.write_csv(base / "lab4_edges.csv", ["source", "target", "flow", "mission"], edges)
            (base / "lab4_timing_assumptions.csv").write_bytes((lab.BASE_DIR / "lab4_timing_assumptions.csv").read_bytes())
            lab.main(base)
            degrees = {r["node"]: int(r["total_degree"]) for r in lab.read_csv(base / "lab4_degrees.csv")}
            self.assertEqual(degrees, {"resident": 4, "dispatcher": 4, "requests": 6, "uk": 2})
            failures = {r["removed_node"]: r for r in lab.read_csv(base / "lab4_failures.csv")}
            self.assertEqual(failures["dispatcher"]["system_operational"], "true")
            report = (base / "lab4_report.md").read_text(encoding="utf-8")
            self.assertIn("8 направленных рёбер", report)
            self.assertIn("Резервная подача", (base / "lab4_graph.svg").read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
