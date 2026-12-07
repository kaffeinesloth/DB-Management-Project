/*
    Library Management System - Reports & Statistics

    Spec section "Báo cáo thống kê": monthly or quarterly reports of
    - readers with overdue books (độc giả mượn sách quá hạn), and
    - book usage frequency (tần suất sử dụng sách).
    The yearly stock review (damaged books and books nobody borrows) is
    covered by fn_BaoCao_SachCanXemXet.

    Business rules reused from 01_create_tables.sql: 30-day loan period and
    500 VND per overdue day. Overdue days count up to the report date.

    Date parameters are inclusive calendar dates (DATE). Loan dates are
    SMALLDATETIME, so "on or before @Ngay" is written as "< @Ngay + 1 day".

    Stored procedures (copy-paste into SSMS; dates are inclusive):
      EXEC dbo.sp_BaoCao_TongQuan;
      EXEC dbo.sp_BaoCao_QuaHan @NgayBaoCao = '2026-11-10';
      EXEC dbo.sp_BaoCao_TanSuat @TuNgay = '2026-07-01', @DenNgay = '2026-09-30';
      EXEC dbo.sp_BaoCao_SachCanXemXet @TuNgay = '2026-01-01', @DenNgay = '2026-12-31';
      EXEC dbo.sp_ThongKe_TheoKy @TuNgay = '2026-07-01', @DenNgay = '2026-09-30';
    The fn_BaoCao_* functions are internal helpers used by these procedures.
    Errors: 50300 = a date is NULL, 50301 = @TuNgay is after @DenNgay.

    Run after 03_login_and_permissions.sql (the EXECUTE grant needs the
    application role). Safe to re-run.
*/

:on error exit

USE [LibraryManagement];
GO

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/*
    R1 - Readers with overdue books as of @NgayBaoCao.
    A loan line is overdue when it was borrowed on or before the report date,
    had not been returned by the end of that date, and its due date
    (NGAYMUON + 30 days) is before the report date.
*/
CREATE OR ALTER FUNCTION dbo.fn_BaoCao_QuaHan (@NgayBaoCao DATE)
RETURNS TABLE
AS
RETURN
(
    SELECT
        reader.MADG,
        reader.HODG + N' ' + reader.TENDG AS HOTENDG,
        reader.EMAILDG,
        reader.DIENTHOAI,
        loan.MAPHIEU,
        detail.MASACH,
        title.ISBN,
        title.TENSACH,
        loan.NGAYMUON,
        DATEADD(DAY, 30, loan.NGAYMUON) AS NGAYHENTRA,
        DATEDIFF(DAY, DATEADD(DAY, 30, loan.NGAYMUON), @NgayBaoCao) AS SONGAYQUAHAN,
        CONVERT(BIGINT, 500)
            * DATEDIFF(DAY, DATEADD(DAY, 30, loan.NGAYMUON), @NgayBaoCao) AS TIENPHAT
    FROM dbo.PHIEUMUON AS loan
    INNER JOIN dbo.CT_PHIEUMUON AS detail ON detail.MAPHIEU = loan.MAPHIEU
    INNER JOIN dbo.DOCGIA AS reader ON reader.MADG = loan.MADG
    INNER JOIN dbo.SACH AS book ON book.MASACH = detail.MASACH
    INNER JOIN dbo.ISBN AS title ON title.ISBN = book.ISBN
    WHERE loan.NGAYMUON < DATEADD(DAY, 1, CONVERT(DATETIME, @NgayBaoCao))
      AND
      (
          detail.TRA = 0
          OR detail.NGAYTRA >= DATEADD(DAY, 1, CONVERT(DATETIME, @NgayBaoCao))
      )
      AND DATEDIFF(DAY, DATEADD(DAY, 30, loan.NGAYMUON), @NgayBaoCao) > 0
);
GO

