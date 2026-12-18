"""Book validation and SQL Server constraint messages (no database needed)."""

import unittest
from unittest.mock import patch

from book_management.book_actions import BookActions
from database import FK_DELETE_MESSAGE, friendly_message

CHECK_ERROR = Exception(
    "('23000', '[23000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]The INSERT statement "
    "conflicted with the CHECK constraint \"CK_ISBN_SOTRANG\". The conflict occurred in database "
    "\"LibraryManagement\", table \"dbo.ISBN\", column 'SOTRANG'. (547) (SQLExecDirectW)')"
)
INSERT_FK_ERROR = Exception(
    "('23000', '[23000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]The INSERT statement "
    "conflicted with the FOREIGN KEY constraint \"FK_TACGIA_SACH_TACGIA\". The conflict occurred in "
    "database \"LibraryManagement\", table \"dbo.TACGIA\", column 'MATACGIA'. (547) (SQLExecDirectW)')"
)
DELETE_FK_ERROR = Exception(
    "('23000', '[23000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]The DELETE statement "
    "conflicted with the REFERENCE constraint \"FK_SACH_ISBN\". The conflict occurred in database "
    "\"LibraryManagement\", table \"dbo.SACH\", column 'ISBN'. (547) (SQLExecDirectW)')"
)


class ConstraintMessageTests(unittest.TestCase):
    """Error 547 covers CHECK, FK on insert/update and FK on delete."""

    def test_check_violation_is_not_reported_as_a_blocked_delete(self):
        message = friendly_message(CHECK_ERROR)
        self.assertNotIn("xóa", message)
        self.assertIn("không hợp lệ", message)

    def test_missing_parent_row_is_not_reported_as_a_blocked_delete(self):
        message = friendly_message(INSERT_FK_ERROR)
        self.assertNotIn("xóa", message)
        self.assertIn("không tồn tại", message)

    def test_blocked_delete_keeps_its_message(self):
        self.assertEqual(friendly_message(DELETE_FK_ERROR), FK_DELETE_MESSAGE)


class BookValidationTests(unittest.TestCase):
    def title(self, **changes):
        return {"ISBN": "T000000001", "TENSACH": "Sách", "GIA": 1000, "SOTRANG": 100,
                "LANXUATBAN": 1, "KHOSACH": "A5", "NHAXB": "NXB", "NOIDUNG": "Tóm tắt", **changes}

    def test_numbers_must_be_positive(self):
        for field, label in (("SOTRANG", "Số trang"), ("LANXUATBAN", "Lần xuất bản")):
            for value in (0, -1):
                with self.subTest(field=field, value=value):
                    with self.assertRaisesRegex(ValueError, f"{label} phải lớn hơn 0"):
                        BookActions.validate_dau_sach(self.title(**{field: value}))

    def test_text_over_the_column_length_is_rejected(self):
        for field, limit in (("TENSACH", 100), ("KHOSACH", 5), ("NHAXB", 100), ("NOIDUNG", 300)):
            with self.subTest(field=field):
                BookActions.validate_dau_sach(self.title(**{field: "x" * limit}))
                with self.assertRaisesRegex(ValueError, f"tối đa {limit} ký tự"):
                    BookActions.validate_dau_sach(self.title(**{field: "x" * (limit + 1)}))

    def test_optional_numbers_may_be_empty(self):
        clean = BookActions.validate_dau_sach(self.title(SOTRANG=None, LANXUATBAN=None))
        self.assertIsNone(clean["SOTRANG"])

    def test_invalid_title_never_reaches_the_server(self):
        with patch("book_management.book_actions.call_write") as call_write:
            for action in (BookActions.them_dau_sach, BookActions.cap_nhat_dau_sach):
                with self.assertRaises(ValueError):
                    action(self.title(KHOSACH="13x20cm"))
            call_write.assert_not_called()


class CopyTitleChangeTests(unittest.TestCase):
    """sp_Sach_CapNhat refuses to move a copy with loan history to another title (53107)."""

    def test_refusal_reaches_the_user_in_vietnamese(self):
        refusal = Exception(
            "('42000', '[42000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]Cuốn sách đã có "
            "lịch sử mượn/trả nên không thể đổi sang đầu sách khác! (53107) (SQLExecDirectW)')"
        )
        with patch("book_management.book_actions.call_write", side_effect=refusal):
            with self.assertRaisesRegex(ValueError, "^Cuốn sách đã có lịch sử mượn/trả"):
                BookActions.cap_nhat_cuon_sach("S001", "T000000002", 1, 1)


if __name__ == "__main__":
    unittest.main()
