import datetime
import os
import tempfile
import unittest

from lab.report import find, table, write_study


class ReportTest(unittest.TestCase):
    def test_table(self):
        self.assertEqual(
            table(["A", "B"], [[1, 2], [3, 4]]),
            "| A | B |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n",
        )

    def test_table_none_and_pipe(self):
        self.assertEqual(
            table(["A"], [[None], ["x|y"]]),
            "| A |\n|---|\n| — |\n| x" + chr(92) + "|y |\n",
        )

    def test_write_and_find(self):
        with tempfile.TemporaryDirectory() as root:
            path = write_study(
                "ma20", "20日線の研究", [("結果", "本文")],
                {"question": "20日線を割ったら", "condition": "終値<20日線", "n": 12}, root=root)
            today = datetime.date.today().strftime("%Y%m%d")
            self.assertEqual(path, os.path.join(root, "studies", today + "_ma20.md"))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "# 20日線の研究\n\n## 結果\n\n本文\n\n")
            with open(os.path.join(root, "台帳.csv"), "rb") as f:
                self.assertEqual(f.read(3), b"\xef\xbb\xbf")
            rows = find("20日線", root=root)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["file"], "studies/" + today + "_ma20.md")
            self.assertEqual(rows[0]["n"], "12")
            self.assertEqual(rows[0]["robust"], "")
            self.assertEqual(find("存在しない", root=root), [])

    def test_find_without_ledger(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(find("x", root=root), [])

    def test_same_date_same_slug_replaces(self):
        with tempfile.TemporaryDirectory() as root:
            write_study("s", "t", [], {"question": "古い"}, root=root)
            write_study("other", "t", [], {"question": "別"}, root=root)
            write_study("s", "t", [], {"question": "新しい"}, root=root)
            self.assertEqual(find("古い", root=root), [])
            self.assertEqual(len(find("新しい", root=root)), 1)
            self.assertEqual(len(find("", root=root)), 2)
            with open(os.path.join(root, "台帳.csv"), "rb") as f:
                self.assertEqual(f.read(3), b"\xef\xbb\xbf")

    def test_unknown_ledger_key_raises(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                write_study("s", "t", [], {"bogus": 1}, root=root)


if __name__ == "__main__":
    unittest.main()
