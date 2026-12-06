#!/usr/bin/env python3
"""
Google Sheet -> kiểm tra đầy đủ (check_shares: công khai + đúng người đăng + đúng bài gốc)
-> ghi kết luận vào cột `verdict` và giải thích vào cột `note` của chính dòng đó.

Cột trong sheet (dòng 1 là tiêu đề, thứ tự cột tùy ý):
  name (tùy chọn) | share_url | profile_url | verdict | note

Ví dụ:
  python sheet_runner.py --sheet "<ID hoặc URL>" --tab "Sheet1" --key service_account.json \
      --target "https://www.facebook.com/share/p/AAAA/" --from-row 2 --to-row 50 --browser
"""
import argparse, collections, os, sys, time

import gspread

import check_shares as cf

# Kết luận chưa chắc chắn -> lần chạy sau sẽ thử lại. Kết luận khác coi như đã xong.
RETRY_VERDICTS = {"", "CÓ THỂ", "CẦN KIỂM TRA TAY", "KHÔNG XÁC MINH ĐƯỢC", "LỖI MẠNG"}


def find_col(header, name):
    """Chỉ số cột (0-based) theo tiêu đề, không phân biệt hoa thường; None nếu không có."""
    low = [h.strip().lower() for h in header]
    key = (name or "").strip().lower()
    return low.index(key) if key in low else None


def cell(row, idx):
    return row[idx].strip() if idx is not None and idx < len(row) else ""


def norm_url(u):
    u = u.strip()
    return u if not u or u.lower().startswith("http") else "https://" + u


def to_sheet_result(res):
    """Đổi kết quả của check_one thành (verdict, note) để ghi vào sheet."""
    v = res.get("verdict", "")
    owner = res.get("owner_match", "") or ""
    share = res.get("is_share_of_target", "") or ""
    target = res.get("matched_target", "") or ""
    raw = res.get("note", "") or ""

    if v == "ĐẠT":
        base = f"Công khai, đúng người đăng, share bài gốc {target}".strip()
        return "ĐẠT", f"{base}; {raw}" if raw else base

    if v == "KHÔNG ĐẠT: link nộp là bài gốc":
        msg = ("Link nộp là link của chính bài gốc (hoặc bài của chủ bài gốc), không phải bài share "
               "trên tường cá nhân; cần nộp lại link bài share của chính mình")
        i = raw.find("Quét tường")
        return "KHÔNG ĐẠT", msg + (f"; {raw[i:]}" if i >= 0 else "")

    if v.startswith("KHÔNG ĐẠT"):
        problems = []
        if owner.startswith("SAI"):
            problems.append("Sai người đăng (hoặc không xác định được người đăng)")
        if share == "KHÔNG":
            problems.append("Share không đúng bài (không thấy bài gốc)")
        if raw:
            problems.append(raw)
        if owner.startswith("SAI") and res.get("owner_debug"):
            problems.append(f"[{res['owner_debug']}]")
        return "KHÔNG ĐẠT", "; ".join(problems) or v

    if v == "CẦN KIỂM TRA TAY":
        if share == "CÓ THỂ" and owner.startswith("ĐÚNG"):
            return "CÓ THỂ", ("Đúng người đăng; ID bài gốc xuất hiện trong HTML nhưng không nằm trong "
                              f"attached_story, cần xem tay để chắc chắn {target}").strip()
        parts = []
        if owner.startswith("CHỈ KHỚP TÊN"):
            parts.append("Chỉ khớp tên người đăng, chưa xác nhận được đúng tài khoản")
        if share == "CÓ THỂ":
            parts.append("ID bài gốc xuất hiện trong HTML nhưng không nằm trong attached_story")
        if raw and raw not in parts:
            parts.append(raw)
        if owner.startswith("CHỈ KHỚP TÊN") and res.get("owner_debug"):
            parts.append(f"[{res['owner_debug']}]")
        return "CẦN KIỂM TRA TAY", "; ".join(parts) or "Dữ liệu chưa đủ để kết luận tự động"

    if v.startswith("KHÔNG CÔNG KHAI"):
        return "KHÔNG CÔNG KHAI/ĐÃ XÓA", ("Không công khai hoặc bài đã bị xóa "
                                          "(Facebook báo nội dung không khả dụng với người lạ)")

    if v == "KHÔNG XÁC MINH ĐƯỢC":
        return v, raw or "Bị chuyển sang trang đăng nhập/checkpoint hoặc bị chặn truy cập"

    return v or "CẦN KIỂM TRA TAY", raw


