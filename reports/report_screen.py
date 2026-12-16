"""Báo cáo thống kê: thẻ KPI, độc giả quá hạn, tần suất sử dụng sách,
sách cần xem xét thanh lý và thống kê tổng hợp theo khoảng Từ ngày - Đến ngày
(dd/mm/yyyy); Tháng / Quý / Năm chỉ dùng để điền nhanh hai ô ngày."""

from datetime import date
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, Optional

import customtkinter as ctk
import pyodbc

from database import CURRENT_SESSION
from fit_table import Column, FitTable
from reports import report_actions as actions
from reports import report_print


TABS = ("Độc giả quá hạn", "Tần suất sử dụng", "Sách cần xem xét", "Thống kê tổng hợp")
PERIOD_TYPES = ("Tháng", "Quý", "Năm")
KPI_COLOR = "#3B82F6"
ERROR_COLOR = ("#b3261e", "#f2b8b5")
TEXT_COLOR = ("gray10", "gray90")

# How each report column fits the window (see fit_table.py). Keyed by the SP column
# name; columns not listed are fixed width, left-aligned, never cut.
COLUMN_FIT = {
    "HOTENDG": dict(weight=2, min_width=90),
    "EMAILDG": dict(weight=2, min_width=90, optional=True),
    "TENSACH": dict(weight=3, min_width=110),
    "THELOAI": dict(weight=1, min_width=80),
    "VITRI": dict(weight=1, min_width=80),
    "LYDO": dict(weight=2, min_width=100),
    "Chỉ tiêu": dict(weight=1, min_width=200),
    "MADG": dict(align="center"), "MAPHIEU": dict(align="center"),
    "MASACH": dict(align="center"), "KE": dict(align="center"),
    "XEPHANG": dict(align="center"), "SOBANSAO": dict(align="center"),
    "SOLUOTMUON": dict(align="center"), "SODOCGIA": dict(align="center"),
    "SONGAYQUAHAN": dict(align="center"), "TIENPHAT": dict(align="e"),
}


def report_columns(result: actions.ReportResult) -> list[Column]:
    keys = list(result.keys or [])
    columns = []
    for i, label in enumerate(result.columns):
        key = keys[i] if i < len(keys) else None
        fit = COLUMN_FIT.get(key) or COLUMN_FIT.get(label, {})
        columns.append(Column(label, label, **{"align": "w", **fit}))
    return columns


