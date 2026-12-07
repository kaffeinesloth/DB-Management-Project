"""Báo cáo thống kê: gọi stored procedure và tiện ích hiển thị.

Toàn bộ SQL nằm trong sql/06_reports.sql dưới dạng stored procedure; module này
chỉ gửi lệnh EXEC và sắp xếp lại kết quả theo danh sách cột cố định.
"""

import calendar
import csv
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import database

MIN_YEAR, MAX_YEAR = 1900, 2078
DATE_FORMAT = "%d/%m/%Y"
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


@dataclass
class ReportResult:
    title: str
    columns: list[str]
    rows: list[tuple]
    summary: str = ""
    period: tuple[date, date] | None = None
    keys: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date

    def __post_init__(self) -> None:
        for value in (self.start, self.end):
            if not isinstance(value, date):
                raise ValueError("Ngày không hợp lệ.")
            if not MIN_YEAR <= value.year <= MAX_YEAR:
                raise ValueError(f"Năm phải từ {MIN_YEAR} đến {MAX_YEAR}.")
        if self.start > self.end:
            raise ValueError("Từ ngày phải nhỏ hơn hoặc bằng đến ngày.")

    @property
    def bounds(self) -> tuple[date, date]:
        return self.start, self.end

    @property
    def label(self) -> str:
        return f"{self.start:{DATE_FORMAT}} - {self.end:{DATE_FORMAT}}"

    def as_of(self, today: date | None = None) -> date:
        """Ngày cuối kỳ, hoặc hôm nay nếu kỳ chưa kết thúc."""
        return min(self.end, today or date.today())

    @classmethod
    def _months(cls, year: int, first_month: int, last_month: int) -> "DateRange":
        if not MIN_YEAR <= year <= MAX_YEAR:
            raise ValueError(f"Năm phải từ {MIN_YEAR} đến {MAX_YEAR}.")
        last_day = calendar.monthrange(year, last_month)[1]
        return cls(date(year, first_month, 1), date(year, last_month, last_day))

    @classmethod
    def month(cls, year: int, month: int) -> "DateRange":
        if not 1 <= month <= 12:
            raise ValueError("Tháng phải từ 1 đến 12.")
        return cls._months(year, month, month)

    @classmethod
    def quarter(cls, year: int, quarter: int) -> "DateRange":
        if not 1 <= quarter <= 4:
            raise ValueError("Quý phải từ 1 đến 4.")
        return cls._months(year, (quarter - 1) * 3 + 1, quarter * 3)

    @classmethod
    def year(cls, year: int) -> "DateRange":
        return cls._months(year, 1, 12)


def parse_date(text: str) -> date:
    """Đọc ngày nhập dạng dd/mm/yyyy."""
    try:
        return datetime.strptime(text.strip(), DATE_FORMAT).date()
    except (ValueError, AttributeError):
        raise ValueError(f"Ngày '{text}' không hợp lệ, nhập theo dạng dd/mm/yyyy.") from None


# Mỗi báo cáo: danh sách (khóa cột của stored procedure, nhãn hiển thị).
COLUMNS_QUAHAN = [
    ("MADG", "Mã ĐG"), ("HOTENDG", "Độc giả"), ("DIENTHOAI", "Điện thoại"),
    ("EMAILDG", "Email"), ("MAPHIEU", "Mã phiếu"), ("MASACH", "Mã sách"),
    ("TENSACH", "Tên sách"), ("NGAYMUON", "Ngày mượn"), ("NGAYHENTRA", "Hạn trả"),
    ("SONGAYQUAHAN", "Số ngày trễ"), ("TIENPHAT", "Tiền phạt (đ)"),
]
COLUMNS_TANSUAT = [
    ("XEPHANG", "Hạng"), ("ISBN", "ISBN"), ("TENSACH", "Tên sách"),
    ("THELOAI", "Thể loại"), ("SOBANSAO", "Số bản"), ("SOLUOTMUON", "Lượt mượn"),
    ("SODOCGIA", "Số độc giả"),
]
COLUMNS_XEMXET = [
    ("MASACH", "Mã sách"), ("ISBN", "ISBN"), ("TENSACH", "Tên sách"), ("KE", "Kệ"),
    ("VITRI", "Vị trí"), ("LANMUONCUOI", "Lần mượn cuối"), ("LYDO", "Lý do"),
]
OVERVIEW_KEYS = [
    "TONGDAUSACH", "TONGCUONSACH", "DANGMUON", "DOCGIAHOATDONG", "SOQUAHAN", "TIENPHATUOCTINH",
]

SUMMARY_LABELS = {
    "KY": "Kỳ báo cáo",
    "TUNGAY": "Từ ngày",
    "DENNGAY": "Đến ngày",
    "NGAYCHOT": "Số liệu quá hạn tính đến",
    "SOPHIEUMUON": "Số phiếu mượn",
    "SOLUOTMUON": "Số lượt mượn sách",
    "SODOCGIAMUON": "Số độc giả mượn",
    "SOLUOTTRA": "Số lượt trả sách",
    "SOLUOTTRATRE": "Số lượt trả trễ",
    "TIENPHATTRATRE": "Tiền phạt trả trễ (đ)",
    "SOSACHQUAHAN_CUOIKY": "Sách quá hạn cuối kỳ",
    "SODOCGIAQUAHAN_CUOIKY": "Độc giả quá hạn cuối kỳ",
    "TIENPHATQUAHAN_CUOIKY": "Tiền phạt quá hạn chưa thu (đ)",
}

