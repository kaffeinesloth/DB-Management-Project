"""Login screen inheriting 100% logic and design from feature/qltv."""

import customtkinter as ctk
import ctk_patch
import threading
from tkinter import messagebox
from typing import Optional, Callable
from database import dang_nhap_he_thong, SERVER_NAME, DATABASE_NAME
from login.login_actions import forgot_password


class ForgotPasswordDialog(ctk.CTkToplevel):
    """Hộp thoại xác minh danh tính và đặt lại mật khẩu nhân viên."""

    WIDTH = 420
    HEIGHT = 470

    def __init__(
        self,
        parent: "LoginForm",
        initial_username: str = "",
        on_success: Optional[Callable[[str], None]] = None,
    ):
        super().__init__(parent)
        self.parent = parent
        self.on_success = on_success
        self._reset_result = None
        self._reset_in_progress = False
        self._password_visible = False

        self.title("Quên Mật Khẩu")
        self.geometry(f"{self.WIDTH}x{self.HEIGHT}")
        self.resizable(False, False)
        self.transient(parent)
        self.center_window()

        frame = ctk.CTkFrame(self, corner_radius=15)
        frame.pack(pady=16, padx=16, fill="both", expand=True)

        ctk.CTkLabel(
            frame,
            text="ĐẶT LẠI MẬT KHẨU",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(pady=(18, 4))

        ctk.CTkLabel(
            frame,
            text="Nhập đúng thông tin hồ sơ nhân viên để xác minh",
            font=ctk.CTkFont(size=11),
            text_color="gray",
        ).pack(pady=(0, 14))

        self.txt_username = ctk.CTkEntry(
            frame, placeholder_text="Tên đăng nhập nhân viên", width=310, height=36
        )
        self.txt_username.pack(pady=(0, 10))
        if initial_username:
            self.txt_username.insert(0, initial_username)

        self.txt_email = ctk.CTkEntry(
            frame, placeholder_text="Email nhân viên", width=310, height=36
        )
        self.txt_email.pack(pady=(0, 10))

        self.txt_phone = ctk.CTkEntry(
            frame, placeholder_text="Số điện thoại (10-11 chữ số)", width=310, height=36
        )
        self.txt_phone.pack(pady=(0, 10))

        self.txt_new_password = ctk.CTkEntry(
            frame, placeholder_text="Mật khẩu mới (6-128 ký tự)", show="*", width=310, height=36
        )
        self.txt_new_password.pack(pady=(0, 10))

        self.txt_confirm_password = ctk.CTkEntry(
            frame, placeholder_text="Xác nhận mật khẩu mới", show="*", width=310, height=36
        )
        self.txt_confirm_password.pack(pady=(0, 8))

        self.chk_show_password = ctk.CTkCheckBox(
            frame,
            text="Hiện mật khẩu",
            width=310,
            font=ctk.CTkFont(size=11),
            command=self._toggle_password,
        )
        self.chk_show_password.pack(pady=(0, 14))

        btn_row = ctk.CTkFrame(frame, fg_color="transparent")
        btn_row.pack(pady=(0, 12))

        self.btn_submit = ctk.CTkButton(
            btn_row,
            text="Đặt lại mật khẩu",
            width=155,
            height=38,
            font=ctk.CTkFont(weight="bold"),
            command=self.handle_reset,
        )
        self.btn_submit.pack(side="left", padx=(0, 8))

        self.btn_cancel = ctk.CTkButton(
            btn_row,
            text="Hủy",
            width=100,
            height=38,
            fg_color="gray40",
            hover_color="gray30",
            command=self.destroy,
        )
        self.btn_cancel.pack(side="left")

        self.bind("<Return>", lambda _event: self.handle_reset())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.grab_set()
        if initial_username:
            self.txt_email.focus_set()
        else:
            self.txt_username.focus_set()

    def center_window(self) -> None:
        self.update_idletasks()
        x = (self.winfo_screenwidth() // 2) - (self.WIDTH // 2)
        y = (self.winfo_screenheight() // 2) - (self.HEIGHT // 2)
        self.geometry(f"{self.WIDTH}x{self.HEIGHT}+{x}+{y}")

    def _toggle_password(self) -> None:
        self._password_visible = not self._password_visible
        show_char = "" if self._password_visible else "*"
        self.txt_new_password.configure(show=show_char)
        self.txt_confirm_password.configure(show=show_char)

    def handle_reset(self) -> None:
        if self._reset_in_progress:
            return

        username = self.txt_username.get().strip()
        email = self.txt_email.get().strip()
        phone = self.txt_phone.get().strip()
        new_password = self.txt_new_password.get()
        confirm_password = self.txt_confirm_password.get()

        if not username or not email or not phone or not new_password or not confirm_password:
            messagebox.showwarning(
                "Thông báo", "Vui lòng nhập đầy đủ tất cả thông tin!", parent=self
            )
            return
        if new_password != confirm_password:
            messagebox.showwarning(
                "Thông báo", "Xác nhận mật khẩu mới không khớp!", parent=self
            )
            return

        self.btn_submit.configure(state="disabled", text="Đang xử lý...")
        self.btn_cancel.configure(state="disabled")
        self._reset_in_progress = True
        self._reset_result = None
        threading.Thread(
            target=self._run_reset,
            args=(username, email, phone, new_password, confirm_password),
            daemon=True,
        ).start()
        self.after(50, self._poll_reset)

    def _run_reset(
        self,
        username: str,
        email: str,
        phone: str,
        new_password: str,
        confirm_password: str,
    ) -> None:
        try:
            forgot_password(username, email, phone, new_password, confirm_password)
            self._reset_result = ("success", username)
        except ValueError as val_err:
            self._reset_result = ("invalid", str(val_err))
        except Exception as err:
            self._reset_result = ("error", str(err))

    def _poll_reset(self) -> None:
        if not self.winfo_exists():
            return
        if self._reset_result is None:
            self.after(50, self._poll_reset)
            return

        status, result = self._reset_result
        self._reset_result = None
        self._reset_in_progress = False

        if status == "success":
            messagebox.showinfo(
                "Thành công",
                "Đặt lại mật khẩu thành công! Vui lòng đăng nhập bằng mật khẩu mới.",
                parent=self,
            )
            if self.on_success:
                self.on_success(result)
            self.destroy()
            return

        title = "Thất bại" if status == "invalid" else "Lỗi CSDL"
        messagebox.showerror(title, result, parent=self)
        self.btn_submit.configure(state="normal", text="Đặt lại mật khẩu")
        self.btn_cancel.configure(state="normal")


class LoginForm(ctk.CTk):
    """Cửa sổ Đăng Nhập Hệ Thống chuẩn giao diện feature/qltv."""

    def __init__(self, on_login_success: Optional[Callable[[dict], None]] = None):
        super().__init__()
        self.on_login_success = on_login_success

        self.title("Quản Lý Thư Viện - Đăng Nhập")
        self.geometry("420x440")
        self.resizable(False, False)
        self.logged_in_user = None
        self.password_visible = False
        self._auth_result = None
        self._auth_in_progress = False
        self._forgot_dialog: Optional[ForgotPasswordDialog] = None

        # Căn giữa màn hình
        self.center_window()

        # Container chính
        self.frame = ctk.CTkFrame(self, corner_radius=15)
        self.frame.pack(pady=20, padx=20, fill="both", expand=True)

        # Tiêu đề
        self.lbl_title = ctk.CTkLabel(
            self.frame, 
            text="ĐĂNG NHẬP HỆ THỐNG", 
            font=ctk.CTkFont(size=20, weight="bold")
        )
        self.lbl_title.pack(pady=(25, 6))

        self.lbl_subtitle = ctk.CTkLabel(
            self.frame, 
            text="Vui lòng đăng nhập để tiếp tục",
            font=ctk.CTkFont(size=12), 
            text_color="gray"
        )
        self.lbl_subtitle.pack(pady=(0, 20))

        # Ô nhập tài khoản (Login name)
        self.txt_username = ctk.CTkEntry(
            self.frame, 
            placeholder_text="Tên đăng nhập nhân viên",
            width=300, 
            height=40
        )
        self.txt_username.pack(pady=(5, 12))

        # Ô nhập mật khẩu
        self.txt_password = ctk.CTkEntry(
            self.frame, 
            placeholder_text="Mật khẩu", 
            show="*", 
            width=300, 
            height=40
        )
        self.txt_password.pack(pady=(0, 15))

        self.chk_show_password = ctk.CTkCheckBox(
            self.frame,
            text="Hiện mật khẩu",
            width=300,
            font=ctk.CTkFont(size=11),
            command=self._toggle_password,
        )
        self.chk_show_password.pack(pady=(0, 12))

        # Nút đăng nhập
        self.btn_login = ctk.CTkButton(
            self.frame, 
            text="Đăng Nhập", 
            width=300, 
            height=40, 
            font=ctk.CTkFont(weight="bold"),
            command=self.handle_login
        )
        self.btn_login.pack(pady=(5, 6))

        self.btn_forgot_password = ctk.CTkButton(
            self.frame,
            text="Quên mật khẩu?",
            width=160,
            height=28,
            fg_color="transparent",
            hover_color=("gray85", "gray25"),
            text_color=("#1f6aa5", "#5dade2"),
            font=ctk.CTkFont(size=12, underline=True),
            command=self.open_forgot_password_dialog,
        )
        self.btn_forgot_password.pack(pady=(0, 12))

        # Phím tắt Enter để đăng nhập
        self.bind("<Return>", lambda event: self.handle_login())

        # Sẵn sàng nhập tên tài khoản khi cửa sổ mở.
        self.txt_username.focus_set()

    def open_forgot_password_dialog(self) -> None:
        if self._auth_in_progress:
            return
        if self._forgot_dialog is not None and self._forgot_dialog.winfo_exists():
            self._forgot_dialog.focus_set()
            return
        initial_username = self.txt_username.get().strip()
        self._forgot_dialog = ForgotPasswordDialog(
            self,
            initial_username=initial_username,
            on_success=self._on_password_reset_success,
        )

    def _on_password_reset_success(self, username: str) -> None:
        self.txt_username.delete(0, "end")
        self.txt_username.insert(0, username)
        self.txt_password.delete(0, "end")
        self.txt_password.focus_set()

    def _toggle_password(self):
        self.password_visible = not self.password_visible
        self.txt_password.configure(show="" if self.password_visible else "*")

    def center_window(self):
        self.update_idletasks()
        width = 420
        height = 440
        x = (self.winfo_screenwidth() // 2) - (width // 2)
        y = (self.winfo_screenheight() // 2) - (height // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def handle_login(self):
        if self._auth_in_progress:
            return

        username = self.txt_username.get().strip()
        password = self.txt_password.get()

        if not username or not password:
            messagebox.showwarning("Thông báo", "Vui lòng nhập đầy đủ tên đăng nhập và mật khẩu!")
            return

        self.btn_login.configure(state="disabled", text="Đang xác thực...")
        self._auth_in_progress = True
        self._auth_result = None
        threading.Thread(
            target=self._authenticate,
            args=(username, password),
            daemon=True,
        ).start()
        self.after(50, self._poll_authentication)

    def _authenticate(self, username: str, password: str) -> None:
        """Run the blocking database connection away from Tk's UI thread."""
        try:
            user = dang_nhap_he_thong(username, password)
            self._auth_result = ("success", user)
        except ValueError as val_err:
            self._auth_result = ("invalid", str(val_err))
        except Exception as err:
            self._auth_result = ("error", str(err))

    def _poll_authentication(self) -> None:
        """Handle a completed authentication attempt on Tk's UI thread."""
        if self._auth_result is None:
            self.after(50, self._poll_authentication)
            return

        status, result = self._auth_result
        self._auth_result = None
        self._auth_in_progress = False

        if status == "success" and result:
            self.logged_in_user = result
            if self.on_login_success:
                self.on_login_success(result)
            # Ẩn cửa sổ đăng nhập ngay lập tức và thoát mainloop sạch sẽ
            self.withdraw()
            self.quit()
            return

        if status == "invalid":
            messagebox.showerror("Thất bại", result)
            self.txt_password.delete(0, "end")
            self.txt_password.focus_set()
        else:
            messagebox.showerror("Lỗi CSDL", result)

        self.btn_login.configure(state="normal", text="Đăng Nhập")


# Bí danh tương thích
LoginScreen = LoginForm
