"""Manager-only screen for employee SQL Server accounts.

Select an employee to view their profile or manage their account.
"""

from tkinter import messagebox, ttk
from typing import Any, Callable, Dict, Optional

import customtkinter as ctk
import pyodbc

import ctk_patch  # noqa: F401  (placeholder fix for CTkEntry)
from account_management.account_actions import (
    DEFAULT_RESET_PASSWORD,
    change_account_role,
    change_own_password,
    create_employee_account,
    create_employee_with_account,
    delete_employee_account,
    list_employee_accounts,
    list_employees_without_account,
    reset_employee_password,
)
from database import friendly_message, server_message


def _friendly_db_error(error: Exception) -> str:
    """Vietnamese text for the user: known SQL Server codes, else the SP's THROW text."""
    if isinstance(error, ValueError):
        return str(error)
    return friendly_message(error, "tài khoản") or server_message(error)


class AccountScreen(ctk.CTkFrame):
    """List every employee with their account status and manage accounts."""

    def __init__(self, parent, current_user=None):
        super().__init__(parent)
        self.current_user = current_user or {}
        self.rows: Dict[str, Dict[str, Any]] = {}
        self.eligible: Dict[str, Dict[str, Any]] = {}
        self._submit_form: Optional[Callable[[], None]] = None
        self._build_ui()
        self.refresh_accounts()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        ctk.CTkLabel(self, text="QUẢN LÝ TÀI KHOẢN SQL SERVER",
                     font=ctk.CTkFont(size=21, weight="bold")).grid(
            row=0, column=0, padx=20, pady=(18, 4), sticky="w")
        ctk.CTkLabel(self, text="Mỗi nhân viên chỉ có tối đa 1 tài khoản đăng nhập.",
                     text_color="gray").grid(row=1, column=0, padx=20, pady=(0, 10), sticky="w")

        search = ctk.CTkFrame(self, fg_color="transparent")
        search.grid(row=2, column=0, padx=20, pady=(0, 5), sticky="ew")
        search.grid_columnconfigure(0, weight=1)
        self.txt_search = ctk.CTkEntry(
            search, height=36, placeholder_text="Mã NV, Họ và tên, Email hoặc Tên đăng nhập...",
        )
        self.txt_search.grid(row=0, column=0, padx=(0, 10), sticky="ew")
        self.txt_search.bind("<Return>", lambda _event: self.refresh_accounts())
        self.btn_clear_search = ctk.CTkButton(
            search, text="×", width=36, height=36, fg_color="#4B5563", hover_color="#374151",
            command=self.clear_search,
        )
        self.btn_clear_search.grid(row=0, column=1, padx=(0, 6))
        self.btn_search = ctk.CTkButton(
            search, text="Tìm kiếm", width=90, height=36, command=self.refresh_accounts,
        )
        self.btn_search.grid(row=0, column=2, padx=(0, 6))
        self.btn_refresh = ctk.CTkButton(
            search, text="Làm mới", width=80, height=36, fg_color="#4B5563", hover_color="#374151",
            command=self.clear_search,
        )
        self.btn_refresh.grid(row=0, column=3)

        table_frame = ctk.CTkFrame(self)
        table_frame.grid(row=3, column=0, padx=20, pady=5, sticky="nsew")
        table_frame.grid_columnconfigure(0, weight=1)
        table_frame.grid_rowconfigure(0, weight=1)

        style = ttk.Style()
        style.configure("Account.Treeview", rowheight=30, background="#1F2937",
                        fieldbackground="#1F2937", foreground="#E5E7EB", borderwidth=0)
        style.configure("Account.Treeview.Heading", background="#111827", foreground="#F9FAFB",
                        relief="flat", font=("Segoe UI", 10, "bold"))
        style.map("Account.Treeview", background=[("selected", "#2563EB")],
                  foreground=[("selected", "#FFFFFF")])

        columns = ("id", "name", "status", "login", "role")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", height=10,
                                 style="Account.Treeview", selectmode="browse")
        for column, text, width in (
            ("id", "Mã NV", 52), ("name", "Họ tên", 128),
            ("status", "Trạng thái", 76), ("login", "Tên đăng nhập", 105), ("role", "Nhóm quyền", 82),
        ):
            self.tree.heading(column, text=text)
            self.tree.column(column, width=width,
                             anchor="center" if column in ("id", "status", "role") else "w")
        self.tree.tag_configure("has_account", foreground="#22C55E")
        self.tree.tag_configure("no_account", foreground="#F59E0B")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        # ---- selected employee and focused actions ---------------------
        action_panel = ctk.CTkFrame(self)
        action_panel.grid(row=4, column=0, padx=20, pady=(8, 16), sticky="ew")
        action_panel.grid_columnconfigure(0, weight=1)

        self.lbl_selection = ctk.CTkLabel(
            action_panel,
            text="Chọn một nhân viên trong danh sách để quản lý tài khoản.",
            anchor="w",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#9CA3AF",
        )
        self.lbl_selection.grid(row=0, column=0, padx=14, pady=(8, 0), sticky="ew")
        self.status_label = ctk.CTkLabel(action_panel, text="", text_color="gray")
        self.status_label.grid(row=1, column=0, padx=14, pady=(0, 4), sticky="w")

        actions = ctk.CTkFrame(action_panel, fg_color="transparent")
        actions.grid(row=2, column=0, padx=14, pady=(0, 6), sticky="ew")
        actions.grid_columnconfigure((0, 1), weight=1)
        self.btn_create = ctk.CTkButton(
            actions, text="Tạo tài khoản", width=145, fg_color="#2563EB",
            hover_color="#1D4ED8", command=self.on_add,
        )
        self.btn_role = ctk.CTkButton(
            actions, text="Đổi nhóm quyền", width=145, fg_color="#7C3AED",
            hover_color="#6D28D9", command=self.on_edit,
        )
        self.btn_delete = ctk.CTkButton(
            actions, text="Xóa tài khoản", width=145, fg_color="#DC2626",
            hover_color="#B91C1C", command=self.on_delete,
        )
        self.btn_reset = ctk.CTkButton(
            actions, text="Reset mật khẩu", width=145, fg_color="#0E7490",
            hover_color="#155E75", command=self.on_reset_password,
        )
        for index, button in enumerate((self.btn_create, self.btn_role, self.btn_delete, self.btn_reset)):
            button.grid(row=index // 2, column=index % 2, padx=(0, 6), pady=(0, 5), sticky="ew")

        secondary = ctk.CTkFrame(action_panel, fg_color="transparent")
        secondary.grid(row=3, column=0, padx=14, pady=(0, 10), sticky="w")
        self.btn_new_employee = ctk.CTkButton(
            secondary, text="Tạo nhân viên mới kèm tài khoản", width=230,
            fg_color="transparent", border_width=1, border_color="#059669",
            text_color=("#047857", "#34D399"), hover_color=("#D1FAE5", "#064E3B"),
            command=self.open_new_employee_form,
        )
        self.btn_new_employee.pack(side="left")
        self._build_details()
        self._show_profile()

    def _sync_action_buttons(self) -> None:
        """Enable only the actions that are valid for the current selection."""
        row = self._selected_row()

        if row is None:
            can_add = any(not r["DaCoTaiKhoan"] for r in self.rows.values())
            can_manage = False
            self.lbl_selection.configure(
                text="Chọn một nhân viên trong danh sách để quản lý tài khoản.",
                text_color="#9CA3AF",
            )
        elif not row["DaCoTaiKhoan"]:
            can_add = True
            can_manage = False
            self.lbl_selection.configure(
                text="Nhân viên này chưa có tài khoản.",
                text_color="#F59E0B",
            )
        elif row["LoginName"] == self.current_user.get("LoginName"):
            can_add = False
            can_manage = False
            self.lbl_selection.configure(
                text="Tài khoản của bạn · Đổi mật khẩu ở thanh bên",
                text_color="#9CA3AF",
            )
        else:
            can_add = False
            can_manage = True
            self.lbl_selection.configure(
                text="Đã chọn tài khoản nhân viên.",
                text_color="#22C55E",
            )

        self.btn_create.configure(state="normal" if can_add else "disabled")
        self.btn_role.configure(state="normal" if can_manage else "disabled")
        self.btn_delete.configure(state="normal" if can_manage else "disabled")
        self.btn_reset.configure(state="normal" if can_manage else "disabled")

    # ---------------------------------------------------------------- data
    def clear_search(self) -> None:
        self.txt_search.delete(0, "end")
        self.refresh_accounts()

    def refresh_accounts(self) -> None:
        if self._submit_form is not None:
            return
        keyword = self.txt_search.get().strip()
        try:
            rows = list_employee_accounts(keyword)
        except Exception as error:
            messagebox.showerror("Lỗi CSDL", _friendly_db_error(error))
            return
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        for row in rows:
            iid = str(row["MANV"])
            if self.tree.exists(iid):       # never insert a duplicate iid
                continue
            self.rows[iid] = row
            self.tree.insert("", "end", iid=iid, values=(
                row["MANV"], row["HoTen"],
                "Đã có" if row["DaCoTaiKhoan"] else "Chưa có",
                row["LoginName"], self._role_label(row["RoleName"]),
            ), tags=("has_account" if row["DaCoTaiKhoan"] else "no_account",))
        with_account = sum(1 for r in rows if r["DaCoTaiKhoan"])
        if keyword:
            self.status_label.configure(text=f"{len(self.rows)} kết quả" if self.rows else "Không tìm thấy nhân viên")
        else:
            self.status_label.configure(text=f"{with_account}/{len(rows)} nhân viên đã có tài khoản")
        self._show_profile()

    def _selected_row(self) -> Optional[Dict[str, Any]]:
        selected = self.tree.selection()
        return self.rows.get(selected[0]) if selected else None

    def _employee_label(self, row: Dict[str, Any]) -> str:
        return f"{row['MANV']} - {row['HoTen']}"

    @staticmethod
    def _role_label(role_name: str) -> str:
        return {"THUTHU": "Thủ thư", "QUANLY": "Quản lý"}.get(role_name or "", "")

    def _build_details(self) -> None:
        side = ctk.CTkFrame(self, corner_radius=12)
        side.grid(row=0, column=1, rowspan=5, padx=(0, 14), pady=(14, 16), sticky="nsew")
        side.grid_columnconfigure(0, weight=1)
        side.grid_rowconfigure(1, weight=1)
        self.detail_title = ctk.CTkLabel(
            side, font=ctk.CTkFont(size=17, weight="bold"), wraplength=285, justify="left",
        )
        self.detail_title.grid(row=0, column=0, padx=14, pady=(12, 6), sticky="w")

        details = ctk.CTkScrollableFrame(side, width=294, corner_radius=0, fg_color="transparent")
        details.grid(row=1, column=0, padx=8, sticky="nsew")
        details.grid_columnconfigure(0, weight=1)
        self.detail_hint = ctk.CTkLabel(details, text="Chọn một nhân viên để xem chi tiết.",
                                       text_color=("gray35", "gray65"), wraplength=275, justify="left")
        self.detail_hint.grid(row=0, column=0, padx=6, pady=6, sticky="w")

        self.employee_picker = ctk.CTkComboBox(details, state="readonly", values=[],
                                              command=self._show_eligible_employee)
        self.employee_picker.grid(row=1, column=0, padx=6, pady=(5, 8), sticky="ew")

        self.profile = ctk.CTkFrame(details, fg_color="transparent")
        self.profile.grid(row=2, column=0, padx=6, sticky="ew")
        self.profile.grid_columnconfigure(1, weight=1)
        self.profile_values = {}
        for index, (key, label) in enumerate((
            ("MANV", "Mã NV"), ("HoTen", "Họ tên"), ("GIOITINH", "Giới tính"),
            ("DIENTHOAI", "Điện thoại"), ("Email", "Email"), ("DIACHI", "Địa chỉ"),
            ("status", "Trạng thái"), ("LoginName", "Tên đăng nhập"), ("RoleName", "Nhóm quyền"),
        )):
            ctk.CTkLabel(self.profile, text=label, text_color=("gray35", "gray65")).grid(
                row=index, column=0, padx=(0, 8), pady=2, sticky="nw")
            value = ctk.CTkLabel(self.profile, text="", wraplength=175, anchor="w", justify="left")
            value.grid(row=index, column=1, pady=2, sticky="ew")
            self.profile_values[key] = value

        self.employee_form = ctk.CTkFrame(details, fg_color="transparent")
        self.employee_form.grid(row=3, column=0, padx=6, sticky="ew")
        self.employee_entries = {}
        for key, label in (
            ("family_name", "Họ *"), ("given_name", "Tên *"), ("address", "Địa chỉ"),
            ("phone", "Điện thoại"), ("email", "Email"),
        ):
            self.employee_entries[key] = self._form_entry(self.employee_form, label)
        ctk.CTkLabel(self.employee_form, text="Giới tính").pack(anchor="w")
        self.gender_option = ctk.CTkOptionMenu(self.employee_form, values=["Nam", "Nữ"])
        self.gender_option.pack(fill="x", pady=(0, 6))

        self.login_form = ctk.CTkFrame(details, fg_color="transparent")
        self.login_form.grid(row=4, column=0, padx=6, sticky="ew")
        self.login_entry = self._form_entry(self.login_form, "Tên đăng nhập *")
        self.password_entry = self._form_entry(self.login_form, "Mật khẩu ban đầu *", show="*")
        self.show_password = ctk.CTkCheckBox(self.login_form, text="Hiện mật khẩu", command=self._toggle_password)
        self.show_password.pack(anchor="w", pady=(0, 6))

        self.role_form = ctk.CTkFrame(details, fg_color="transparent")
        self.role_form.grid(row=5, column=0, padx=6, sticky="ew")
        ctk.CTkLabel(self.role_form, text="Nhóm quyền *").pack(anchor="w")
        self.role_option = ctk.CTkOptionMenu(self.role_form, values=["Thủ thư", "Quản lý"])
        self.role_option.pack(fill="x", pady=(0, 8))

        self.form_actions = ctk.CTkFrame(side, fg_color="transparent")
        self.form_actions.grid(row=2, column=0, padx=14, pady=12, sticky="ew")
        self.form_actions.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(self.form_actions, text="Hủy", width=80, fg_color="#4B5563",
                      hover_color="#374151", command=self._show_profile).grid(
            row=0, column=0, padx=(0, 6), sticky="ew")
        self.btn_save = ctk.CTkButton(self.form_actions, text="Lưu", width=80,
                                     fg_color="#059669", hover_color="#047857", command=self._save_form)
        self.btn_save.grid(row=0, column=1, sticky="ew")

    def _form_entry(self, parent, label: str, **options) -> ctk.CTkEntry:
        ctk.CTkLabel(parent, text=label).pack(anchor="w")
        entry = ctk.CTkEntry(parent, **options)
        entry.pack(fill="x", pady=(0, 6))
        entry.bind("<Return>", lambda _event: self._save_form())
        return entry

    def _toggle_password(self) -> None:
        self.password_entry.configure(show="" if self.show_password.get() else "*")

    def _update_profile(self, row: Dict[str, Any]) -> None:
        details = {
            **row,
            "GIOITINH": {True: "Nam", False: "Nữ"}.get(row.get("GIOITINH")),
            "status": "Đã có tài khoản" if row["DaCoTaiKhoan"] else "Chưa có tài khoản",
            "RoleName": self._role_label(row["RoleName"]),
        }
        for key, label in self.profile_values.items():
            value = details.get(key)
            label.configure(text=str(value) if value is not None and value != "" else "—")

    def _show_profile(self) -> None:
        self._submit_form = None
        self.detail_title.configure(text="THÔNG TIN NHÂN VIÊN")
        for widget in (self.employee_picker, self.employee_form, self.login_form, self.role_form, self.form_actions):
            widget.grid_remove()
        self.password_entry.delete(0, "end")
        self.show_password.deselect()
        self._toggle_password()
        row = self._selected_row()
        if row is None:
            self.profile.grid_remove()
            self.detail_hint.grid()
        else:
            self.detail_hint.grid_remove()
            self._update_profile(row)
            self.profile.grid()
        self.tree.configure(selectmode="browse")
        for widget in (self.txt_search, self.btn_search, self.btn_clear_search, self.btn_refresh, self.btn_new_employee):
            widget.configure(state="normal")
        self._sync_action_buttons()

    def _begin_form(self, title: str, submit: Callable[[], None]) -> None:
        self._submit_form = submit
        self.detail_title.configure(text=title)
        self.detail_hint.grid_remove()
        self.role_form.grid()
        self.form_actions.grid()
        self.tree.configure(selectmode="none")
        for widget in (self.txt_search, self.btn_search, self.btn_clear_search, self.btn_refresh,
                       self.btn_create, self.btn_role, self.btn_delete, self.btn_reset, self.btn_new_employee):
            widget.configure(state="disabled")
        self.role_option.set("Thủ thư")

    def _save_form(self) -> None:
        if self._submit_form is not None:
            try:
                self._submit_form()
            except (pyodbc.Error, ValueError, RuntimeError) as error:
                messagebox.showerror("Không thể lưu", _friendly_db_error(error), parent=self)

    def _saved(self, employee_id: int, message: str) -> None:
        self._show_profile()
        self.refresh_accounts()
        iid = str(employee_id)
        if not self.tree.exists(iid) and self.txt_search.get().strip():
            self.clear_search()
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.see(iid)
            self._show_profile()
        messagebox.showinfo("Thành công", message, parent=self)

    def _show_eligible_employee(self, label: str) -> None:
        self._update_profile(self.eligible[label])

    def _chosen_role(self) -> str:
        return "QUANLY" if self.role_option.get() == "Quản lý" else "THUTHU"

    def _on_select(self, _event=None) -> None:
        if self._submit_form is None:
            self._show_profile()

    # ------------------------------------------------------------ commands
    def on_add(self) -> None:
        selected = self._selected_row()
        try:
            eligible = list_employees_without_account()
        except Exception as error:
            messagebox.showerror("Lỗi CSDL", _friendly_db_error(error))
            return
        if not eligible:
            messagebox.showinfo("Không còn nhân viên",
                                "Tất cả nhân viên đều đã có tài khoản.\n"
                                "Hãy dùng 'Tạo nhân viên mới kèm tài khoản'.")
            return
        self.eligible = {self._employee_label(row): row for row in eligible}
        selected_label = self._employee_label(selected) if selected else ""
        initial_employee = selected_label if selected_label in self.eligible else next(iter(self.eligible))
        self._open_account_form(initial_employee)

    def _open_account_form(self, initial_employee: str) -> None:
        self._begin_form("TẠO TÀI KHOẢN", self._save_account)
        self.employee_picker.configure(values=list(self.eligible))
        self.employee_picker.set(initial_employee)
        self.employee_picker.grid()
        self._show_eligible_employee(initial_employee)
        self.profile.grid()
        self.login_entry.delete(0, "end")
        self.login_form.grid()
        self.login_entry.focus_set()

    def _save_account(self) -> None:
        employee = self.eligible.get(self.employee_picker.get())
        if employee is None:
            raise ValueError("Vui lòng chọn nhân viên trong danh sách.")
        login = self.login_entry.get().strip()
        create_employee_account(employee["MANV"], login, self.password_entry.get(), self._chosen_role())
        self._saved(employee["MANV"], f"Đã tạo tài khoản '{login}'.")

    def on_edit(self) -> None:
        row = self._selected_row()
        if not row:
            messagebox.showwarning("Chưa chọn", "Vui lòng chọn tài khoản cần sửa!")
            return
        if not row["DaCoTaiKhoan"]:
            messagebox.showwarning("Chưa có tài khoản",
                                   "Nhân viên này chưa có tài khoản. Hãy dùng nút Thêm.")
            return
        if row["LoginName"] == self.current_user.get("LoginName"):
            messagebox.showwarning("Không thể sửa", "Không thể tự đổi nhóm quyền của chính mình.")
            return
        self._begin_form("ĐỔI NHÓM QUYỀN", lambda: self._save_role(row))
        self.role_option.set(self._role_label(row["RoleName"]) or "Thủ thư")

    def _save_role(self, row: Dict[str, Any]) -> None:
        role = self._chosen_role()
        change_account_role(row["MANV"], role)
        self._saved(row["MANV"], f"Đã đổi nhóm quyền của '{row['LoginName']}' thành {self._role_label(role)}.")

    def on_delete(self) -> None:
        row = self._selected_row()
        if not row:
            messagebox.showwarning("Chưa chọn", "Vui lòng chọn tài khoản cần xóa!")
            return
        if not row["DaCoTaiKhoan"]:
            messagebox.showwarning("Chưa có tài khoản", "Nhân viên này chưa có tài khoản để xóa.")
            return
        if row["LoginName"] == self.current_user.get("LoginName"):
            messagebox.showwarning("Không thể xóa", "Không thể xóa chính tài khoản đang đăng nhập.")
            return
        if not messagebox.askyesno(
            "Xác nhận xóa",
            "Bạn có chắc chắn muốn xóa tài khoản này không?\n\n"
            f"Tài khoản: {row['LoginName']}\nNhân viên: {row['HoTen']}",
        ):
            return
        try:
            delete_employee_account(row["MANV"])
        except (pyodbc.Error, ValueError) as error:
            messagebox.showerror("Không thể xóa", _friendly_db_error(error))
            return
        messagebox.showinfo("Thành công", f"Đã xóa tài khoản {row['LoginName']}.")
        self.refresh_accounts()

    def on_reset_password(self) -> None:
        row = self._selected_row()
        if not row or not row["DaCoTaiKhoan"]:
            messagebox.showwarning("Chưa chọn", "Vui lòng chọn một nhân viên đã có tài khoản!")
            return
        if row["LoginName"] == self.current_user.get("LoginName"):
            messagebox.showwarning("Không thể reset",
                                   "Đây là tài khoản của bạn. Hãy dùng chức năng 'Đổi mật khẩu'.")
            return
        if not messagebox.askyesno(
            "Xác nhận reset mật khẩu",
            f"Đặt lại mật khẩu của '{row['LoginName']}' ({row['HoTen']}) "
            f"về mặc định '{DEFAULT_RESET_PASSWORD}'?",
        ):
            return
        try:
            password = reset_employee_password(row["LoginName"])
        except (pyodbc.Error, ValueError) as error:
            messagebox.showerror("Không thể reset", _friendly_db_error(error))
            return
        messagebox.showinfo("Thành công",
                            f"Mật khẩu của '{row['LoginName']}' đã được đặt lại thành '{password}'.")

    def open_new_employee_form(self) -> None:
        self._begin_form("THÊM NHÂN VIÊN VÀ TÀI KHOẢN", self._save_new_employee)
        self.profile.grid_remove()
        for entry in (*self.employee_entries.values(), self.login_entry):
            entry.delete(0, "end")
        self.gender_option.set("Nam")
        self.employee_form.grid()
        self.login_form.grid()
        self.employee_entries["family_name"].focus_set()

    def _save_new_employee(self) -> None:
        entries = self.employee_entries
        employee_id = create_employee_with_account(
            entries["family_name"].get(), entries["given_name"].get(),
            self.gender_option.get() == "Nam", entries["address"].get(),
            entries["phone"].get(), entries["email"].get(),
            self.login_entry.get(), self.password_entry.get(), self._chosen_role(),
        )
        self._saved(employee_id, f"Đã tạo nhân viên mã {employee_id} và tài khoản SQL Server.")


class ChangePasswordDialog(ctk.CTkToplevel):
    """Hộp thoại Đổi mật khẩu cá nhân: kiểm tra mật khẩu cũ trực tiếp ở tầng SQL Server."""

    def __init__(self, master, login_name: str):
        super().__init__(master)
        self.title("Đổi mật khẩu")
        self.geometry("420x400")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()

        ctk.CTkLabel(self, text="ĐỔI MẬT KHẨU", font=ctk.CTkFont(size=18, weight="bold")).pack(
            pady=(18, 2))
        ctk.CTkLabel(self, text=f"Tài khoản: {login_name}", text_color="gray").pack(pady=(0, 12))

        self.entries = {}
        for key, label in (("old", "Mật khẩu cũ *"), ("new", "Mật khẩu mới * (ít nhất 6 ký tự)"),
                           ("confirm", "Nhập lại mật khẩu mới *")):
            ctk.CTkLabel(self, text=label, anchor="w").pack(fill="x", padx=30)
            entry = ctk.CTkEntry(self, show="*", height=34)
            entry.pack(fill="x", padx=30, pady=(2, 8))
            self.entries[key] = entry

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(pady=(10, 0))
        self.btn_save = ctk.CTkButton(bar, text="Ghi", width=120, fg_color="#059669",
                                      hover_color="#047857", command=self.on_save)
        self.btn_save.pack(side="left", padx=6)
        ctk.CTkButton(bar, text="Hủy", width=120, fg_color="#4B5563", hover_color="#374151",
                      command=self.destroy).pack(side="left", padx=6)
        self.bind("<Return>", lambda _e: self.on_save())
        self.entries["old"].focus_set()

    def on_save(self) -> None:
        try:
            change_own_password(self.entries["old"].get(), self.entries["new"].get(),
                                self.entries["confirm"].get())
        except ValueError as error:
            messagebox.showwarning("Không thể đổi mật khẩu", str(error), parent=self)
            return
        except pyodbc.Error as error:
            messagebox.showerror("Không thể đổi mật khẩu",
                                 friendly_message(error) or server_message(error), parent=self)
            return
        messagebox.showinfo("Thành công", "Đã đổi mật khẩu. Lần đăng nhập sau hãy dùng mật khẩu mới.",
                            parent=self)
        self.destroy()
