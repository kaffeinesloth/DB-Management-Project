"""Unit tests for fast, deterministic SQL Server authentication."""

import unittest
from unittest.mock import Mock, patch

import pyodbc

import database


class DatabaseAuthenticationTests(unittest.TestCase):
    def tearDown(self):
        database.clear_session()

    @patch("database.pyodbc.connect")
    @patch("database.pyodbc.drivers")
    def test_connection_uses_one_preferred_installed_driver(
        self, mock_drivers, mock_connect
    ):
        mock_drivers.return_value = [
            "SQL Server",
            "ODBC Driver 18 for SQL Server",
            "ODBC Driver 17 for SQL Server",
        ]
        expected_connection = Mock()
        mock_connect.return_value = expected_connection

        result = database.get_connection(
            "employee", "secret", server="localhost,1433", database="LibraryManagement"
        )

        # get_connection wraps the raw connection so `with` also closes it.
        self.assertIsInstance(result, database.ManagedConnection)
        self.assertIs(result._raw_conn, expected_connection)
        mock_connect.assert_called_once()
        connection_string = mock_connect.call_args.args[0]
        self.assertIn("DRIVER={ODBC Driver 18 for SQL Server}", connection_string)

    @patch("database.pyodbc.connect")
    @patch("database.pyodbc.drivers")
    def test_driver_compatibility_error_uses_next_installed_driver(
        self, mock_drivers, mock_connect
    ):
        mock_drivers.return_value = [
            "ODBC Driver 18 for SQL Server",
            "ODBC Driver 17 for SQL Server",
        ]
        expected_connection = Mock()
        mock_connect.side_effect = [
            pyodbc.Error("08001", "Encryption not supported on the client"),
            expected_connection,
        ]

        result = database.get_connection("employee", "secret")

        # get_connection wraps the raw connection so `with` also closes it.
        self.assertIsInstance(result, database.ManagedConnection)
        self.assertIs(result._raw_conn, expected_connection)
        self.assertEqual(mock_connect.call_count, 2)

    @patch("database.pyodbc.connect")
    @patch("database.pyodbc.drivers")
    def test_login_failure_does_not_retry_another_driver(
        self, mock_drivers, mock_connect
    ):
        mock_drivers.return_value = [
            "ODBC Driver 18 for SQL Server",
            "ODBC Driver 17 for SQL Server",
        ]
        mock_connect.side_effect = pyodbc.Error("28000", "Login failed (18456)")

        with self.assertRaises(pyodbc.Error):
            database.get_connection("wrong-user", "wrong-password")

        mock_connect.assert_called_once()

    @patch("database.get_connection")
    def test_invalid_credentials_stop_after_first_attempt(self, mock_get_connection):
        mock_get_connection.side_effect = pyodbc.Error(
            "28000", "[Microsoft][ODBC Driver 18 for SQL Server]Login failed (18456)"
        )

        with self.assertRaisesRegex(ValueError, "không chính xác"):
            database.dang_nhap_he_thong("wrong-user", "wrong-password")

        mock_get_connection.assert_called_once_with(
            "wrong-user",
            "wrong-password",
            server=database.SERVER_NAME,
            database=database.DATABASE_NAME,
        )

    @patch("database.get_connection")
    def test_valid_employee_account_returns_verified_identity(self, mock_get_connection):
        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.fetchone.return_value = (
            "nv_huong", "1", "THUTHU", 1, "Nguyễn Hương",
            "huong@example.com", "Thủ thư",
        )
        mock_get_connection.return_value = connection

        result = database.dang_nhap_he_thong("nv_huong", "123456")

        self.assertEqual(result["MANV"], 1)
        self.assertEqual(result["RoleName"], "THUTHU")
        cursor.execute.assert_called_once_with("EXEC dbo.sp_LayThongTinHienTai")
        connection.close.assert_called_once()

    @patch("database.get_connection")
    def test_shared_reader_account_returns_docgia_identity(self, mock_get_connection):
        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.fetchone.return_value = (
            "docgia", "shared_docgia", "DOCGIA", None,
            "Độc giả tra cứu", "", "Độc giả",
        )
        mock_get_connection.return_value = connection

        result = database.dang_nhap_he_thong("docgia", "123456")

        self.assertIsNone(result["MANV"])
        self.assertEqual(result["RoleName"], "DOCGIA")
        self.assertEqual(result["VaiTro"], "Độc giả")

    @patch("database.get_connection")
    def test_docgia_role_rejects_another_login_name(self, mock_get_connection):
        connection = Mock()
        connection.cursor.return_value.fetchone.return_value = (
            "impostor", "shared_docgia", "DOCGIA", None,
            "Độc giả tra cứu", "", "Độc giả",
        )
        mock_get_connection.return_value = connection

        with self.assertRaisesRegex(ValueError, "dùng chung không hợp lệ"):
            database.dang_nhap_he_thong("impostor", "123456")

    @patch("database.get_connection")
    def test_unlinked_account_is_rejected(self, mock_get_connection):
        connection = Mock()
        connection.cursor.return_value.fetchone.return_value = None
        mock_get_connection.return_value = connection

        with self.assertRaisesRegex(ValueError, "liên kết"):
            database.dang_nhap_he_thong("orphan_login", "123456")

        connection.close.assert_called_once()

    @patch("database.get_connection")
    def test_mismatched_employee_mapping_is_rejected(self, mock_get_connection):
        connection = Mock()
        connection.cursor.return_value.fetchone.return_value = (
            "orphan_login", "orphan_login", "THUTHU", 1,
            "Nguyễn Hương", "huong@example.com", "Thủ thư",
        )
        mock_get_connection.return_value = connection

        with self.assertRaisesRegex(ValueError, "liên kết"):
            database.dang_nhap_he_thong("orphan_login", "123456")

    @patch("database.get_connection")
    def test_unknown_role_is_rejected(self, mock_get_connection):
        connection = Mock()
        connection.cursor.return_value.fetchone.return_value = (
            "employee", "1", "db_owner", 1, "Nguyễn Hương",
            "huong@example.com", "Thủ thư",
        )
        mock_get_connection.return_value = connection

        with self.assertRaisesRegex(ValueError, "nhóm quyền"):
            database.dang_nhap_he_thong("employee", "123456")

    @patch("database.get_connection")
    def test_service_account_is_rejected(self, mock_get_connection):
        connection = Mock()
        mock_get_connection.return_value = connection

        with self.assertRaisesRegex(ValueError, "không được phép"):
            database.dang_nhap_he_thong("library_app", "secret")

        connection.cursor.assert_not_called()
        connection.close.assert_called_once()


