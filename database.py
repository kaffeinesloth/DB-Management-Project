"""Quản lý kết nối SQL Server và phiên làm việc của người dùng."""

import os
import re
from typing import Optional, Dict, Any, List, Sequence, Set, Tuple
import pyodbc

from pathlib import Path

try:  # python-dotenv là tùy chọn; Docker/compose vẫn dùng biến môi trường thường.
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

# Tắt connection pooling để phiên TCP của SQL Login đóng ngay lập tức khi đăng xuất / kết thúc truy vấn,
# tránh giữ zombie session trong sys.dm_exec_sessions làm kẹt sp_XoaTaiKhoanNhanVien (lỗi 51014).
pyodbc.pooling = False

# Tải cấu hình từ file .env nếu có
_env_path = Path(__file__).resolve().parent / ".env"
if load_dotenv is not None and _env_path.exists():
    load_dotenv(_env_path)

# Cấu hình mặc định khớp với compose.yaml, chỉ bind SQL Server vào IPv4 loopback.
MSSQL_PORT = os.environ.get("MSSQL_PORT", "1433")
SERVER_NAME = os.environ.get("DB_HOST", f"127.0.0.1,{MSSQL_PORT}")
DATABASE_NAME = os.environ.get("DB_NAME", "LibraryManagement")
APP_DB_USER = os.environ.get("APP_DB_USER", "library_app")
APP_DB_PASSWORD = os.environ.get("APP_DB_PASSWORD", "")

PREFERRED_ODBC_DRIVERS = (
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
    "SQL Server",
)

VALID_EMPLOYEE_ROLES = {"THUTHU", "QUANLY"}
SHARED_READER_ROLE = "DOCGIA"
NON_EMPLOYEE_LOGINS = {"sa", "library_app"}

# Thông tin phiên đăng nhập hiện tại (Lưu sau khi xác thực thành công)
CURRENT_SESSION: Dict[str, Any] = {
    "login_name": "",
    "password": "",
    "user_info": None,
    "active_server": SERVER_NAME,
    "active_db": DATABASE_NAME
}

# Tương thích với khai báo trên nhánh main
connection: Any = None
_ACTIVE_CONNECTIONS: Set["ManagedConnection"] = set()


class ManagedConnection:
    """Bọc pyodbc.Connection để tự động gọi close() khi thoát khối `with`.

    Trong pyodbc chuẩn, `with conn:` chỉ commit/rollback chứ KHÔNG gọi `conn.close()`,
    khiến phiên TCP vẫn mở trên SQL Server sau khi đăng xuất.
    """

    def __init__(self, raw_conn: pyodbc.Connection) -> None:
        object.__setattr__(self, "_raw_conn", raw_conn)
        object.__setattr__(self, "_closed", False)
        _ACTIVE_CONNECTIONS.add(self)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw_conn, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._raw_conn, name, value)

    def __enter__(self) -> "ManagedConnection":
        self._raw_conn.__enter__()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> Any:
        try:
            return self._raw_conn.__exit__(exc_type, exc_val, exc_tb)
        finally:
            self.close()

    def close(self) -> None:
        _ACTIVE_CONNECTIONS.discard(self)
        if not self._closed:
            object.__setattr__(self, "_closed", True)
            try:
                self._raw_conn.close()
            except pyodbc.Error:
                pass


def clear_session() -> None:
    """Đóng toàn bộ kết nối đang mở và xóa thông tin phiên làm việc khỏi bộ nhớ."""
    global connection
    for active_conn in list(_ACTIVE_CONNECTIONS):
        active_conn.close()
    _ACTIVE_CONNECTIONS.clear()

    if connection is not None:
        try:
            connection.close()
        except pyodbc.Error:
            pass
        connection = None

    CURRENT_SESSION.update({
        "login_name": "",
        "password": "",
        "user_info": None,
        "active_server": SERVER_NAME,
        "active_db": DATABASE_NAME,
    })


def odbc_quote(value: str) -> str:
    """Quote one ODBC connection-string value: {value} with '}' doubled.

    Without quoting, a password such as ``x;Trusted_Connection=yes`` would add a
    new attribute to the connection string (connection-string injection) and
    could switch the login to Windows authentication.
    """
    return "{" + str(value).replace("}", "}}") + "}"


