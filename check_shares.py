#!/usr/bin/env python3
"""
Kiểm tra từng tài khoản đã share bài gốc lên tường cá nhân công khai chưa.

Input CSV (UTF-8) có 3 cột: name, profile_url, share_url
Chạy:  python check_shares.py --target "<link bài gốc>" --input input.csv --output ket_qua.csv
"""
import argparse, csv, json, os, re, sys, time
from collections import Counter
from urllib.parse import urlparse, parse_qs

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml",
}
ID_KEYS = {"post_id", "story_fbid", "top_level_post_id", "legacy_story_hideable_id"}
OWNER_KEYS = {"actors", "owner", "author", "owning_profile"}
RESERVED = {"share", "posts", "permalink.php", "story.php", "profile.php", "groups", "photo",
            "photo.php", "watch", "reel", "reels", "videos", "login", "people", "pages", "l.php"}
UNAVAILABLE = ["this content isn't available", "this content isn’t available",
               "nội dung này hiện không hiển thị", "bạn hiện không xem được nội dung này"]


# ---------- tiện ích ----------
USE_BROWSER = False
HEADED = False
NAV_TIMEOUT_MS = 60000
_pw = {}


def fetch_browser(url):
    """Mở trang bằng Chromium thật (không đăng nhập), trả về HTML sau khi JS chạy.
    Không ném lỗi khi trang tải chậm: vẫn lấy phần HTML đã có."""
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    if "p" not in _pw:
        _pw["p"] = sync_playwright().start()
        _pw["b"] = _pw["p"].chromium.launch(headless=not HEADED)
    ctx = _pw["b"].new_context(user_agent=HEADERS["User-Agent"], locale="en-US")
    page = ctx.new_page()
    status = 0
    try:
        try:
            # "commit" = chỉ cần server bắt đầu trả dữ liệu, không đợi tải xong toàn bộ
            resp = page.goto(url, wait_until="commit", timeout=NAV_TIMEOUT_MS)
            status = resp.status if resp else 0
        except PWTimeout:
            print(f"  (timeout khi mở {url}, vẫn thử lấy phần đã tải)")
        try:
            page.wait_for_load_state("domcontentloaded", timeout=30000)
        except PWTimeout:
            pass
        page.wait_for_timeout(4000)
        return page.url, status, page.content()
    finally:
        ctx.close()


def close_browser():
    if "b" in _pw:
        _pw["b"].close()
        _pw["p"].stop()
        _pw.clear()


def fetch(url):
    """Mỗi lần gọi là một request không cookie = góc nhìn của người lạ."""
    if USE_BROWSER:
        return fetch_browser(url)
    r = requests.get(url, headers=HEADERS, allow_redirects=True, timeout=30)
    return r.url, r.status_code, r.text


def load_blobs(html):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for t in soup.find_all("script", {"type": "application/json"}):
        if t.string:
            try:
                out.append(json.loads(t.string))
            except json.JSONDecodeError:
                pass
    return out