_RANGE_ARGS = "@TuNgay = ?, @DenNgay = ?"


def _keys(columns: list[tuple[str, str]]) -> list[str]:
    return [key for key, _ in columns]


def _labels(columns: list[tuple[str, str]]) -> list[str]:
    return [label for _, label in columns]


def _ordered_rows(dicts: list[dict], keys: list[str]) -> list[tuple]:
    return [tuple(d[key] for key in keys) for d in dicts]


def _vnd(amount: int | None) -> str:
    return f"{int(amount or 0):,} đ".replace(",", ".")


def overview() -> dict[str, Any]:
    """Chỉ số tổng quan hiện tại cho các thẻ KPI."""
    row = database.call_one("EXEC dbo.sp_BaoCao_TongQuan") or {}
    return {key: row.get(key) for key in OVERVIEW_KEYS}


def overdue_readers(as_of: date, start: date | None = None) -> ReportResult:
    keys = _keys(COLUMNS_QUAHAN)
    rows = _ordered_rows(
        database.call_rows("EXEC dbo.sp_BaoCao_QuaHan @NgayBaoCao = ?", (as_of,)), keys
    )
    reader_idx, fine_idx = keys.index("MADG"), keys.index("TIENPHAT")
    readers = len({row[reader_idx] for row in rows})
    total_fine = sum(row[fine_idx] or 0 for row in rows)
    return ReportResult(
        title=f"Độc giả mượn sách quá hạn tính đến {as_of:{DATE_FORMAT}}",
        columns=_labels(COLUMNS_QUAHAN),
        keys=keys,
        rows=rows,
        period=(start, as_of) if start else None,
        summary=(
            f"{readers} độc giả, {len(rows)} cuốn quá hạn, "
            f"tiền phạt tạm tính {_vnd(total_fine)}"
        ),
    )


def usage_frequency(rng: DateRange) -> ReportResult:
    keys = _keys(COLUMNS_TANSUAT)
    rows = _ordered_rows(
        database.call_rows(f"EXEC dbo.sp_BaoCao_TanSuat {_RANGE_ARGS}", (rng.start, rng.end)),
        keys,
    )
    loans_idx = keys.index("SOLUOTMUON")
    loans = sum(row[loans_idx] or 0 for row in rows)
    unused = sum(1 for row in rows if not row[loans_idx])
    return ReportResult(
        title=f"Tần suất sử dụng sách - {rng.label}",
        columns=_labels(COLUMNS_TANSUAT),
        keys=keys,
        rows=rows,
        period=rng.bounds,
        summary=(
            f"{loans} lượt mượn trên {len(rows) - unused} đầu sách; "
            f"{unused} đầu sách không được mượn"
        ),
    )


def stock_review(rng: DateRange) -> ReportResult:
    keys = _keys(COLUMNS_XEMXET)
    rows = _ordered_rows(
        database.call_rows(
            f"EXEC dbo.sp_BaoCao_SachCanXemXet {_RANGE_ARGS}", (rng.start, rng.end)
        ),
        keys,
    )
    reason_idx = keys.index("LYDO")
    damaged = sum(1 for row in rows if row[reason_idx] == "Hư hỏng")
    return ReportResult(
        title=f"Sách cần xem xét thanh lý - {rng.label}",
        columns=_labels(COLUMNS_XEMXET),
        keys=keys,
        rows=rows,
        period=rng.bounds,
        summary=(
            f"{len(rows)} cuốn cần xem xét: {damaged} hư hỏng, "
            f"{len(rows) - damaged} không có độc giả mượn"
        ),
    )


def period_summary(rng: DateRange) -> ReportResult:
    row = database.call_one(f"EXEC dbo.sp_ThongKe_TheoKy {_RANGE_ARGS}", (rng.start, rng.end)) or {}
    pivot = [
        (label, format_value(row[key], key))
        for key, label in SUMMARY_LABELS.items()
        if key in row
    ]
    return ReportResult(
        title=f"Thống kê tổng hợp - {rng.label}",
        columns=["Chỉ tiêu", "Giá trị"],
        keys=["CHITIEU", "GIATRI"],
        rows=pivot,
        period=rng.bounds,
    )


def format_value(value, key: str | None = None) -> str:
    """Định dạng giá trị để hiển thị: ngày dd/mm/yyyy, tiền phạt có dấu chấm ngăn cách."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Có" if value else "Không"
    if isinstance(value, (date, datetime)):  # datetime là lớp con của date
        return value.strftime(DATE_FORMAT)
    if isinstance(value, str):
        if _ISO_DATE.match(value):
            try:
                return datetime.strptime(value[:10], "%Y-%m-%d").strftime(DATE_FORMAT)
            except ValueError:
                pass
        return value
    if isinstance(value, (int, Decimal)) and key and "TIENPHAT" in key:
        return f"{int(value):,}".replace(",", ".")
    return str(value)


def export_csv(result: ReportResult, path: str | Path) -> Path:
    """Ghi báo cáo ra CSV UTF-8 có BOM để Excel hiển thị đúng tiếng Việt."""
    path = Path(path)
    keys = result.keys or [None] * len(result.columns)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([result.title])
        if result.summary:
            writer.writerow([result.summary])
        writer.writerow([])
        writer.writerow(result.columns)
        for row in result.rows:
            writer.writerow([format_value(value, key) for value, key in zip(row, keys)])
    return path