def build_connection_string(
    uid: str,
    pwd: str,
    driver: str = "ODBC Driver 18 for SQL Server",
    server: Optional[str] = None,
    database: Optional[str] = None
) -> str:
    """Tạo chuỗi kết nối SQL Server Authentication (mọi giá trị đều được quote an toàn)."""
    srv = server or CURRENT_SESSION.get("active_server") or SERVER_NAME
    db = database or CURRENT_SESSION.get("active_db") or DATABASE_NAME
    return (
        f"DRIVER={odbc_quote(driver)};"
        f"SERVER={odbc_quote(srv)};"
        f"DATABASE={odbc_quote(db)};"
        f"UID={odbc_quote(uid)};"
        f"PWD={odbc_quote(pwd)};"
        "TrustServerCertificate=yes;"
    )


def _get_sql_server_drivers() -> list[str]:
    """Return installed SQL Server drivers in preferred order."""
    installed = set(pyodbc.drivers())
    drivers = [driver for driver in PREFERRED_ODBC_DRIVERS if driver in installed]
    if not drivers:
        raise RuntimeError("Không tìm thấy ODBC Driver phù hợp để kết nối SQL Server!")
    return drivers


def _is_login_error(error: pyodbc.Error) -> bool:
    message = str(error).lower()
    return "18456" in message or "login failed" in message


def _is_driver_compatibility_error(error: pyodbc.Error) -> bool:
    """Identify local driver/TLS failures where another installed driver may work."""
    message = str(error).lower()
    return any(
        marker in message
        for marker in (
            "encryption not supported",
            "ssl security error",
            "seccreatecredentials",
            "tls",
        )
    )


def get_connection(
    uid: Optional[str] = None, 
    pwd: Optional[str] = None,
    server: Optional[str] = None,
    database: Optional[str] = None
) -> pyodbc.Connection:
    """
    Mở kết nối tới SQL Server bằng tài khoản của phiên làm việc hiện tại,
    hoặc tài khoản truyền vào. Tự động tương thích ODBC Driver 18/17.
    Tuyệt đối không hardcode mật khẩu quản trị sa trong mã nguồn.
    """
    user_id = uid if uid else CURRENT_SESSION.get("login_name")
    password = pwd if pwd else CURRENT_SESSION.get("password")

    if not user_id or not password:
        raise ValueError("Chưa có phiên làm việc! Vui lòng đăng nhập vào hệ thống.")

    target_srv = server or CURRENT_SESSION.get("active_server") or SERVER_NAME
    target_db = database or CURRENT_SESSION.get("active_db") or DATABASE_NAME

    last_error = None
    for driver in _get_sql_server_drivers():
        try:
            conn_str = build_connection_string(
                user_id, password, driver, target_srv, target_db
            )
            conn = ManagedConnection(pyodbc.connect(conn_str, timeout=3))
            global connection
            connection = conn
            return conn
        except pyodbc.Error as err:
            # Invalid credentials are definitive. Never retry them with another
            # driver, because that only delays the same rejection.
            if _is_login_error(err):
                raise
            last_error = err
            if not _is_driver_compatibility_error(err):
                raise

    if last_error:
        raise last_error
    raise RuntimeError("Không tìm thấy ODBC Driver phù hợp để kết nối SQL Server!")