def build_id_map(targets, manual):
    id_map, target_owner = {}, set()
    for n, t in enumerate(targets, 1):
        print(f"\n=== TARGET T{n}/{len(targets)}: {t}")
        ids, tfinal = cf.get_target_ids(t, [], save_to=f"target_debug_{n}.html")
        target_owner |= cf.canon_set(cf.identity_from_url(tfinal))
        if not ids:
            print(f"!! T{n}: không lấy được ID (xem target_debug_{n}.html hoặc dùng --target-id)")
        for i in ids:
            id_map.setdefault(i, f"T{n}")
    for m in manual:
        if len(m) >= 8:
            id_map.setdefault(m, "manual")
    return id_map, target_owner


def main():
    ap = argparse.ArgumentParser(description="Google Sheet -> kiểm tra share -> ghi verdict và note")
    ap.add_argument("--sheet", required=True, help="ID hoặc URL của Google Sheet")
    ap.add_argument("--tab", default=None, help="tên tab (mặc định: tab đầu tiên)")
    ap.add_argument("--key", default="service_account.json", help="file khóa service account")
    # phạm vi dòng
    ap.add_argument("--from-row", type=int, default=2,
                    help="dòng bắt đầu (số dòng trong sheet, tối thiểu 2; mặc định 2)")
    ap.add_argument("--to-row", type=int, default=0,
                    help="dòng kết thúc, tính cả dòng này (mặc định 0 = đến dòng cuối)")
    # bài gốc
    ap.add_argument("--target", nargs="+", default=[], help="một hoặc nhiều link bài gốc")
    ap.add_argument("--target-file", default=None, help="file .txt mỗi dòng một link bài gốc")
    ap.add_argument("--target-id", default="", help="ID bài gốc nhập tay, cách nhau bằng dấu phẩy")
    # tên cột
    ap.add_argument("--col-name", default="name")
    ap.add_argument("--col-url", default="share_url")
    ap.add_argument("--col-profile", default="profile_url")
    ap.add_argument("--col-verdict", default="verdict")
    ap.add_argument("--col-note", default="note")
    # điều khiển
    ap.add_argument("--recheck", action="store_true",
                    help="kiểm tra lại cả các dòng đã có kết luận cuối cùng")
    ap.add_argument("--scan-profile", action="store_true",
                    help="nếu link nộp không đạt, quét tường trang cá nhân để tìm bài share (nên dùng --browser)")
    ap.add_argument("--scan-scrolls", type=int, default=3, help="số lần cuộn khi quét tường")
    ap.add_argument("--dry-run", action="store_true", help="chạy kiểm tra nhưng không ghi vào sheet")
    ap.add_argument("--delay", type=float, default=4.0)
    ap.add_argument("--debug-dir", default=None)
    ap.add_argument("--browser", action="store_true")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--timeout", type=int, default=60)
    a = ap.parse_args()

    if a.from_row < 2:
        sys.exit("--from-row phải từ 2 trở lên (dòng 1 là tiêu đề).")
    if a.to_row and a.to_row < a.from_row:
        sys.exit("--to-row phải lớn hơn hoặc bằng --from-row.")

    cf.USE_BROWSER, cf.HEADED, cf.NAV_TIMEOUT_MS = a.browser, a.headed, a.timeout * 1000
    cf.SCAN_SCROLLS = a.scan_scrolls
    if a.debug_dir:
        os.makedirs(a.debug_dir, exist_ok=True)

    # --- kết nối sheet ---
    gc = gspread.service_account(filename=a.key)
    sh = gc.open_by_url(a.sheet) if a.sheet.startswith("http") else gc.open_by_key(a.sheet)
    ws = sh.worksheet(a.tab) if a.tab else sh.sheet1
    values = ws.get_all_values()
    if not values:
        sys.exit("Sheet trống.")
    header = values[0]
    c_name = find_col(header, a.col_name)
    c_url = find_col(header, a.col_url)
    c_prof = find_col(header, a.col_profile)
    c_ver = find_col(header, a.col_verdict)
    c_note = find_col(header, a.col_note)
    missing = [n for n, i in ((a.col_url, c_url), (a.col_profile, c_prof), (a.col_verdict, c_ver)) if i is None]
    if missing:
        sys.exit(f"Thiếu cột bắt buộc: {missing}. Tiêu đề hiện có: {header}. "
                 f"Đổi tên bằng --col-url / --col-profile / --col-verdict nếu sheet dùng tên khác.")
    if c_note is None:
        print(f"(không có cột '{a.col_note}', sẽ chỉ ghi verdict)")

    last_row = len(values)
    to_row = min(a.to_row or last_row, last_row)
    if a.from_row > last_row:
        sys.exit(f"--from-row {a.from_row} vượt quá số dòng có dữ liệu ({last_row}).")
    print(f"Tab: {ws.title} | phạm vi xử lý: dòng {a.from_row} đến {to_row} (sheet có {last_row} dòng)")

    # --- bài gốc ---
    manual = [m.strip() for m in a.target_id.split(",") if m.strip()]
    targets = list(a.target)
    if a.target_file:
        with open(a.target_file, encoding="utf-8-sig") as f:
            targets += [l.strip() for l in f if l.strip() and not l.lstrip().startswith("#")]
    if not targets and not manual:
        sys.exit("Cần ít nhất một --target, --target-file hoặc --target-id.")
    id_map, target_owner = build_id_map(targets, manual)
    target_ids = set(id_map)
    if not target_ids:
        sys.exit("Không lấy được ID bài gốc nào. Thử --browser hoặc --target-id.")
    print(f"\nTổng số ID bài gốc: {len(target_ids)} (từ {len(targets)} target)")

    # --- chọn dòng cần xử lý (chỉ trong phạm vi) ---
    todo = []
    for r_no in range(a.from_row, to_row + 1):
        row = values[r_no - 1]
        if not cell(row, c_url):
            continue
        if not a.recheck and cell(row, c_ver) not in RETRY_VERDICTS:
            continue
        todo.append((r_no, row))
    print(f"Cần xử lý {len(todo)} dòng.\n")

    # --- chạy và ghi từng dòng ---
    summary = collections.Counter()
    for n, (r_no, row) in enumerate(todo, 1):
        name = cell(row, c_name)
        share_url = norm_url(cell(row, c_url))
        profile_url = norm_url(cell(row, c_prof))
        made_request = True

        if not profile_url:
            verdict, note = "CẦN KIỂM TRA TAY", "Thiếu profile_url nên không đối chiếu được người đăng"
            made_request = False
        else:
            res = cf.check_one(name, profile_url, share_url, target_ids, a.debug_dir, r_no, id_map,
                               target_owner, a.scan_profile)
            verdict, note = to_sheet_result(res)

        summary[verdict] += 1
        print(f"[{n}/{len(todo)}] dòng {r_no} {name or share_url}: {verdict} | {note}")

        if not a.dry_run:
            batch = [{"range": gspread.utils.rowcol_to_a1(r_no, c_ver + 1), "values": [[verdict]]}]
            if c_note is not None:
                batch.append({"range": gspread.utils.rowcol_to_a1(r_no, c_note + 1), "values": [[note]]})
            try:
                ws.batch_update(batch, value_input_option="RAW")
            except Exception as e:
                print(f"  !! Không ghi được dòng {r_no}: {str(e)[:200]}")
        if made_request:
            time.sleep(a.delay)

    if cf.USE_BROWSER:
        cf.close_browser()
    print("\n--- TỔNG KẾT ---")
    for k, v in summary.most_common():
        print(f"{k}: {v}")
    print("Xong." + (" (dry-run: chưa ghi gì vào sheet)" if a.dry_run else ""))


if __name__ == "__main__":
    main()