def walk(obj, skip=()):
    """Duyệt đệ quy, yield (key, value). Không đi sâu vào các key trong `skip`."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k, v
            if k not in skip:
                yield from walk(v, skip)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v, skip)


def collect_ids(obj):
    return {str(v) for k, v in walk(obj) if k in ID_KEYS and isinstance(v, (str, int))}


def ids_from_url(url):
    ids = set(re.findall(r"story_fbid=([\w]+)", url))
    ids |= set(re.findall(r"(pfbid\w+)", url))
    ids |= set(re.findall(r"/posts/(\d+)", url))
    return ids


def identity_from_url(url):
    """Lấy username / id số của chủ trang từ một URL Facebook."""
    p = urlparse(url)
    qs = parse_qs(p.query)
    out = set()
    if "id" in qs:
        out.add(qs["id"][0].lower())
    seg = [s for s in p.path.split("/") if s]
    if seg and seg[0] == "people" and len(seg) >= 3:
        out.add(seg[2].lower())
    elif seg and seg[0].lower() not in RESERVED:
        out.add(seg[0].lower())
    return out


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip().lower()


# ---------- bước 1: nhận diện tài khoản ----------
def resolve_profile(profile_url):
    """Trả về tập định danh (username + id số) của tài khoản."""
    idents = identity_from_url(profile_url)
    try:
        final_url, _, html = fetch(profile_url)
        idents |= identity_from_url(final_url)
        found = re.findall(r'fb://profile/(\d+)', html)
        found += re.findall(r'"entity_id":"(\d+)"', html)
        found += re.findall(r'"userID":"(\d+)"', html)
        found = [x for x in found if x != "0"]
        if found:
            idents.add(Counter(found).most_common(1)[0][0])
    except requests.RequestException:
        pass
    return idents


# ---------- bước 2: ID bài gốc ----------
RAW_PATTERNS = [
    r'"(?:post_id|top_level_post_id|story_fbid|legacy_story_hideable_id|share_fbid|shareable_id)"\s*:\s*"?(\w{8,})"?',
    r'(pfbid\w{20,})',
    r'/posts/(\w{8,})', r'/permalink/(\d{8,})', r'/videos/(\d{8,})', r'/reel/(\d{8,})',
    r'story_fbid=(\w{8,})', r'[?&]fbid=(\d{8,})',
]


def raw_ids(html):
    text = html.replace("\\/", "/").replace("&amp;", "&")
    out = set()
    for pat in RAW_PATTERNS:
        out |= set(re.findall(pat, text))
    return out


def get_target_ids(target_url, manual_ids=(), save_to="target_debug.html"):
    try:
        final_url, status, html = fetch(target_url)
    except Exception as e:
        print(f"!! Không tải được bài gốc: {str(e)[:200]}")
        final_url, status, html = target_url, 0, ""
    with open(save_to, "w", encoding="utf-8") as f:
        f.write(html)
    blobs = load_blobs(html)
    low = html.lower()
    print("--- CHẨN ĐOÁN BÀI GỐC ---")
    print(f"status={status} | URL cuối={final_url}")
    print(f"độ dài HTML={len(html)} | số block JSON={len(blobs)} | đã lưu: {save_to}")
    if "/login" in final_url or "checkpoint" in final_url:
        print("!! Bị đẩy sang login/checkpoint -> thử --browser hoặc dùng --target-id")
    elif any(m in low for m in UNAVAILABLE):
        print("!! Facebook báo bài không khả dụng với người lạ (bài private/đã xóa?)")
    elif len(html) < 20000:
        print("!! HTML rất ngắn, có thể là trang chặn bot -> thử --browser")

    ids = set(ids_from_url(final_url))
    soup = BeautifulSoup(html, "html.parser")
    for tag in (soup.find("meta", property="og:url"), soup.find("link", rel="canonical")):
        if tag:
            u = tag.get("content") or tag.get("href") or ""
            ids |= ids_from_url(u)
    for b in blobs:
        ids |= collect_ids(b)
    if not ids:                       # dự phòng: quét regex trên HTML thô
        ids |= raw_ids(html)
        if ids:
            print("(dùng regex dự phòng trên HTML thô, có thể lẫn ID thừa)")
    ids |= {m.strip() for m in manual_ids if m.strip()}
    ids = {i for i in ids if len(i) >= 8}
    print(f"ID tìm được: {sorted(ids)[:15]}")
    return ids, final_url


# ---------- bước 3: kiểm tra một link share ----------
def owner_info(final_url, blobs, html):
    """Gom định danh chủ bài share. Bỏ qua phần bên trong attached_story (đó là chủ bài gốc)."""
    from_url = identity_from_url(final_url)
    from_json, names = set(), set()
    for b in blobs:
        for k, v in walk(b, skip=("attached_story",)):
            if k in OWNER_KEYS:
                for it in (v if isinstance(v, list) else [v]):
                    if isinstance(it, dict):
                        if it.get("id"):
                            from_json.add(str(it["id"]).lower())
                        if it.get("name"):
                            names.add(norm(it["name"]))
                        for uk in ("url", "profile_url", "profileUrl"):
                            if isinstance(it.get(uk), str):
                                from_json |= identity_from_url(it[uk])
    soup = BeautifulSoup(html, "html.parser")
    og = soup.find("meta", property="og:title")
    title = norm((og.get("content") if og else "") or (soup.title.string if soup.title else ""))
    return from_url, from_json, names, title


def check_one(name, profile_url, share_url, target_ids, debug_dir=None, idx=0, id_map=None):
    res = {"name": name, "profile_url": profile_url, "share_url": share_url,
           "final_url": "", "public": "", "owner_match": "", "is_share_of_target": "",
           "matched_target": "",
           "verdict": "", "note": ""}
    try:
        final_url, status, html = fetch(share_url)
    except Exception as e:
        res.update(verdict="LỖI MẠNG", note=str(e)[:200])
        return res
    res["final_url"] = final_url
    if debug_dir:
        with open(os.path.join(debug_dir, f"{idx:03d}.html"), "w", encoding="utf-8") as f:
            f.write(html)

    low = html.lower()
    if "/login" in final_url or "checkpoint" in final_url:
        res.update(public="KHÔNG/BỊ CHẶN", verdict="KHÔNG XÁC MINH ĐƯỢC",
                   note="bị đẩy sang login/checkpoint: bài không công khai hoặc bị chặn bot")
        return res
    if any(m in low for m in UNAVAILABLE) or status == 404:
        res.update(public="KHÔNG", verdict="KHÔNG CÔNG KHAI / ĐÃ XÓA",
                   note="Facebook báo nội dung không khả dụng với người lạ")
        return res

    blobs = load_blobs(html)
    if not blobs:
        res.update(public="?", verdict="CẦN KIỂM TRA TAY",
                   note="không đọc được JSON (HTML rút gọn/bị chặn). Thử Playwright hoặc xem file debug")
        return res
    res["public"] = "CÓ"

    # --- chủ bài có đúng là tài khoản này không ---
    idents = resolve_profile(profile_url)
    from_url, from_json, names, title = owner_info(final_url, blobs, html)
    if idents & from_url:
        res["owner_match"] = "ĐÚNG (theo URL)"
    elif idents & from_json:
        res["owner_match"] = "ĐÚNG (theo JSON)"
    elif norm(name) and (norm(name) in names or norm(name) in title):
        res["owner_match"] = "CHỈ KHỚP TÊN (yếu)"
    else:
        res["owner_match"] = "SAI/KHÔNG XÁC ĐỊNH"

    # --- có phải share bài gốc không ---
    attached = set()
    for b in blobs:
        for k, v in walk(b):
            if k == "attached_story" and v:
                attached |= collect_ids(v)
                for k2, v2 in walk(v):
                    if k2 in ("url", "wwwURL") and isinstance(v2, str):
                        attached |= ids_from_url(v2)
    hit = attached & target_ids
    maybe = {t for t in target_ids if t in html}
    label = lambda ids: ",".join(sorted({(id_map or {}).get(i, "?") for i in ids}))
    if hit:
        res["is_share_of_target"] = "CÓ"
        res["matched_target"] = label(hit)
    elif maybe:
        res["is_share_of_target"] = "CÓ THỂ"
        res["matched_target"] = label(maybe)
        res["note"] = "ID bài gốc xuất hiện trong HTML nhưng không nằm trong attached_story"
    else:
        res["is_share_of_target"] = "KHÔNG"
        if not attached:
            res["note"] = "không thấy attached_story: có thể không phải bài share"

    ok_owner = res["owner_match"].startswith("ĐÚNG")
    if res["public"] == "CÓ" and ok_owner and res["is_share_of_target"] == "CÓ":
        res["verdict"] = "ĐẠT"
    elif not ok_owner:
        res["verdict"] = "KHÔNG ĐẠT: sai chủ bài" if res["owner_match"].startswith("SAI") \
            else "CẦN KIỂM TRA TAY"
    elif res["is_share_of_target"] == "KHÔNG":
        res["verdict"] = "KHÔNG ĐẠT: không phải share bài gốc"
    else:
        res["verdict"] = "CẦN KIỂM TRA TAY"
    return res


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", nargs="+", default=[],
                    help="một hoặc nhiều link bài gốc; chỉ cần share đúng 1 trong số đó")
    ap.add_argument("--target-file", default=None,
                    help="file .txt mỗi dòng một link bài gốc (dòng bắt đầu bằng # là ghi chú)")
    ap.add_argument("--input", required=True, help="CSV: name,profile_url,share_url")
    ap.add_argument("--output", default="ket_qua.csv")
    ap.add_argument("--delay", type=float, default=4.0, help="giây nghỉ giữa các request")
    ap.add_argument("--debug-dir", default=None, help="thư mục lưu HTML để soi tay")
    ap.add_argument("--browser", action="store_true",
                    help="dùng Chromium thật (Playwright) thay cho requests")
    ap.add_argument("--headed", action="store_true",
                    help="hiện cửa sổ trình duyệt (dùng để quan sát khi gặp lỗi)")
    ap.add_argument("--timeout", type=int, default=60,
                    help="giây tối đa chờ mỗi trang khi dùng --browser")
    ap.add_argument("--target-id", default="",
                    help="nhập tay ID bài gốc, nhiều ID cách nhau dấu phẩy (pfbid... hoặc số)")
    a = ap.parse_args()
    global USE_BROWSER, HEADED, NAV_TIMEOUT_MS
    USE_BROWSER = a.browser
    HEADED = a.headed
    NAV_TIMEOUT_MS = a.timeout * 1000

    if a.debug_dir:
        os.makedirs(a.debug_dir, exist_ok=True)

    manual = [m.strip() for m in a.target_id.split(",") if m.strip()] if a.target_id else []
    targets = list(a.target)
    if a.target_file:
        with open(a.target_file, encoding="utf-8-sig") as f:
            targets += [l.strip() for l in f if l.strip() and not l.lstrip().startswith("#")]
    if not targets and not manual:
        sys.exit("Cần ít nhất một --target, --target-file hoặc --target-id.")

    id_map = {}   # ID bài gốc -> nhãn target (T1, T2, ... hoặc "manual")
    for n, t in enumerate(targets, 1):
        print(f"\n=== TARGET T{n}/{len(targets)}: {t}")
        ids, _ = get_target_ids(t, [], save_to=f"target_debug_{n}.html")
        if not ids:
            print(f"!! T{n}: không lấy được ID (xem target_debug_{n}.html hoặc dùng --target-id)")
        for i in ids:
            id_map.setdefault(i, f"T{n}")
    for m in manual:
        if len(m) >= 8:
            id_map.setdefault(m, "manual")
    target_ids = set(id_map)
    if not target_ids:
        sys.exit("Không lấy được ID bài gốc nào. Xem phần CHẨN ĐOÁN ở trên, "
                 "hoặc chạy lại với --browser / --target-id.")
    print(f"\nTổng số ID bài gốc: {len(target_ids)} (từ {len(targets)} target)")

    with open(a.input, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    results = []
    for i, row in enumerate(rows, 1):
        r = check_one(row["name"], row["profile_url"], row["share_url"],
                      target_ids, a.debug_dir, i, id_map)
        print(f"[{i}/{len(rows)}] {r['name']}: {r['verdict']} "
              f"(public={r['public']}, chủ bài={r['owner_match']}, share={r['is_share_of_target']})")
        results.append(r)
        time.sleep(a.delay)

    cols = ["name", "profile_url", "share_url", "final_url", "public",
            "owner_match", "is_share_of_target", "matched_target", "verdict", "note"]
    with open(a.output, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(results)
    print(f"Đã ghi {a.output}")
    if USE_BROWSER:
        close_browser()


if __name__ == "__main__":
    main()