def dang_nhap_he_thong(login_name: str, password: str) -> Dict[str, Any]:
    """
    Xác thực đăng nhập trực tiếp qua SQL Server Authentication:
    1. Kết nối vào SQL Server bằng đúng login_name và password của người dùng.
       Ưu tiên máy chủ / CSDL đã cấu hình (.env), sai mật khẩu thì báo lỗi ngay.
    2. Nếu SQL Server xác thực thành công -> gọi sp_LayThongTinHienTai.
       SQL Server tự lấy ORIGINAL_LOGIN(), không tin tên đăng nhập do client gửi.
    3. Cập nhật vào CURRENT_SESSION để các truy vấn nghiệp vụ sau thực hiện dưới đúng quyền này.
    """
    login_clean = login_name.strip()
    # Passwords may legally contain leading/trailing spaces, so do not trim it.
    pwd_clean = password

    if not login_clean or not pwd_clean:
        raise ValueError("Vui lòng nhập đầy đủ tên đăng nhập và mật khẩu!")

    # Thử máy chủ đã cấu hình (.env / DB_HOST) trước. Sai mật khẩu là kết quả dứt khoát:
    # báo lỗi ngay, không thử tiếp máy chủ khác. Chỉ khi máy chủ không kết nối được
    # mới thử các cấu hình cục bộ cũ (SQLEXPRESS / QLTV) của nhóm.
    candidate_servers = list(dict.fromkeys([
        (SERVER_NAME, DATABASE_NAME),
        ("localhost,1433", "LibraryManagement"),
        ("localhost,14333", "LibraryManagement"),
        (r"localhost\SQLEXPRESS", "LibraryManagement"),
        (r"localhost\SQLEXPRESS", "QLTV"),
    ]))

    conn = None
    last_error: Optional[BaseException] = None
    active_srv = None
    active_db = None

    for srv, db in candidate_servers:
        try:
            conn = get_connection(login_clean, pwd_clean, server=srv, database=db)
            active_srv, active_db = srv, db
            break
        except pyodbc.Error as err:
            if _is_login_error(err):
                raise ValueError(
                    "Tên đăng nhập hoặc mật khẩu SQL Server không chính xác!"
                ) from None
            last_error = err

    if conn is None:
        raise RuntimeError(
            f"Không thể kết nối đến SQL Server ({SERVER_NAME}). "
            "Vui lòng đảm bảo dịch vụ SQL Server đang hoạt động!"
        ) from last_error

    try:
        if login_clean.casefold() in NON_EMPLOYEE_LOGINS:
            raise ValueError("Tài khoản này không được phép đăng nhập ứng dụng.")

        cursor = conn.cursor()
        try:
            cursor.execute("EXEC dbo.sp_LayThongTinHienTai")
            row = cursor.fetchone()
        except pyodbc.Error as error:
            raise RuntimeError(
                "Không thể tải thông tin và quyền của nhân viên."
            ) from error

        if not row:
            raise ValueError(
                "Tài khoản chưa được liên kết với nhân viên hợp lệ."
            )

        database_user = str(row[1] or "").strip()
        role_name = str(row[2] or "").strip().upper()

        if role_name == SHARED_READER_ROLE:
            # The teacher requires one shared, SELECT-only catalogue account.
            # It is not linked to NHANVIEN and must use the exact dedicated
            # login/database-user identity so no arbitrary principal can enter.
            if (
                login_clean.casefold() != "docgia"
                or database_user.casefold() != "shared_docgia"
            ):
                raise ValueError("Tài khoản độc giả dùng chung không hợp lệ.")
            employee_id = None
        else:
            try:
                employee_id = int(row[3])
            except (TypeError, ValueError) as error:
                raise ValueError(
                    "Tài khoản chưa được liên kết với nhân viên hợp lệ."
                ) from error

            # Valid employee database users are deliberately named with MANV.
            if employee_id <= 0 or database_user != str(employee_id):
                raise ValueError(
                    "Tài khoản chưa được liên kết với nhân viên hợp lệ."
                )

        if role_name not in VALID_EMPLOYEE_ROLES | {SHARED_READER_ROLE}:
            raise ValueError("Tài khoản không có nhóm quyền hợp lệ.")

        vai_tro = {
            "QUANLY": "Quản lý",
            "THUTHU": "Thủ thư",
            "DOCGIA": "Độc giả",
        }[role_name]
        user_info = {
            "LoginName": row[0],
            "UserName": database_user,
            "RoleName": role_name,
            "MANV": employee_id,
            "HoTen": row[4],
            "Email": row[5],
            "VaiTro": vai_tro,
        }

        # Lưu lại session kết nối của người dùng hiện tại
        CURRENT_SESSION["login_name"] = login_clean
        CURRENT_SESSION["password"] = pwd_clean
        CURRENT_SESSION["user_info"] = user_info
        CURRENT_SESSION["active_server"] = active_srv
        CURRENT_SESSION["active_db"] = active_db

        return user_info
    finally:
        try:
            conn.close()
        except pyodbc.Error:
            pass


# Hàm tương thích ngược
def kiem_tra_dang_nhap(username: str, password: str) -> Dict[str, Any]:
    return dang_nhap_he_thong(username, password)


_EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_PHONE_PATTERN = re.compile(r"^[0-9]{10,11}$")


