import tkinter as tk
import unittest
from tkinter import ttk

from book_management.book_screen import COPY_COLUMNS, money, shelf
from fit_table import ELLIPSIS, Column, FitTable, elide, plan_widths


def char_width(text):          # 10 px per character keeps the arithmetic readable
    return 10 * len(text)


class ElideTests(unittest.TestCase):
    def test_text_that_fits_is_unchanged(self):
        self.assertEqual(elide("Mắt biếc", 80, char_width), "Mắt biếc")

    def test_long_text_is_cut_with_ellipsis_inside_the_width(self):
        cut = elide("Cho tôi xin một vé đi tuổi thơ", 100, char_width)
        self.assertTrue(cut.endswith(ELLIPSIS))
        self.assertLessEqual(char_width(cut), 100)
        self.assertTrue("Cho tôi xin một vé đi tuổi thơ".startswith(cut[:-1]))

    def test_no_room_leaves_only_the_ellipsis(self):
        self.assertEqual(elide("Sapiens", 5, char_width), ELLIPSIS)


class PlanWidthsTests(unittest.TestCase):
    COLUMNS = (
        Column("CODE", "Mã"),
        Column("EXTRA", "ISBN", optional=True),
        Column("NAME", "Tên", weight=3, min_width=100),
        Column("AUTHOR", "Tác giả", weight=1, min_width=50),
        Column("PRICE", "Giá"),
    )
    NATURAL = {"CODE": 80, "EXTRA": 100, "NAME": 300, "AUTHOR": 150, "PRICE": 70}

    def test_wide_table_shows_everything_in_full_and_fills_the_width(self):
        visible, widths = plan_widths(self.COLUMNS, self.NATURAL, 900)
        self.assertEqual(visible, ["CODE", "EXTRA", "NAME", "AUTHOR", "PRICE"])
        self.assertEqual(sum(widths.values()), 900)
        for key, natural in self.NATURAL.items():
            self.assertGreaterEqual(widths[key], natural)

    def test_narrow_table_keeps_fixed_columns_whole_and_squeezes_text(self):
        visible, widths = plan_widths(self.COLUMNS, self.NATURAL, 450)
        self.assertEqual(sum(widths.values()), 450)
        self.assertEqual((widths["CODE"], widths["PRICE"]), (80, 70))
        self.assertLess(widths["NAME"], 300)
        self.assertGreaterEqual(widths["NAME"], 100)

    def test_optional_column_is_dropped_only_when_minimums_do_not_fit(self):
        visible, _ = plan_widths(self.COLUMNS, self.NATURAL, 450)
        self.assertIn("EXTRA", visible)                      # 80+100+100+50+70 = 400 fits
        visible, widths = plan_widths(self.COLUMNS, self.NATURAL, 380)
        self.assertNotIn("EXTRA", visible)
        self.assertNotIn("EXTRA", widths)
        self.assertEqual(sum(widths.values()), 380)

    def test_short_flexible_column_takes_only_what_it_needs(self):
        natural = dict(self.NATURAL, AUTHOR=60)
        _, widths = plan_widths(self.COLUMNS, natural, 600)
        self.assertEqual(widths["AUTHOR"], 60)
        self.assertEqual(sum(widths.values()), 600)


class AllFixedTests(unittest.TestCase):
    def test_last_column_takes_leftover_when_nothing_can_stretch(self):
        columns = (Column("A", "A"), Column("B", "B"))
        visible, widths = plan_widths(columns, {"A": 100, "B": 50}, 400)
        self.assertEqual(widths, {"A": 100, "B": 300})


class FormattingTests(unittest.TestCase):
    def test_money_uses_vietnamese_thousands_separator(self):
        self.assertEqual(money(1250000), "1.250.000")
        self.assertEqual(money(None), "0")

    def test_shelf_keeps_only_the_shelf_code(self):
        self.assertEqual(shelf("Kệ A1 - Tầng 1 - Khu A"), "A1")
        self.assertEqual(shelf(None), "")


class FitTableWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as error:
            raise unittest.SkipTest(f"Tk unavailable: {error}")
        cls.root.geometry("+-3000+0")      # mapped (hit-testing needs it) but off-screen

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.build(601)                       # the table's width in the default 1260x740 window

    def build(self, width):
        self.frame = tk.Frame(self.root, width=width, height=200)
        self.frame.grid_propagate(False)
        self.frame.grid_columnconfigure(0, weight=1)
        self.frame.grid()
        self.tree = ttk.Treeview(self.frame, show="headings")
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.hsb = ttk.Scrollbar(self.frame, orient="horizontal")
        self.hsb.grid(row=1, column=0, sticky="ew")
        self.table = FitTable(self.tree, self.hsb)
        self.table.set_columns(COPY_COLUMNS)
        self.table.insert("S0003", ("S0003", "9786041002", "Cho tôi xin một vé đi tuổi thơ", "Văn học",
                                    "Nguyễn Nhật Ánh", "A1", "85.000", "Sẵn sàng"),
                          tips={"KE": "Kệ A1 - Tầng 1 - Khu A"})
        self.root.update()
        self.table.refit()

    def tearDown(self):
        self.frame.destroy()

    def shown(self, key):
        visible = list(self.tree.cget("displaycolumns"))
        return str(self.tree.item("S0003", "values")[[c.key for c in COPY_COLUMNS].index(key)]) \
            if key in visible else None

    def test_columns_fill_the_table_without_a_sideways_scrollbar(self):
        visible = self.tree.cget("displaycolumns")
        total = sum(self.tree.column(key, "width") for key in visible)
        self.assertEqual(total, self.tree.winfo_width())
        self.assertEqual(self.hsb.grid_info(), {})

    def test_dragging_a_column_border_does_not_resize_columns(self):
        visible = list(self.tree.cget("displaycolumns"))
        before = [self.tree.column(key, "width") for key in visible]
        border = before[0]                            # right edge of the first column
        self.assertEqual(self.tree.identify_region(border, 5), "separator")
        self.tree.event_generate("<Button-1>", x=border, y=5)
        self.tree.event_generate("<B1-Motion>", x=border + 150, y=5)
        self.tree.event_generate("<ButtonRelease-1>", x=border + 150, y=5)
        self.root.update()
        self.assertEqual([self.tree.column(key, "width") for key in visible], before)

    def test_too_narrow_overflows_with_scrollbar_instead_of_hiding_more(self):
        self.frame.destroy()
        self.build(420)
        self.assertNotIn("ISBN", self.tree.cget("displaycolumns"))
        self.assertEqual(self.shown("TRANGTHAI"), "Sẵn sàng")
        self.assertNotEqual(self.hsb.grid_info(), {})

    def test_fixed_cells_are_whole_and_long_text_shows_on_hover(self):
        self.assertEqual(self.shown("MASACH"), "S0003")
        self.assertEqual(self.shown("TRANGTHAI"), "Sẵn sàng")
        self.assertTrue(self.shown("TENSACH").endswith(ELLIPSIS))
        self.assertEqual(self.table.tip_for("S0003", "TENSACH"), "Cho tôi xin một vé đi tuổi thơ")
        self.assertEqual(self.table.tip_for("S0003", "MASACH"), "")
        self.assertEqual(self.table.tip_for("S0003", "KE"), "Kệ A1 - Tầng 1 - Khu A")


if __name__ == "__main__":
    unittest.main()
