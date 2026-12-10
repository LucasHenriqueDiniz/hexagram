import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "skills", "diagrams", "icons.py")
_spec = importlib.util.spec_from_file_location("icons", _PATH)
Icons = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Icons)


def _item():
    """A boxed label with an arrow, all in one group, written the way a library stores it."""
    return {
        "name": "Lambda",
        "elements": [
            {"id": "arrow1", "type": "arrow", "x": 140, "y": 60, "width": 40, "height": 0,
             "points": [[0, 0], [40, 0]], "groupIds": ["g1"], "index": "a2"},
            {"id": "box1", "type": "rectangle", "x": 100, "y": 50, "width": 40, "height": 20,
             "groupIds": ["g1", "g2"], "index": "a0",
             "boundElements": [{"id": "text1", "type": "text"}]},
            {"id": "text1", "type": "text", "x": 105, "y": 55, "width": 30, "height": 10,
             "fontSize": 20, "containerId": "box1", "groupIds": ["g1"], "index": "a1"},
        ],
    }


class StampTest(unittest.TestCase):
    def setUp(self):
        self.out = Icons.stamp(_item(), x=320, y=180, scale=0.5)
        self.by_type = {e["type"]: e for e in self.out}

    def test_every_id_is_fresh_and_unique(self):
        ids = [e["id"] for e in self.out]

        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse({"arrow1", "box1", "text1"} & set(ids))

    def test_references_point_at_the_new_ids_inside_the_stamp(self):
        box, text = self.by_type["rectangle"], self.by_type["text"]

        self.assertEqual(box["id"], text["containerId"])
        self.assertEqual([text["id"]], [b["id"] for b in box["boundElements"]])

    def test_groups_are_remapped_consistently(self):
        g1 = {e["groupIds"][0] for e in self.out}

        self.assertEqual(1, len(g1))
        self.assertNotIn("g1", g1)
        self.assertNotIn("g2", self.by_type["rectangle"]["groupIds"])
        self.assertEqual(2, len(set(self.by_type["rectangle"]["groupIds"])))

    def test_no_index_survives(self):
        self.assertFalse([e for e in self.out if "index" in e])

    def test_shapes_come_before_arrows(self):
        self.assertEqual("arrow", self.out[-1]["type"])

    def test_the_set_lands_at_the_point_and_scales(self):
        box, arrow = self.by_type["rectangle"], self.by_type["arrow"]

        self.assertEqual((320, 180), (box["x"], box["y"]))
        self.assertEqual((20, 10), (box["width"], box["height"]))
        self.assertEqual([[0, 0], [20, 0]], arrow["points"])
        self.assertEqual(10, self.by_type["text"]["fontSize"])

    def test_seed_and_nonce_are_new(self):
        for e in self.out:
            self.assertIn("seed", e)
            self.assertIn("versionNonce", e)

    def test_the_library_item_is_not_mutated(self):
        item = _item()
        Icons.stamp(item, 0, 0, 2)

        self.assertEqual(_item(), item)


class FindTest(unittest.TestCase):
    ITEMS = [{"name": "Lambda"}, {"name": "Lambda Function"}, {"name": "S3"}, {"name": "S3 Glacier"}]

    def test_an_exact_name_wins_over_partial_matches(self):
        self.assertEqual("Lambda", Icons.find(self.ITEMS, "lambda")["name"])

    def test_a_single_partial_match_is_taken(self):
        self.assertEqual("S3 Glacier", Icons.find(self.ITEMS, "glacier")["name"])

    def test_an_ambiguous_name_refuses(self):
        with self.assertRaises(SystemExit):
            Icons.find(self.ITEMS, "lamb")
        with self.assertRaises(SystemExit):
            Icons.find([{"name": "S3 Bucket"}, {"name": "S3 Glacier"}], "s3 ")

    def test_a_missing_name_refuses(self):
        with self.assertRaises(SystemExit):
            Icons.find(self.ITEMS, "dynamo")


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = os.path.join(tmp.name, "aws.excalidrawlib")
        with open(self.lib, "w") as fh:
            json.dump({"type": "excalidrawlib", "version": 2, "libraryItems": [_item()]}, fh)

    def _run(self, *args):
        return subprocess.run([sys.executable, _PATH, *args, "--lib", self.lib],
                              capture_output=True, text=True)

    def test_stamp_prints_a_json_array_of_elements(self):
        result = self._run("stamp", "Lambda", "--x", "10", "--y", "20")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(3, len(json.loads(result.stdout)))
        self.assertIn("3 elements", result.stderr)

    def test_list_filters_by_name(self):
        result = self._run("list", "lamb")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("Lambda", result.stdout.strip())


if __name__ == "__main__":
    unittest.main()