def quen_mat_khau_nhan_vien(
    login_name: str,
    email: str,
    dien_thoai: str,
    new_password: str,
    confirm_password: str,
) -> None:
    """Đặt lại mật khẩu cho tài khoản nhân viên sau khi xác minh danh tính.

    Kết nối bằng tài khoản dịch vụ ứng dụng (`APP_DB_USER`/`APP_DB_PASSWORD`)
    vốn chỉ được cấp quyền EXECUTE trên `dbo.sp_QuenMatKhauNhanVien`. Toàn bộ
    việc đối chiếu hồ sơ và thực thi `ALTER LOGIN` diễn ra trên SQL Server.
    """
    login_clean = (login_name or "").strip()
    email_clean = (email or "").strip()
    phone_clean = (dien_thoai or "").strip()

    if not login_clean:
        raise ValueError("Vui lòng nhập tên đăng nhập.")
    if len(login_clean) > 128:
        raise ValueError("Tên đăng nhập tối đa 128 ký tự.")
    if not email_clean or len(email_clean) > 50 or not _EMAIL_PATTERN.fullmatch(email_clean):
        raise ValueError("Vui lòng nhập email hợp lệ (tối đa 50 ký tự).")
    if not _PHONE_PATTERN.fullmatch(phone_clean):
        raise ValueError("Số điện thoại phải gồm 10 đến 11 chữ số.")
    if not new_password or len(new_password) < 6 or len(new_password) > 128:
        raise ValueError("Mật khẩu mới phải có từ 6 đến 128 ký tự.")
    if new_password != confirm_password:
        raise ValueError("Xác nhận mật khẩu mới không khớp.")

    if not APP_DB_USER or not APP_DB_PASSWORD:
        raise RuntimeError(
            "Chưa cấu hình APP_DB_PASSWORD trong tệp .env để sử dụng chức năng quên mật khẩu."
        )

    candidate_servers = list(dict.fromkeys([
        (SERVER_NAME, DATABASE_NAME),
        ("localhost,1433", "LibraryManagement"),
        ("localhost,14333", "LibraryManagement"),
        (r"localhost\SQLEXPRESS", "LibraryManagement"),
        (r"localhost\SQLEXPRESS", "QLTV"),
    ]))

    conn = None
    last_error: Optional[BaseException] = None
    for srv, db in candidate_servers:
        try:
            conn = get_connection(APP_DB_USER, APP_DB_PASSWORD, server=srv, database=db)
            break
        except pyodbc.Error as err:
            if _is_login_error(err):
                raise RuntimeError(
                    "Không thể xác thực tài khoản dịch vụ ứng dụng (APP_DB_USER/APP_DB_PASSWORD)."
                ) from err
            last_error = err

    if conn is None:
        raise RuntimeError(
            f"Không thể kết nối đến SQL Server ({SERVER_NAME}). "
            "Vui lòng đảm bảo dịch vụ SQL Server đang hoạt động!"
        ) from last_error

    try:
        cursor = conn.cursor()
        try:
            cursor.execute(
                "EXEC dbo.sp_QuenMatKhauNhanVien "
                "@LoginName=?, @Email=?, @DienThoai=?, @NewPassword=?",
                login_clean,
                email_clean,
                phone_clean,
                new_password,
            )
            conn.commit()
        except pyodbc.Error as err:
            conn.rollback()
            if is_business_error(err):
                raise ValueError(server_message(err)) from None
            msg = friendly_message(err, entity="tài khoản")
            raise RuntimeError(msg or "Không thể đặt lại mật khẩu. Vui lòng thử lại sau.") from err
    finally:
        try:
            conn.close()
        except pyodbc.Error:
            pass


# ---------------------------------------------------------------------------
# Gọi Stored Procedure: client chỉ gửi EXEC, toàn bộ xử lý nằm trên SQL Server
# ---------------------------------------------------------------------------
def fetch_dicts(cursor: Any) -> list:
    """Read the current result set of ``cursor`` as a list of dicts."""
    if cursor.description is None:
        return []
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def call_rows(sql: str, params: tuple = ()) -> list:
    """Run a read-only ``EXEC`` and return every row as a dict."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, params)
        return fetch_dicts(cursor)


def call_one(sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    """Run a read-only ``EXEC`` and return the first row as a dict (or None)."""
    rows = call_rows(sql, params)
    return rows[0] if rows else None


def call_write(sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    """Run a writing ``EXEC`` and commit. Returns the first result row, if any.

    The procedure owns its transaction; on any error the connection is rolled
    back and the original pyodbc error is re-raised for the caller to map.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(sql, params)
            rows = fetch_dicts(cursor)
            conn.commit()
            return rows[0] if rows else None
        except Exception:
            conn.rollback()
            raise


