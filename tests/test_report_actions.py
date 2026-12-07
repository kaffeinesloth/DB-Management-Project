import csv
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from reports import report_actions as ra
from reports.report_actions import DateRange, ReportResult, format_value, parse_date


def reversed_dict(keys, values):
    """A row dict whose insertion order is the reverse of the contract order."""
    return dict(reversed(list(zip(keys, values))))


class DateRangeTests(unittest.TestCase):
    def test_month_leap_february(self):
        rng = DateRange.month(2024, 2)
        self.assertEqual(rng.bounds, (date(2024, 2, 1), date(2024, 2, 29)))

    def test_quarter_four(self):
        rng = DateRange.quarter(2026, 4)
        self.assertEqual(rng.bounds, (date(2026, 10, 1), date(2026, 12, 31)))

    def test_year(self):
        self.assertEqual(DateRange.year(2026).bounds, (date(2026, 1, 1), date(2026, 12, 31)))

    def test_invalid_month_quarter_year(self):
        with self.assertRaises(ValueError):
            DateRange.month(2026, 13)
        with self.assertRaises(ValueError):
            DateRange.quarter(2026, 5)
        with self.assertRaises(ValueError):
            DateRange.year(1899)
        with self.assertRaises(ValueError):
            DateRange.year(2079)

    def test_start_after_end_raises(self):
        with self.assertRaisesRegex(ValueError, "Từ ngày phải nhỏ hơn hoặc bằng đến ngày."):
            DateRange(date(2026, 2, 2), date(2026, 2, 1))

    def test_same_day_ok_and_non_date_rejected(self):
        DateRange(date(2026, 2, 1), date(2026, 2, 1))
        with self.assertRaises(ValueError):
            DateRange("2026-01-01", date(2026, 2, 1))

    def test_year_range_enforced(self):
        with self.assertRaises(ValueError):
            DateRange(date(1899, 1, 1), date(2000, 1, 1))
        with self.assertRaises(ValueError):
            DateRange(date(2000, 1, 1), date(2079, 1, 1))

    def test_label(self):
        self.assertEqual(DateRange(date(2026, 7, 1), date(2026, 9, 30)).label,
                         "01/07/2026 - 30/09/2026")

    def test_as_of(self):
        rng = DateRange.month(2026, 7)
        self.assertEqual(rng.as_of(date(2026, 7, 10)), date(2026, 7, 10))
        self.assertEqual(rng.as_of(date(2026, 8, 10)), date(2026, 7, 31))


class ParseDateTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(parse_date(" 05/07/2026 "), date(2026, 7, 5))

    def test_invalid(self):
        for text in ("31/02/2026", "2026-02-01", "", "abc"):
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "không hợp lệ, nhập theo dạng dd/mm/yyyy"):
                    parse_date(text)
        with self.assertRaises(ValueError) as ctx:
            parse_date("31/02/2026")
        self.assertEqual(str(ctx.exception),
                         "Ngày '31/02/2026' không hợp lệ, nhập theo dạng dd/mm/yyyy.")


class FormatValueTests(unittest.TestCase):
    def test_none_bool(self):
        self.assertEqual(format_value(None), "")
        self.assertEqual(format_value(True), "Có")
        self.assertEqual(format_value(False, "TIENPHAT"), "Không")

    def test_dates_drop_time(self):
        self.assertEqual(format_value(datetime(2026, 7, 1, 9, 0)), "01/07/2026")
        self.assertEqual(format_value(date(2026, 7, 1)), "01/07/2026")

    def test_iso_strings(self):
        self.assertEqual(format_value("2026-07-01"), "01/07/2026")
        self.assertEqual(format_value("2026-07-01 09:00:00"), "01/07/2026")
        self.assertEqual(format_value("Sách A"), "Sách A")

    def test_money(self):
        self.assertEqual(format_value(20000, "TIENPHAT"), "20.000")
        self.assertEqual(format_value(Decimal("1234567.00"), "TIENPHATTRATRE"), "1.234.567")
        self.assertEqual(format_value(20000), "20000")
        self.assertEqual(format_value(20000, "SOLUOTMUON"), "20000")