class ForgotPasswordTests(unittest.TestCase):
    def test_validation_rejects_invalid_inputs(self):
        with self.assertRaisesRegex(ValueError, "tên đăng nhập"):
            database.quen_mat_khau_nhan_vien("   ", "a@b.com", "0923000004", "123456", "123456")

        with self.assertRaisesRegex(ValueError, "email"):
            database.quen_mat_khau_nhan_vien("nv_nam", "not-an-email", "0923000004", "123456", "123456")

        with self.assertRaisesRegex(ValueError, "Số điện thoại"):
            database.quen_mat_khau_nhan_vien("nv_nam", "a@b.com", "12345", "123456", "123456")

        with self.assertRaisesRegex(ValueError, "6 đến 128"):
            database.quen_mat_khau_nhan_vien("nv_nam", "a@b.com", "0923000004", "12345", "12345")

        with self.assertRaisesRegex(ValueError, "không khớp"):
            database.quen_mat_khau_nhan_vien("nv_nam", "a@b.com", "0923000004", "123456", "654321")

    @patch.object(database, "APP_DB_PASSWORD", "")
    def test_missing_service_password_raises_runtime_error(self):
        with self.assertRaisesRegex(RuntimeError, "APP_DB_PASSWORD"):
            database.quen_mat_khau_nhan_vien(
                "nv_nam", "nam@library.local", "0923000004", "newpass1", "newpass1"
            )

    @patch.object(database, "APP_DB_USER", "library_app")
    @patch.object(database, "APP_DB_PASSWORD", "dummy_service_pwd")
    @patch("database.get_connection")
    def test_business_error_maps_to_value_error(self, mock_get_connection):
        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.execute.side_effect = pyodbc.Error(
            "42000",
            "[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]"
            "Thông tin tên đăng nhập, email hoặc số điện thoại không khớp với hồ sơ nhân viên. (51064) (SQLExecDirectW)",
        )
        mock_get_connection.return_value = connection

        with self.assertRaisesRegex(ValueError, "không khớp"):
            database.quen_mat_khau_nhan_vien(
                "nv_nam", "wrong@library.local", "0923000004", "newpass1", "newpass1"
            )

        connection.rollback.assert_called_once()
        connection.close.assert_called_once()

    @patch.object(database, "APP_DB_USER", "library_app")
    @patch.object(database, "APP_DB_PASSWORD", "dummy_service_pwd")
    @patch("database.get_connection")
    def test_success_executes_procedure_and_commits(self, mock_get_connection):
        connection = Mock()
        cursor = connection.cursor.return_value
        mock_get_connection.return_value = connection

        database.quen_mat_khau_nhan_vien(
            " nv_nam ", "nam.pham@library.local", "0923000004", "newpass1", "newpass1"
        )

        mock_get_connection.assert_called_once_with(
            "library_app",
            "dummy_service_pwd",
            server=database.SERVER_NAME,
            database=database.DATABASE_NAME,
        )
        cursor.execute.assert_called_once_with(
            "EXEC dbo.sp_QuenMatKhauNhanVien @LoginName=?, @Email=?, @DienThoai=?, @NewPassword=?",
            "nv_nam",
            "nam.pham@library.local",
            "0923000004",
            "newpass1",
        )
        connection.commit.assert_called_once()
        connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