/*
    R2 - Book usage frequency for loans made between @TuNgay and @DenNgay.
    Every title is listed, including titles nobody borrowed in the period.
*/
CREATE OR ALTER FUNCTION dbo.fn_BaoCao_TanSuat (@TuNgay DATE, @DenNgay DATE)
RETURNS TABLE
AS
RETURN
(
    WITH PeriodLoans AS
    (
        SELECT book.ISBN, loan.MADG
        FROM dbo.PHIEUMUON AS loan
        INNER JOIN dbo.CT_PHIEUMUON AS detail ON detail.MAPHIEU = loan.MAPHIEU
        INNER JOIN dbo.SACH AS book ON book.MASACH = detail.MASACH
        WHERE loan.NGAYMUON >= @TuNgay
          AND loan.NGAYMUON < DATEADD(DAY, 1, CONVERT(DATETIME, @DenNgay))
    ),
    LoanCounts AS
    (
        SELECT ISBN, COUNT(*) AS SOLUOTMUON, COUNT(DISTINCT MADG) AS SODOCGIA
        FROM PeriodLoans
        GROUP BY ISBN
    ),
    CopyCounts AS
    (
        SELECT ISBN, COUNT(*) AS SOBANSAO
        FROM dbo.SACH
        GROUP BY ISBN
    )
    SELECT
        DENSE_RANK() OVER (ORDER BY COALESCE(counts.SOLUOTMUON, 0) DESC) AS XEPHANG,
        title.ISBN,
        title.TENSACH,
        category.THELOAI,
        COALESCE(copies.SOBANSAO, 0) AS SOBANSAO,
        COALESCE(counts.SOLUOTMUON, 0) AS SOLUOTMUON,
        COALESCE(counts.SODOCGIA, 0) AS SODOCGIA
    FROM dbo.ISBN AS title
    INNER JOIN dbo.THELOAI AS category ON category.MATL = title.MATL
    LEFT JOIN LoanCounts AS counts ON counts.ISBN = title.ISBN
    LEFT JOIN CopyCounts AS copies ON copies.ISBN = title.ISBN
);
GO

/*
    R3 - Stock review: physical copies that are damaged, or that nobody
    borrowed between @TuNgay and @DenNgay and are not currently on loan.
    This is the candidate list the spec's yearly inspection produces before
    the management board decides what to discard.
*/
CREATE OR ALTER FUNCTION dbo.fn_BaoCao_SachCanXemXet (@TuNgay DATE, @DenNgay DATE)
RETURNS TABLE
AS
RETURN
(
    WITH LoanHistory AS
    (
        SELECT
            detail.MASACH,
            MAX(loan.NGAYMUON) AS LANMUONCUOI,
            SUM
            (
                CASE
                    WHEN loan.NGAYMUON >= @TuNgay
                     AND loan.NGAYMUON < DATEADD(DAY, 1, CONVERT(DATETIME, @DenNgay))
                    THEN 1 ELSE 0
                END
            ) AS SOLUOTMUON_TRONGKY
        FROM dbo.CT_PHIEUMUON AS detail
        INNER JOIN dbo.PHIEUMUON AS loan ON loan.MAPHIEU = detail.MAPHIEU
        GROUP BY detail.MASACH
    )
    SELECT
        book.MASACH,
        title.ISBN,
        title.TENSACH,
        shelf.KE,
        shelf.MOTA AS VITRI,
        history.LANMUONCUOI,
        CASE
            WHEN book.TINHTRANG = 0 THEN N'Hư hỏng'
            ELSE N'Không có độc giả mượn'
        END AS LYDO
    FROM dbo.SACH AS book
    INNER JOIN dbo.ISBN AS title ON title.ISBN = book.ISBN
    INNER JOIN dbo.NGANTU AS shelf ON shelf.MANGANTU = book.MANGANTU
    LEFT JOIN LoanHistory AS history ON history.MASACH = book.MASACH
    WHERE book.TINHTRANG = 0
       OR (book.CHOMUON = 0 AND COALESCE(history.SOLUOTMUON_TRONGKY, 0) = 0)
);
GO

/*
    R4 - One-row summary for any date range (inclusive).
    Overdue figures are taken at the end of the range, or today if the range
    has not ended yet.
*/
CREATE OR ALTER PROCEDURE dbo.sp_ThongKe_TheoKy
    @TuNgay  DATE,
    @DenNgay DATE