class ReportScreen(ctk.CTkFrame):
    def __init__(self, master, current_user: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(master, fg_color="transparent")
        self.current_user = current_user or CURRENT_SESSION.get("user_info") or {}
        self._result: actions.ReportResult | None = None
        today = date.today()

        self._build_kpi_cards()

        controls = ctk.CTkFrame(self, fg_color="transparent")
        controls.pack(fill="x", padx=12, pady=(4, 6))

        default = actions.DateRange.quarter(today.year, (today.month - 1) // 3 + 1)
        ctk.CTkLabel(controls, text="Từ ngày").pack(side="left", padx=(0, 4))
        self.start_entry = ctk.CTkEntry(controls, width=110, placeholder_text="dd/mm/yyyy")
        self.start_entry.pack(side="left", padx=(0, 8))
        ctk.CTkLabel(controls, text="Đến ngày").pack(side="left", padx=(0, 4))
        self.end_entry = ctk.CTkEntry(controls, width=110, placeholder_text="dd/mm/yyyy")
        self.end_entry.pack(side="left", padx=(0, 12))
        self._set_entries(default)
        for entry in (self.start_entry, self.end_entry):
            entry.bind("<Return>", lambda _event: self.refresh())

        ctk.CTkLabel(controls, text="Điền nhanh:").pack(side="left", padx=(0, 6))
        self.period_type = ctk.CTkSegmentedButton(
            controls, values=list(PERIOD_TYPES), command=self._on_period_type
        )
        self.period_type.set("Quý")
        self.period_type.pack(side="left", padx=(0, 8))

        self.period_value = ctk.CTkOptionMenu(
            controls, width=90, values=["Q1"], command=lambda _value: self._apply_quick_fill()
        )
        self.period_value.pack(side="left", padx=(0, 8))

        years = [str(year) for year in range(today.year - 5, today.year + 2)]
        self.year = ctk.CTkOptionMenu(
            controls, width=90, values=years, command=lambda _value: self._apply_quick_fill()
        )
        self.year.set(str(today.year))
        self.year.pack(side="left", padx=(0, 12))

        ctk.CTkButton(controls, text="Xem báo cáo", width=120, command=self.refresh).pack(
            side="left", padx=(0, 8)
        )

        self._on_period_type("Quý", initial_month=today.month, run=False)

        self.tabs = ctk.CTkTabview(self, command=self.run_report)
        self.tabs.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        self.tables: dict[str, ttk.Treeview] = {}
        self.fits: dict[str, FitTable] = {}
        for name in TABS:
            self.tables[name] = self._make_table(self.tabs.add(name), name)

        # Export and print act on the report shown, so they sit beside its summary line;
        # in the top row they did not fit a 1260 px window.
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=12, pady=(0, 10))
        self.print_button = ctk.CTkButton(
            footer, text="In báo cáo", width=110, state="disabled", command=self.print_report
        )
        self.print_button.pack(side="right")
        self.export_button = ctk.CTkButton(
            footer, text="Xuất CSV", width=110, state="disabled", command=self.export
        )
        self.export_button.pack(side="right", padx=(0, 8))
        self.status = ctk.CTkLabel(footer, text="", anchor="w", justify="left")
        self.status.pack(side="left", fill="x", expand=True, padx=(2, 12))
        self.status.bind("<Configure>", lambda e: self.status.configure(wraplength=max(200, e.width)))

        self.after(50, self.refresh)

    # ----- KPI cards --------------------------------------------------------

    def _build_kpi_cards(self) -> None:
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=6, pady=(10, 4))
        titles = (
            "Tổng đầu sách (ISBN)",
            "Cuốn sách (kho / đang mượn)",
            "Độc giả đang hoạt động",
            "Sách quá hạn hôm nay (phạt)",
        )
        self.kpi_values: list[ctk.CTkLabel] = []
        for column, title in enumerate(titles):
            row.grid_columnconfigure(column, weight=1)
            card = ctk.CTkFrame(
                row, corner_radius=10, border_width=2, border_color=KPI_COLOR,
                fg_color=("#F3F4F6", "#1F2937"),
            )
            card.grid(row=0, column=column, padx=6, pady=4, sticky="ew")
            ctk.CTkLabel(card, text=title, font=ctk.CTkFont(size=12), text_color="#9CA3AF").pack(
                padx=12, pady=(10, 2), anchor="w"
            )
            value = ctk.CTkLabel(card, text="-", font=ctk.CTkFont(size=18, weight="bold"))
            value.pack(padx=12, pady=(0, 10), anchor="w")
            self.kpi_values.append(value)

    def _load_kpis(self) -> None:
        data = actions.overview()
        fine = f"{actions.format_value(data['TIENPHATUOCTINH'], 'TIENPHAT')} đ"
        texts = (
            str(data["TONGDAUSACH"]),
            f"{data['TONGCUONSACH']} / {data['DANGMUON']}",
            f"{data['DOCGIAHOATDONG']} thẻ",
            f"{data['SOQUAHAN']} cuốn ({fine})",
        )
        for label, text in zip(self.kpi_values, texts):
            label.configure(text=text)

    # ----- period selection -------------------------------------------------

    def _on_period_type(self, value: str, initial_month: int | None = None, run: bool = True) -> None:
        month = initial_month or date.today().month
        if value == "Tháng":
            self.period_value.configure(values=[str(m) for m in range(1, 13)], state="normal")
            self.period_value.set(str(month))
        elif value == "Quý":
            self.period_value.configure(values=[f"Q{q}" for q in range(1, 5)], state="normal")
            self.period_value.set(f"Q{(month - 1) // 3 + 1}")
        else:
            self.period_value.configure(values=["-"], state="disabled")
            self.period_value.set("-")
        if run:
            self._apply_quick_fill()

    def _set_entries(self, rng: actions.DateRange) -> None:
        for entry, day in ((self.start_entry, rng.start), (self.end_entry, rng.end)):
            entry.delete(0, "end")
            entry.insert(0, f"{day:%d/%m/%Y}")

    def _apply_quick_fill(self) -> None:
        """Điền nhanh Từ ngày / Đến ngày theo tháng, quý hoặc năm rồi chạy báo cáo."""
        year = int(self.year.get())
        kind = self.period_type.get()
        if kind == "Tháng":
            rng = actions.DateRange.month(year, int(self.period_value.get()))
        elif kind == "Quý":
            rng = actions.DateRange.quarter(year, int(self.period_value.get().lstrip("Q")))
        else:
            rng = actions.DateRange.year(year)
        self._set_entries(rng)
        self.run_report()

    def selected_range(self) -> actions.DateRange | None:
        """Đọc hai ô ngày (dd/mm/yyyy); báo lỗi và trả về None nếu không hợp lệ."""
        try:
            start = actions.parse_date(self.start_entry.get())
            end = actions.parse_date(self.end_entry.get())
            return actions.DateRange(start, end)
        except ValueError as error:
            messagebox.showerror("Lỗi ngày", str(error), parent=self)
            return None

    # ----- table ------------------------------------------------------------

    def _make_table(self, parent, name: str) -> ttk.Treeview:
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.pack(fill="both", expand=True)
        table = ttk.Treeview(frame, show="headings")
        vertical = ttk.Scrollbar(frame, orient="vertical", command=table.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=table.xview)
        table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        table.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        frame.grid_rowconfigure(0, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        self.fits[name] = FitTable(table, horizontal)
        return table

    def _fill_table(self, name: str, result: actions.ReportResult) -> None:
        fit = self.fits[name]
        fit.set_columns(report_columns(result))
        keys = list(result.keys or [])
        for index, row in enumerate(result.rows):
            fit.insert(str(index), [
                actions.format_value(value, keys[i] if i < len(keys) else None)
                for i, value in enumerate(row)
            ])
        fit.refit()

    # ----- actions ----------------------------------------------------------

    def refresh(self) -> None:
        """Reload the KPI cards and the report on the open tab."""
        try:
            self._load_kpis()
        except (pyodbc.Error, RuntimeError, ValueError) as error:
            self._show_error(f"Không tải được số liệu tổng quan: {error}")
            return
        self.run_report()

    def run_report(self) -> None:
        tab = self.tabs.get()
        try:
            rng = self.selected_range()
            if rng is None:
                return
            if tab == TABS[0]:
                result = actions.overdue_readers(rng.as_of(), rng.start)
            elif tab == TABS[1]:
                result = actions.usage_frequency(rng)
            elif tab == TABS[2]:
                result = actions.stock_review(rng)
            else:
                result = actions.period_summary(rng)
        except ValueError as error:
            self._show_error(str(error))
            return
        except (pyodbc.Error, RuntimeError) as error:
            self._show_error(f"Không tải được báo cáo: {error}")
            return

        self._result = result
        self._fill_table(tab, result)
        self.export_button.configure(state="normal")
        self.print_button.configure(state="normal")
        text = result.title + (f"  -  {result.summary}" if result.summary else "")
        if not result.rows:
            text += "  -  không có dữ liệu"
        self.status.configure(text=text, text_color=TEXT_COLOR)

    def export(self) -> None:
        if self._result is None:
            return
        default_name = self._result.title.replace("/", "-").replace(" ", "_") + ".csv"
        path = filedialog.asksaveasfilename(
            parent=self,
            defaultextension=".csv",
            initialfile=default_name,
            filetypes=[("Tệp CSV", "*.csv")],
        )
        if not path:
            return
        try:
            saved = actions.export_csv(self._result, path)
        except OSError as error:
            self._show_error(f"Không lưu được tệp: {error}")
            return
        self.status.configure(text=f"Đã lưu {saved}", text_color=TEXT_COLOR)

    def print_report(self) -> None:
        """Mở bản in A4 (tiêu đề, STT, ngày lập tại TP.HCM, người lập) trong trình duyệt."""
        if self._result is None:
            return
        user = self.current_user or {}
        creator = user.get("HoTen") or user.get("LoginName") or ""
        try:
            path = report_print.open_print_preview(self._result, creator, user.get("MANV"))
        except OSError as error:
            self._show_error(f"Không tạo được bản in: {error}")
            return
        self.status.configure(
            text=f"Đã mở bản in trong trình duyệt (Ctrl+P để in / lưu PDF): {path}",
            text_color=TEXT_COLOR,
        )

    def _show_error(self, message: str) -> None:
        self._result = None
        self.export_button.configure(state="disabled")
        self.print_button.configure(state="disabled")
        self.status.configure(text=message, text_color=ERROR_COLOR)
