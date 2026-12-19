"""Login validation and database operations."""

from typing import Dict, Any
from database import (
    dang_nhap_he_thong,
    kiem_tra_dang_nhap,
    quen_mat_khau_nhan_vien,
    CURRENT_SESSION,
)


def authenticate(username: str, password: str) -> Dict[str, Any]:
    """Xác thực đăng nhập trực tiếp qua SQL Server Authentication."""
    return dang_nhap_he_thong(username, password)


def forgot_password(
    login_name: str,
    email: str,
    phone: str,
    new_password: str,
    confirm_password: str,
) -> None:
    """Đặt lại mật khẩu nhân viên sau khi xác thực tên đăng nhập, email và SĐT."""
    quen_mat_khau_nhan_vien(login_name, email, phone, new_password, confirm_password)


# Bí danh tương thích
LoginActions = authenticate