AS
BEGIN
    SET NOCOUNT ON;

    IF @TuNgay IS NULL OR @DenNgay IS NULL
        THROW 50300, N'Từ ngày và đến ngày không được để trống.', 1;
    IF @TuNgay > @DenNgay
        THROW 50301, N'Từ ngày phải nhỏ hơn hoặc bằng đến ngày.', 1;

    DECLARE @HomNay DATE = CONVERT(DATE, GETDATE());
    DECLARE @NgayChot DATE = CASE WHEN @DenNgay > @HomNay THEN @HomNay ELSE @DenNgay END;
    DECLARE @KetThuc DATETIME = DATEADD(DAY, 1, CONVERT(DATETIME, @DenNgay));

    SELECT
        CONVERT(NVARCHAR(10), @TuNgay, 103) + N' - ' + CONVERT(NVARCHAR(10), @DenNgay, 103) AS KY,
        @TuNgay AS TUNGAY,
        @DenNgay AS DENNGAY,
        @NgayChot AS NGAYCHOT,
        (
            SELECT COUNT(*) FROM dbo.PHIEUMUON
            WHERE NGAYMUON >= @TuNgay AND NGAYMUON < @KetThuc
        ) AS SOPHIEUMUON,
        (
            SELECT COUNT(*)
            FROM dbo.PHIEUMUON AS loan
            INNER JOIN dbo.CT_PHIEUMUON AS detail ON detail.MAPHIEU = loan.MAPHIEU
            WHERE loan.NGAYMUON >= @TuNgay AND loan.NGAYMUON < @KetThuc
        ) AS SOLUOTMUON,
        (
            SELECT COUNT(DISTINCT MADG) FROM dbo.PHIEUMUON
            WHERE NGAYMUON >= @TuNgay AND NGAYMUON < @KetThuc
        ) AS SODOCGIAMUON,
        (
            SELECT COUNT(*) FROM dbo.CT_PHIEUMUON
            WHERE TRA = 1 AND NGAYTRA >= @TuNgay AND NGAYTRA < @KetThuc
        ) AS SOLUOTTRA,
        (
            SELECT COUNT(*) FROM dbo.v_CHITIET_MUONTRA
            WHERE TRA = 1 AND NGAYTRA >= @TuNgay AND NGAYTRA < @KetThuc
              AND SONGAYQUAHAN > 0
        ) AS SOLUOTTRATRE,
        (
            SELECT COALESCE(SUM(TIENPHATQUAHAN), 0) FROM dbo.v_CHITIET_MUONTRA
            WHERE TRA = 1 AND NGAYTRA >= @TuNgay AND NGAYTRA < @KetThuc
              AND SONGAYQUAHAN > 0
        ) AS TIENPHATTRATRE,
        (
            SELECT COUNT(*) FROM dbo.fn_BaoCao_QuaHan(@NgayChot)
        ) AS SOSACHQUAHAN_CUOIKY,
        (
            SELECT COUNT(DISTINCT MADG) FROM dbo.fn_BaoCao_QuaHan(@NgayChot)
        ) AS SODOCGIAQUAHAN_CUOIKY,
        (
            SELECT COALESCE(SUM(TIENPHAT), 0) FROM dbo.fn_BaoCao_QuaHan(@NgayChot)
        ) AS TIENPHATQUAHAN_CUOIKY;
END;
GO

/*
    R5 - Overview counters for the dashboard (no parameters, one row).
      EXEC dbo.sp_BaoCao_TongQuan;
*/
CREATE OR ALTER PROCEDURE dbo.sp_BaoCao_TongQuan
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @HomNay DATE = CONVERT(DATE, GETDATE());

    SELECT
        (SELECT COUNT(*) FROM dbo.ISBN) AS TONGDAUSACH,
        (SELECT COUNT(*) FROM dbo.SACH) AS TONGCUONSACH,
        (SELECT COUNT(*) FROM dbo.SACH WHERE CHOMUON = 1) AS DANGMUON,
        (SELECT COUNT(*) FROM dbo.DOCGIA WHERE HOATDONG = 1) AS DOCGIAHOATDONG,
        (SELECT COUNT(*) FROM dbo.fn_BaoCao_QuaHan(@HomNay)) AS SOQUAHAN,
        (SELECT COALESCE(SUM(TIENPHAT), 0) FROM dbo.fn_BaoCao_QuaHan(@HomNay)) AS TIENPHATUOCTINH;
END;
GO

/*
    R6 - Overdue readers as of @NgayBaoCao.
      EXEC dbo.sp_BaoCao_QuaHan @NgayBaoCao = '2026-11-10';
*/
CREATE OR ALTER PROCEDURE dbo.sp_BaoCao_QuaHan
    @NgayBaoCao DATE
AS
BEGIN
    SET NOCOUNT ON;

    IF @NgayBaoCao IS NULL
        THROW 50300, N'Ngày báo cáo không được để trống.', 1;

    SELECT
        MADG, HOTENDG, DIENTHOAI, EMAILDG, MAPHIEU, MASACH, TENSACH,
        CAST(NGAYMUON AS DATE) AS NGAYMUON,
        CAST(NGAYHENTRA AS DATE) AS NGAYHENTRA,
        SONGAYQUAHAN, TIENPHAT
    FROM dbo.fn_BaoCao_QuaHan(@NgayBaoCao)
    ORDER BY SONGAYQUAHAN DESC, MADG, MASACH;
