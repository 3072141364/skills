"""task.py 纯函数单测——不碰网络，只钉死确定性逻辑。

运行：python3 -m unittest discover -s skills/siyuan-tasks/tests
"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import task


class SplitTags(unittest.TestCase):
    def test_comma_and_cn_comma(self):
        self.assertEqual(task.split_tags("等外部,快赢"), ["等外部", "快赢"])
        self.assertEqual(task.split_tags("等外部，快赢"), ["等外部", "快赢"])

    def test_hash_and_whitespace(self):
        self.assertEqual(task.split_tags("#等外部 #快赢"), ["等外部", "快赢"])
        self.assertEqual(task.split_tags(" a , b ,c "), ["a", "b", "c"])

    def test_empty(self):
        self.assertEqual(task.split_tags(""), [])
        self.assertEqual(task.split_tags(None), [])


class SameTask(unittest.TestCase):
    def test_identical(self):
        self.assertTrue(task._same_task("跑通评测脚本", "跑通评测脚本"))

    def test_long_shared_prefix(self):
        self.assertTrue(task._same_task("model-mil 缓存自愈修复自测", "model-mil 缓存自愈修复自测：B 板"))
        # 前 12 个归一化字符内有分歧才算不同任务
        self.assertFalse(task._same_task("model-mil 缓存AA 自测", "model-mil 缓存BB 自测"))

    def test_short_different_or_empty(self):
        self.assertFalse(task._same_task("写周报", "写周记"))
        self.assertFalse(task._same_task("", "写周报"))
        self.assertFalse(task._same_task(None, "写周报"))


class SortKey(unittest.TestCase):
    def test_priority_then_status(self):
        rows = [{"优先级": "P1"}, {"优先级": "P0"}, {"优先级": ""}, {"优先级": "P2"}]
        rows.sort(key=task.sort_key)
        self.assertEqual([r["优先级"] for r in rows], ["P0", "P1", "P2", ""])

    def test_in_progress_before_todo(self):
        rows = [{"优先级": "P1", "状态": "待办"}, {"优先级": "P1", "状态": "进行中"}]
        rows.sort(key=task.sort_key)
        self.assertEqual([r["状态"] for r in rows], ["进行中", "待办"])


class Weeks(unittest.TestCase):
    def test_current_next_format(self):
        self.assertRegex(task.current_week(), r"^W\d{1,2}$")
        self.assertRegex(task.next_week(), r"^W\d{1,2}$")

    def test_week_range_monday_to_sunday(self):
        self.assertEqual(task.week_range(date(2026, 12, 4)), (date(2026, 11, 30), date(2026, 12, 6)))

    def test_week_dates_known_week(self):
        self.assertEqual(task.week_dates("W49", date(2026, 12, 4)), (date(2026, 11, 30), date(2026, 12, 6)))

    def test_week_dates_week1_crosses_year(self):
        # 2026 年 W1 从 2025-12-29 开始
        self.assertEqual(task.week_dates("W1", date(2026, 12, 28)), (date(2025, 12, 29), date(2026, 1, 4)))

    def test_week_dates_invalid(self):
        with self.assertRaises(SystemExit):
            task.week_dates("W54", date(2026, 12, 4))
        with self.assertRaises(SystemExit):
            task.week_dates("abc", date(2026, 12, 4))

    def test_week_no(self):
        self.assertEqual(task.week_no("W46"), 46)
        self.assertEqual(task.week_no("w46"), 46)
        self.assertIsNone(task.week_no("W100"))
        self.assertIsNone(task.week_no(""))
        self.assertIsNone(task.week_no(None))


class Deadline(unittest.TestCase):
    def test_single_and_double_digit(self):
        self.assertEqual(task.parse_deadline("2026年12月6日"), date(2026, 12, 6))
        self.assertEqual(task.parse_deadline("2026年12月06日"), date(2026, 12, 6))
        self.assertEqual(task.parse_deadline("2026年6月6日"), date(2026, 6, 6))

    def test_unparseable(self):
        self.assertIsNone(task.parse_deadline("2026-12-06"))
        self.assertIsNone(task.parse_deadline(""))
        self.assertIsNone(task.parse_deadline(None))


class EpochMs(unittest.TestCase):
    def test_day_increment(self):
        self.assertEqual(task.epoch_ms("2026-11-20") - task.epoch_ms("2026-11-19"), 86400000)

    def test_time_of_day(self):
        self.assertEqual(task.epoch_ms("2026-11-20 10:30") - task.epoch_ms("2026-11-20"), 10 * 3600000 + 30 * 60000)

    def test_invalid(self):
        with self.assertRaises(SystemExit):
            task.epoch_ms("周五前")


class CellValue(unittest.TestCase):
    def test_select(self):
        self.assertEqual(task.cell_value("状态", "完成"), {"mSelect": [{"content": "完成"}]})

    def test_select_rejects_unknown(self):
        with self.assertRaises(SystemExit):
            task.cell_value("状态", "不存在")

    def test_date_shape(self):
        v = task.cell_value("deadline", "2026-11-20")
        self.assertTrue(v["date"]["isNotEmpty"])
        self.assertIsInstance(v["date"]["content"], int)
        self.assertGreater(v["date"]["content"], 0)

    def test_text(self):
        self.assertEqual(task.cell_value("对接人", "张三"), {"text": {"content": "张三"}})


class Short(unittest.TestCase):
    def test_no_truncation(self):
        self.assertEqual(task.short("短内容", 10), "短内容")

    def test_collapse_whitespace(self):
        self.assertEqual(task.short("a  b   c", 10), "a b c")

    def test_truncate_with_ellipsis(self):
        self.assertEqual(task.short("做这件事的收益和意义说明很长", 12), "做这件事的收益和意义说…")

    def test_unbalanced_paren_cut_back(self):
        flat = "提交包（202610091530_dlb-lidar-topic_zane_p1.zip）已通过"
        self.assertEqual(task.short(flat, 20), "提交包…")


class LogDate(unittest.TestCase):
    def test_iso_prefix(self):
        self.assertEqual(task.log_date("2026-11-15 完成"), date(2026, 11, 15))

    def test_unparseable(self):
        self.assertIsNone(task.log_date("没有日期"))
        self.assertIsNone(task.log_date(""))


class InWeek(unittest.TestCase):
    def setUp(self):
        self.row = {"进展日志": "2026-11-15 进展\n2026-12-01 又一步"}

    def test_hit(self):
        self.assertTrue(task.in_week(self.row, date(2026, 11, 30), date(2026, 12, 6)))

    def test_miss(self):
        self.assertFalse(task.in_week(self.row, date(2026, 12, 7), date(2026, 12, 13)))

    def test_no_log(self):
        self.assertFalse(task.in_week({}, date(2026, 11, 30), date(2026, 12, 6)))
        self.assertFalse(task.in_week({"进展日志": ""}, date(2026, 11, 30), date(2026, 12, 6)))


if __name__ == "__main__":
    unittest.main()