class ReportQueryTests(unittest.TestCase):
    def test_overview(self):
        row = {"TONGDAUSACH": 10, "TONGCUONSACH": 30, "DANGMUON": 4,
               "DOCGIAHOATDONG": 7, "SOQUAHAN": 2, "TIENPHATUOCTINH": 15000}
        with patch.object(ra.database, "call_one", return_value=row) as call:
            result = ra.overview()
        call.assert_called_once_with("EXEC dbo.sp_BaoCao_TongQuan")
        self.assertEqual(list(result), ra.OVERVIEW_KEYS)
        self.assertEqual(result["TIENPHATUOCTINH"], 15000)

    def test_overdue(self):
        keys = ra._keys(ra.COLUMNS_QUAHAN)
        a = (8, "Tám", "0901", "t@x.vn", 5, 11, "A", date(2026, 8, 1), date(2026, 8, 31), 40, 20000)
        b = (9, "Chín", "0902", None, 7, 20, "B", date(2026, 9, 1), date(2026, 10, 1), 10, 5000)
        dicts = [reversed_dict(keys, a), reversed_dict(keys, b)]
        as_of = date(2026, 10, 10)
        with patch.object(ra.database, "call_rows", return_value=dicts) as call:
            result = ra.overdue_readers(as_of)
        call.assert_called_once_with("EXEC dbo.sp_BaoCao_QuaHan @NgayBaoCao = ?", (as_of,))
        self.assertEqual(result.rows, [a, b])
        self.assertEqual(result.keys, keys)
        self.assertEqual(len(result.columns), len(keys))
        self.assertIsNone(result.period)
        self.assertEqual(result.title, "Độc giả mượn sách quá hạn tính đến 10/10/2026")
        self.assertEqual(result.summary, "2 độc giả, 2 cuốn quá hạn, tiền phạt tạm tính 25.000 đ")

    def test_overdue_with_start_sets_period(self):
        with patch.object(ra.database, "call_rows", return_value=[]):
            result = ra.overdue_readers(date(2026, 10, 10), date(2026, 10, 1))
        self.assertEqual(result.period, (date(2026, 10, 1), date(2026, 10, 10)))
        self.assertEqual(result.summary, "0 độc giả, 0 cuốn quá hạn, tiền phạt tạm tính 0 đ")

    def test_usage_frequency(self):
        keys = ra._keys(ra.COLUMNS_TANSUAT)
        a = (1, "111", "Sách A", "Văn học", 3, 5, 4)
        b = (2, "222", "Sách B", "Khoa học", 1, 0, 0)
        rng = DateRange.month(2026, 7)
        with patch.object(ra.database, "call_rows",
                          return_value=[reversed_dict(keys, a), reversed_dict(keys, b)]) as call:
            result = ra.usage_frequency(rng)
        call.assert_called_once_with("EXEC dbo.sp_BaoCao_TanSuat @TuNgay = ?, @DenNgay = ?",
                                     (date(2026, 7, 1), date(2026, 7, 31)))
        self.assertEqual(result.rows, [a, b])
        self.assertEqual(result.period, rng.bounds)
        self.assertEqual(result.title, "Tần suất sử dụng sách - 01/07/2026 - 31/07/2026")
        self.assertEqual(result.summary, "5 lượt mượn trên 1 đầu sách; 1 đầu sách không được mượn")

    def test_stock_review(self):
        keys = ra._keys(ra.COLUMNS_XEMXET)
        a = (1, "111", "A", "K1", "V1", date(2024, 1, 1), "Hư hỏng")
        b = (2, "222", "B", "K2", "V2", None, "Không có độc giả mượn")
        rng = DateRange.year(2026)
        with patch.object(ra.database, "call_rows",
                          return_value=[reversed_dict(keys, a), reversed_dict(keys, b)]) as call:
            result = ra.stock_review(rng)
        call.assert_called_once_with("EXEC dbo.sp_BaoCao_SachCanXemXet @TuNgay = ?, @DenNgay = ?",
                                     (date(2026, 1, 1), date(2026, 12, 31)))
        self.assertEqual(result.rows, [a, b])
        self.assertEqual(result.period, rng.bounds)
        self.assertEqual(result.title, "Sách cần xem xét thanh lý - 01/01/2026 - 31/12/2026")
        self.assertEqual(result.summary,
                         "2 cuốn cần xem xét: 1 hư hỏng, 1 không có độc giả mượn")

    def test_period_summary_pivot(self):
        row = {
            "TIENPHATQUAHAN_CUOIKY": 5000, "KY": "01/07/2026 - 31/07/2026",
            "TUNGAY": date(2026, 7, 1), "DENNGAY": datetime(2026, 7, 31, 0, 0),
            "NGAYCHOT": "2026-07-31", "SOPHIEUMUON": 3, "SOLUOTMUON": 6,
            "SODOCGIAMUON": 2, "SOLUOTTRA": 4, "SOLUOTTRATRE": 1,
            "TIENPHATTRATRE": Decimal("20000"), "SOSACHQUAHAN_CUOIKY": 2,
            "SODOCGIAQUAHAN_CUOIKY": 1,
        }
        rng = DateRange.month(2026, 7)
        with patch.object(ra.database, "call_one", return_value=row) as call:
            result = ra.period_summary(rng)
        call.assert_called_once_with("EXEC dbo.sp_ThongKe_TheoKy @TuNgay = ?, @DenNgay = ?",
                                     (date(2026, 7, 1), date(2026, 7, 31)))
        self.assertEqual([label for label, _ in result.rows], list(ra.SUMMARY_LABELS.values()))
        values = dict(result.rows)
        self.assertEqual(values["Từ ngày"], "01/07/2026")
        self.assertEqual(values["Đến ngày"], "31/07/2026")
        self.assertEqual(values["Số liệu quá hạn tính đến"], "31/07/2026")
        self.assertEqual(values["Tiền phạt trả trễ (đ)"], "20.000")
        self.assertEqual(values["Tiền phạt quá hạn chưa thu (đ)"], "5.000")
        self.assertEqual(values["Số lượt mượn sách"], "6")
        self.assertEqual(result.keys, ["CHITIEU", "GIATRI"])
        self.assertEqual(result.period, rng.bounds)

    def test_period_summary_no_row(self):
        with patch.object(ra.database, "call_one", return_value=None):
            result = ra.period_summary(DateRange.month(2026, 7))
        self.assertEqual(result.rows, [])


class ExportCsvTests(unittest.TestCase):
    def test_export_formats_dates_and_money(self):
        keys = ["NGAYMUON", "TIENPHAT", "TENSACH", "LANMUONCUOI"]
        result = ReportResult(
            title="T", columns=["Ngày mượn", "Tiền phạt (đ)", "Tên sách", "Lần mượn cuối"],
            rows=[(datetime(2026, 7, 1, 9, 0), 20000, "Sách A", None)],
            summary="S", keys=keys,
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = ra.export_csv(result, Path(tmp) / "out.csv")
            with path.open(encoding="utf-8-sig", newline="") as handle:
                lines = list(csv.reader(handle))
        self.assertEqual(lines[0], ["T"])
        self.assertEqual(lines[1], ["S"])
        self.assertEqual(lines[3], result.columns)
        self.assertEqual(lines[4], ["01/07/2026", "20.000", "Sách A", ""])


if __name__ == "__main__":
    unittest.main()