END;
GO

/*
    R7 - Book usage frequency for loans between @TuNgay and @DenNgay.
      EXEC dbo.sp_BaoCao_TanSuat @TuNgay = '2026-07-01', @DenNgay = '2026-09-30';
*/
CREATE OR ALTER PROCEDURE dbo.sp_BaoCao_TanSuat
    @TuNgay  DATE,
    @DenNgay DATE
AS
BEGIN
    SET NOCOUNT ON;

    IF @TuNgay IS NULL OR @DenNgay IS NULL
        THROW 50300, N'Từ ngày và đến ngày không được để trống.', 1;
    IF @TuNgay > @DenNgay
        THROW 50301, N'Từ ngày phải nhỏ hơn hoặc bằng đến ngày.', 1;

    SELECT XEPHANG, ISBN, TENSACH, THELOAI, SOBANSAO, SOLUOTMUON, SODOCGIA
    FROM dbo.fn_BaoCao_TanSuat(@TuNgay, @DenNgay)
    ORDER BY XEPHANG, TENSACH;
END;
GO

/*
    R8 - Stock review candidates for the range.
      EXEC dbo.sp_BaoCao_SachCanXemXet @TuNgay = '2026-01-01', @DenNgay = '2026-12-31';
*/
CREATE OR ALTER PROCEDURE dbo.sp_BaoCao_SachCanXemXet
    @TuNgay  DATE,
    @DenNgay DATE
AS
BEGIN
    SET NOCOUNT ON;

    IF @TuNgay IS NULL OR @DenNgay IS NULL
        THROW 50300, N'Từ ngày và đến ngày không được để trống.', 1;
    IF @TuNgay > @DenNgay
        THROW 50301, N'Từ ngày phải nhỏ hơn hoặc bằng đến ngày.', 1;

    SELECT
        MASACH, ISBN, TENSACH, KE, VITRI,
        CAST(LANMUONCUOI AS DATE) AS LANMUONCUOI,
        LYDO
    FROM dbo.fn_BaoCao_SachCanXemXet(@TuNgay, @DenNgay)
    ORDER BY LYDO, KE, MASACH;
END;
GO

/*
    library_app_role and QUANLY already have SELECT on schema dbo (covers the
    functions); QUANLY also has EXECUTE. THUTHU (librarian) only has
    per-object grants, so it needs each report object granted explicitly.
*/
IF DATABASE_PRINCIPAL_ID(N'library_app_role') IS NOT NULL
BEGIN
    GRANT EXECUTE ON OBJECT::dbo.sp_ThongKe_TheoKy TO [library_app_role];
    GRANT EXECUTE ON OBJECT::dbo.sp_BaoCao_TongQuan TO [library_app_role];
    GRANT EXECUTE ON OBJECT::dbo.sp_BaoCao_QuaHan TO [library_app_role];
    GRANT EXECUTE ON OBJECT::dbo.sp_BaoCao_TanSuat TO [library_app_role];
    GRANT EXECUTE ON OBJECT::dbo.sp_BaoCao_SachCanXemXet TO [library_app_role];
END;

IF DATABASE_PRINCIPAL_ID(N'THUTHU') IS NOT NULL
BEGIN
    GRANT SELECT ON OBJECT::dbo.fn_BaoCao_QuaHan TO [THUTHU];
    GRANT SELECT ON OBJECT::dbo.fn_BaoCao_TanSuat TO [THUTHU];
    GRANT SELECT ON OBJECT::dbo.fn_BaoCao_SachCanXemXet TO [THUTHU];
    GRANT EXECUTE ON OBJECT::dbo.sp_ThongKe_TheoKy TO [THUTHU];
    GRANT EXECUTE ON OBJECT::dbo.sp_BaoCao_TongQuan TO [THUTHU];
    GRANT EXECUTE ON OBJECT::dbo.sp_BaoCao_QuaHan TO [THUTHU];
    GRANT EXECUTE ON OBJECT::dbo.sp_BaoCao_TanSuat TO [THUTHU];
    GRANT EXECUTE ON OBJECT::dbo.sp_BaoCao_SachCanXemXet TO [THUTHU];
END;
GO
