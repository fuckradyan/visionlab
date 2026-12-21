"""Pure Pillow checks. The Django suite imports these as well."""
import io
import unittest

from PIL import Image

from .quality import Check, decode, fingerprints, validate_targets


def picture(i, fmt="PNG", compression=6):
    buf = io.BytesIO()
    Image.new("RGB", (37, 26), (i, 80, 90)).save(buf, fmt, compress_level=compression)
    return buf.getvalue()


class QualityTests(unittest.TestCase):
    def test_import_identity(self):
        a, b = picture(1), picture(1, compression=0)
        first = fingerprints(a, decode(a, "a.png", "image/png"))
        second = fingerprints(b, decode(b, "b.PNG", "image/png"))
        self.assertNotEqual(first[0], second[0])
        self.assertEqual(first[1], second[1])
        self.assertEqual(decode(picture(2, "JPEG"), "ok.jpg", "image/jpeg").size, (37, 26))
        for raw, name, mime in [(a, "a.jpg", "image/png"), (a, "a.png", "image/jpeg"),
                                (b"not an image", "a.png", "image/png"), (a[:34], "a.png", "image/png")]:
            with self.assertRaises(ValueError):
                decode(raw, name, mime)

    def test_distribution(self):
        check = Check(0, 48, ["A", "B"], 30, 2)
        for i in range(16):
            result = [[{"type": "choices", "value": {"choices": ["A" if i < 5 else "B"]}}]]
            check.add(picture(i*9), i, i, result)
        report = check.report(16)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["counts"], {"A": 5, "B": 11})
        self.assertEqual(len(report["warnings"]), 2)
        self.assertEqual(report["sizes"], {"train": 10, "validation": 3, "test": 3})
        with self.assertRaisesRegex(ValueError, "совпадает"):
            check.add(picture(0), 30, 30, result)
        with self.assertRaisesRegex(ValueError, "изменилось"):
            check.add(picture(7), 31, 31, result, "invalid")

    def test_regions(self):
        with self.assertRaises(ValueError):
            validate_targets([{"box": [0, 0, 0.001, 0.001]}], 1, 48)
        triangle = {"points": [[0, 0], [1, 0], [0.5, 1]]}
        validate_targets([triangle], 2, 64)
        with self.assertRaises(ValueError):
            validate_targets([triangle, triangle], 2, 64)
        for kind in (1, 2):
            check = Check(kind, 64, ["A"], 5, 2)
            tag = "rectanglelabels" if kind == 1 else "polygonlabels"
            value = {tag: ["A"], "x": 1, "y": 2, "width": 40, "height": 30,
                     "points": [[1, 1], [70, 5], [30, 80]]}
            for i in range(5):
                check.add(picture(i*30), i, i, [[{"type": tag, "value": value}]])
            self.assertEqual(check.report(5)["sizes"], {"train": 3, "validation": 1, "test": 1})
