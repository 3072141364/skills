"""note.py 纯函数单测——不碰网络，只钉死确定性逻辑。

运行：python3 -m unittest discover -s skills/english-reading/tests
"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import note  # noqa: E402


class Titles(unittest.TestCase):
    def test_jingdu_week(self):
        self.assertEqual(note.target_title("jingdu", date(2026, 12, 4)), "2026-W49 -资讯精读")

    def test_jingdu_year_boundary_iso(self):
        # 2027-01-01 是 ISO 2026 年第 53 周，按 ISO 年走
        self.assertEqual(note.target_title("jingdu", date(2027, 1, 1)), "2026-W53 -资讯精读")

    def test_vocab_month(self):
        self.assertEqual(note.target_title("vocab", date(2026, 12, 4)), "2026-12 单词本")
        self.assertEqual(note.target_title("vocab", date(2026, 1, 9)), "2026-01 单词本")

    def test_bad_kind(self):
        with self.assertRaises(SystemExit):
            note.target_title("bogus", date(2026, 12, 4))


class WeekRange(unittest.TestCase):
    def test_midweek(self):
        mon, sun = note.week_range(date(2026, 12, 4))  # 周五
        self.assertEqual(mon, date(2026, 11, 30))
        self.assertEqual(sun, date(2026, 12, 6))

    def test_monday(self):
        mon, sun = note.week_range(date(2026, 11, 30))
        self.assertEqual(mon, date(2026, 11, 30))
        self.assertEqual(sun, date(2026, 12, 6))

    def test_sunday(self):
        mon, sun = note.week_range(date(2026, 12, 6))
        self.assertEqual(mon, date(2026, 11, 30))


class WeekDates(unittest.TestCase):
    def test_format(self):
        self.assertEqual(note.week_dates(date(2026, 12, 4)), "(11/30–12/06)")
        self.assertEqual(note.week_dates(date(2026, 11, 24)), "(11/23–11/29)")


class ParseDate(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(note.parse_date("2026-12-04"), date(2026, 12, 4))

    def test_invalid(self):
        with self.assertRaises(SystemExit):
            note.parse_date("2026/12/04")


class SqlQuote(unittest.TestCase):
    def test_doubling(self):
        self.assertEqual(note._q("it's"), "it''s")


if __name__ == "__main__":
    unittest.main()