def call_write_many(calls: Sequence[Tuple[str, tuple]]) -> List[Optional[Dict[str, Any]]]:
    """Run several writing ``EXEC`` calls as ONE unit: all commit, or none do.

    Each call runs on the same connection with autocommit off, so the driver
    holds one outer transaction around them. A procedure's own
    BEGIN/COMMIT TRANSACTION nests inside it; a THROW makes the procedure
    ROLLBACK, which undoes every earlier call too. Returns each call's first
    result row (or None), in order.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            results: List[Optional[Dict[str, Any]]] = []
            for sql, params in calls:
                cursor.execute(sql, params)
                rows = fetch_dicts(cursor)
                results.append(rows[0] if rows else None)
            conn.commit()
            return results
        except Exception:
            conn.rollback()
            raise


# ---------------------------------------------------------------------------
# Phân tích mã lỗi gốc SQL Server (native error codes) sang thông báo tiếng Việt
# ---------------------------------------------------------------------------
FK_VIOLATION = 547          # INSERT/UPDATE/DELETE conflicted with a FOREIGN KEY / CHECK
UNIQUE_INDEX = 2601         # duplicate key row in a unique index
PRIMARY_KEY = 2627          # violation of PRIMARY KEY / UNIQUE constraint
TRUNCATION = (2628, 8152)   # string or binary data would be truncated
PERMISSION_DENIED = 229     # SELECT/INSERT/... permission was denied

FK_DELETE_MESSAGE = (
    "Không thể xóa vì dữ liệu này đã phát sinh giao dịch liên quan trong hệ thống!"
)

FK_PARENT_MESSAGE = (
    "Dữ liệu được chọn không tồn tại trong hệ thống! Vui lòng làm mới danh sách rồi chọn lại."
)
CHECK_MESSAGE = "Dữ liệu nhập không hợp lệ! Vui lòng kiểm tra lại các giá trị vừa nhập."

_CODE_PATTERN = re.compile(r"\((\d{3,6})\)")


def sql_error_codes(error: BaseException) -> Set[int]:
    """Return every SQL Server native error number found in ``error``."""
    return {int(code) for code in _CODE_PATTERN.findall(str(error))}


def has_error_code(error: BaseException, *codes: int) -> bool:
    return bool(sql_error_codes(error).intersection(codes))


def is_fk_violation(error: BaseException) -> bool:
    """True when the statement was rejected by a FOREIGN KEY (error 547)."""
    return has_error_code(error, FK_VIOLATION)


def constraint_message(error: BaseException) -> str:
    """Explain error 547, which SQL Server shares between three different causes.

    CHECK constraint       -> a value breaks a rule (e.g. SOTRANG = 0)
    FOREIGN KEY constraint -> INSERT/UPDATE points at a parent row that does not exist
    REFERENCE constraint   -> DELETE/UPDATE of a row that child rows still use
    """
    text = str(error)
    if "CHECK constraint" in text:
        return CHECK_MESSAGE
    if "FOREIGN KEY constraint" in text:
        return FK_PARENT_MESSAGE
    return FK_DELETE_MESSAGE


def server_message(error: BaseException) -> str:
    """Text SQL Server raised (e.g. a THROW from a stored procedure), without driver noise."""
    text = str(error)
    marker = "[SQL Server]"
    if marker in text:
        text = text.rsplit(marker, 1)[1]
    text = re.sub(r"\s*\(\d{3,6}\)\s*(\(SQL\w+\))?[\"')]*\s*$", "", text)
    return text.strip().strip("'\"").strip()


def is_business_error(error: BaseException) -> bool:
    """True for a THROW 50000-59999 raised by our stored procedures / triggers."""
    return any(50000 <= code <= 59999 for code in sql_error_codes(error))


def friendly_message(error: BaseException, entity: str = "dữ liệu") -> Optional[str]:
    """Return a Vietnamese explanation for well-known SQL Server errors, else None."""
    if is_business_error(error):
        return server_message(error)
    if is_fk_violation(error):
        return constraint_message(error)
    if has_error_code(error, PRIMARY_KEY, UNIQUE_INDEX):
        return f"Mã {entity} đã tồn tại trong hệ thống. Vui lòng nhập mã khác!"
    if has_error_code(error, *TRUNCATION):
        return "Một trường dữ liệu vượt quá độ dài cho phép của cơ sở dữ liệu!"
    if has_error_code(error, PERMISSION_DENIED):
        return "Tài khoản hiện tại không có quyền thực hiện thao tác này!"
    return None
