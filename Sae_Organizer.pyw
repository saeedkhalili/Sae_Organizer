"""
Sae Organizer — Standalone Windows Tool
A free tool from Saeed Khalili  •  saeedkhalili.com
"""

import os
import re
import csv
import json
import shutil
import datetime as dt
import subprocess
import sys
import threading
import traceback
import webbrowser

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import tkinter.font as tkfont


# ======================================================================
# Date: Gregorian → Jalali
# ======================================================================
def _div(a, b):
    if a >= 0:
        return a // b
    return -((-a) // b)

def _mod(a, b):
    return a - b * _div(a, b)

_BREAKS = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210,
           1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178]

def _jal_cal(jy, without_leap=False):
    bl = len(_BREAKS)
    gy = jy + 621
    leap_j = -14
    jp = _BREAKS[0]
    jump = 0
    for i in range(1, bl):
        jm = _BREAKS[i]
        jump = jm - jp
        if jy < jm:
            break
        leap_j = leap_j + _div(jump, 33) * 8 + _div(_mod(jump, 33), 4)
        jp = jm
    n = jy - jp
    leap_j = leap_j + _div(n, 33) * 8 + _div(_mod(n, 33) + 3, 4)
    if jump > 0 and n > 0 and (jump - n) < 33:
        leap_j += 1
    leap_g = _div(gy, 4) - _div((_div(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g
    if not without_leap:
        if (jump - n) < 33:
            if march < 21:
                leap_j += 1
        else:
            if march < 20:
                leap_j += 1
    return leap_j, gy, march

def _g2d(gy, gm, gd):
    d = _div((gy + _div(gm - 8, 6) + 100100) * 1461, 4) + \
        _div(153 * _mod(gm + 9, 12) + 2, 5) + gd - 34840408
    d = d - _div(_div(gy + 100100 + _div(gm - 8, 6), 100) * 3, 4) + 752
    return d

def _d2g(jdn):
    j = 4 * jdn + 139361631
    j = j + _div(_div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908
    i = _div(_mod(j, 1461), 4) * 5 + 308
    gd = _div(_mod(i, 153), 5) + 1
    gm = _mod(_div(i, 153), 12) + 1
    gy = _div(j, 1461) - 100100 + _div(8 - gm, 6)
    return gy, gm, gd

def _d2j(jdn):
    gy, _, _ = _d2g(jdn)
    jy = gy - 621
    _, _, march = _jal_cal(jy, False)
    jdn1f = _g2d(gy, 3, march)
    k = jdn - jdn1f
    if k >= 0:
        if k <= 185:
            jm = 1 + _div(k, 31)
            jd = _mod(k, 31) + 1
            return jy, jm, jd
        else:
            k -= 186
    else:
        jy -= 1
        k += 179
        leap_j, _, _ = _jal_cal(jy, False)
        if leap_j == 1:
            k += 1
    jm = 7 + _div(k, 30)
    jd = _mod(k, 30) + 1
    return jy, jm, jd

def gregorian_to_jalali(g_date):
    jdn = _g2d(g_date.year, g_date.month, g_date.day)
    return _d2j(jdn)


# ======================================================================
# Filename date parsing
# ======================================================================
_FILENAME_DATE_PATTERNS = [
    re.compile(r'(?<!\d)(20\d{2})([01]\d)([0-3]\d)[_\-T ](\d{2})[\-:]?(\d{2})[\-:]?(\d{2})'),
    re.compile(r'(?<!\d)(20\d{2})[:\-\._]([01]\d)[:\-\._]([0-3]\d)[_\-T ](\d{2})[\-:]?(\d{2})[\-:]?(\d{2})'),
    re.compile(r'(?<!\d)(20\d{2})[:\-\._]([01]\d)[:\-\._]([0-3]\d)(?!\d)'),
    re.compile(r'(?<!\d)(20\d{2})([01]\d)([0-3]\d)(?!\d)'),
]

def _parse_date_from_filename(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    for pat in _FILENAME_DATE_PATTERNS:
        m = pat.search(stem)
        if not m:
            continue
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except (ValueError, IndexError):
            continue
    return None


# ======================================================================
# Mojibake
# ======================================================================
_PERSIAN_CHAR_RE = re.compile(r'[\u0600-\u06FF\uFB50-\uFDFF\uFE70-\uFEFF]')


def _fix_mojibake(name):
    if not name:
        return name
    if _PERSIAN_CHAR_RE.search(name):
        return name
    for enc in ("cp1252", "latin-1", "mac_roman"):
        try:
            decoded = name.encode(enc).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if not _PERSIAN_CHAR_RE.search(decoded):
            continue
        ratio = len(decoded) / max(len(name), 1)
        if 0.4 <= ratio <= 1.0:
            return decoded
    return name


def _sanitize_for_filename(s):
    if not s:
        return ""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', s)
    return s.rstrip('. ')[:150]


def _scan_mojibake_in_tree(root, allowed_exts):
    """Returns list of (old_path, new_path, is_dir) plans."""
    plans = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for name in list(dirnames):
            fixed = _fix_mojibake(name)
            if fixed != name:
                plans.append((os.path.join(dirpath, name),
                              os.path.join(dirpath, fixed), True))
        for name in list(filenames):
            if allowed_exts and not name.lower().endswith(allowed_exts):
                continue
            stem, ext = os.path.splitext(name)
            fixed_stem = _fix_mojibake(stem)
            if fixed_stem != stem:
                plans.append((os.path.join(dirpath, name),
                              os.path.join(dirpath, fixed_stem + ext), False))
    return plans


def _fix_names_in_tree(root, allowed_exts):
    plans = _scan_mojibake_in_tree(root, allowed_exts)
    done = []
    for old, new, _ in plans:
        if not os.path.exists(old):
            continue
        if os.path.exists(new):
            continue
        try:
            os.rename(old, new)
            done.append((old, new))
        except OSError:
            pass
    return done


# ======================================================================
# ffprobe
# ======================================================================
def _find_ffprobe():
    exe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) \
        else os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(base, exe_name),
                 os.path.join(base, "ffprobe", exe_name),
                 os.path.join(base, "bin", exe_name)):
        if os.path.isfile(cand):
            return cand
    return exe_name


def _get_video_ffprobe_full(file_path):
    try:
        result = subprocess.run(
            [_find_ffprobe(), "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", "-select_streams", "v:0", file_path],
            capture_output=True, text=True, timeout=5,
            encoding="utf-8", errors="replace",
        )
        if result.returncode != 0:
            return None, None
        data = json.loads(result.stdout)

        date = None
        tags = data.get("format", {}).get("tags", {})
        for key in ("creation_time", "date", "creation-date", "com.apple.quicktime.creationdate"):
            val = tags.get(key)
            if not val:
                continue
            m = re.search(r'(\d{4})[:\-](\d{2})[:\-](\d{2})', str(val))
            if m:
                try:
                    date = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    break
                except ValueError:
                    continue

        size = None
        streams = data.get("streams", [])
        if streams:
            w = streams[0].get("width")
            h = streams[0].get("height")
            if w and h:
                size = (w, h)

        return date, size
    except Exception:
        return None, None


# ======================================================================
# Formula
# ======================================================================
_FORMULA_TOKENS = "@!$#&%^"

def _apply_formula(formula, tokens, counter):
    result = []
    for ch in formula:
        if ch == "@":
            result.append(tokens.get("@", ""))
        elif ch == "!":
            result.append(tokens.get("!", ""))
        elif ch == "$":
            result.append(tokens.get("$", ""))
        elif ch == "#":
            result.append(f"{counter:03d}")
        elif ch == "&":
            result.append(tokens.get("&", ""))
        elif ch == "^":
            result.append(tokens.get("^", ""))
        elif ch == "%":
            result.append(tokens.get("%", ""))
        else:
            result.append(ch)
    return "".join(result)


def _validate_formula(formula):
    if not formula or not formula.strip():
        return "@_#_&"
    formula = formula.strip()
    if not any(t in formula for t in _FORMULA_TOKENS):
        return "@_" + formula
    return formula


def _parse_extensions(text):
    DEFAULT = ("jpg jpeg png webp bmp tif tiff gif heic heif "
               "mp4 mov mkv avi webm m4v flv wmv mpeg mpg 3gp "
               "mp3 wav ogg flac m4a aac opus")
    if not text or not text.strip():
        text = DEFAULT
    parts = re.split(r'[\s,;]+', text.strip())
    exts = []
    seen = set()
    for p in parts:
        p = p.strip().lstrip('.').lower()
        if p and p not in seen:
            seen.add(p)
            exts.append(f".{p}")
    return tuple(exts) if exts else _parse_extensions("")


DEFAULT_FORMULA = "@_#_&"
DEFAULT_EXTENSIONS = "jpg jpeg png webp bmp tif tiff gif heic heif mp4 mov mkv avi webm m4v flv wmv mpeg mpg 3gp mp3 wav ogg flac m4a aac opus"


# ======================================================================
# Media groups and size buckets
# ======================================================================
_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".heic", ".heif")
_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".mpeg", ".mpg", ".3gp")
_AUDIO_EXTS = (".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus")


def _ext_group(ext_lower):
    if ext_lower in _IMAGE_EXTS:
        return "Images"
    if ext_lower in _VIDEO_EXTS:
        return "Videos"
    if ext_lower in _AUDIO_EXTS:
        return "Audio"
    return "Other"


SIZE_BUCKETS = [
    (1 * 1024 * 1024, "Under_1MB"),
    (1024 * 1024 * 1024, "1MB_to_1GB"),
    (float("inf"), "Over_1GB"),
]


def _size_bucket(size_bytes):
    for limit, name in SIZE_BUCKETS:
        if size_bytes < limit:
            return name
    return SIZE_BUCKETS[-1][1]


# ======================================================================
# Month names
# ======================================================================
GREGORIAN_MONTHS = {
    1: "January", 2: "February", 3: "March", 4: "April",
    5: "May", 6: "June", 7: "July", 8: "August",
    9: "September", 10: "October", 11: "November", 12: "December",
}
JALALI_MONTHS = {
    1: "فروردین", 2: "اردیبهشت", 3: "خرداد", 4: "تیر",
    5: "مرداد", 6: "شهریور", 7: "مهر", 8: "آبان",
    9: "آذر", 10: "دی", 11: "بهمن", 12: "اسفند",
}

_FILENAME_VS_EXIF_TOLERANCE_DAYS = 7


# ======================================================================
# Undo
# ======================================================================
def _temp_csv_path():
    d = os.path.join(os.path.expanduser("~"), ".sae_organizer")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "last_run.csv")


def _undo_from_csv(csv_path):
    if not os.path.isfile(csv_path):
        return 0, 0, 0, "No log file found."

    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
            records = list(csv.DictReader(f))
    except Exception as e:
        return 0, 0, 0, f"Cannot read log: {e}"

    undone = skipped = failed = 0
    for rec in reversed(records):
        action = rec.get("action", "")
        src = rec.get("src", "")
        dst = rec.get("dst", "")
        status = rec.get("status", "")

        if status != "ok":
            continue

        try:
            if action == "move":
                if not dst or not os.path.exists(dst):
                    skipped += 1
                    continue
                if os.path.exists(src):
                    skipped += 1
                    continue
                os.makedirs(os.path.dirname(src), exist_ok=True)
                shutil.move(dst, src)
                undone += 1
            elif action == "copy":
                if not dst or not os.path.isfile(dst):
                    skipped += 1
                    continue
                os.remove(dst)
                undone += 1
            elif action == "rename":
                if not dst or not os.path.exists(dst):
                    skipped += 1
                    continue
                if os.path.exists(src):
                    skipped += 1
                    continue
                os.makedirs(os.path.dirname(src), exist_ok=True)
                os.rename(dst, src)
                undone += 1
        except Exception:
            failed += 1

    return undone, skipped, failed, ""


# ======================================================================
# i18n
# ======================================================================
T = {
    "en": {
        "lang_name": "English",
        "title": "Sae Organizer",
        "subtitle": "from Saeed Khalili  ·",
        "website": "saeedkhalili.com",
        "source_folder": "Source folder:",
        "browse": "Browse…",
        "options": "Options",
        "naming": "Naming",
        "operation": "Operation",
        "depth": "Folder depth",
        "structure": "Structure",
        "formula": "Formula:",
        "extensions": "Allowed extensions:",
        "legend": "# number  ·  @ date  ·  % day  ·  $ size  ·  ! time  ·  & filename  ·  ^ folder",
        "recursive": "Recursive",
        "keep_originals": "Keep originals (copy)",
        "save_log": "Save log",
        "remove_empty": "Remove empty",
        "ffprobe": "ffprobe",
        "undo": "↶ Undo",
        "start": "▶  START",
        "running": "Running…",
        "done": "Done.",
        "error": "Error.",
        "ready": "Ready.",
        "summary": "Summary",
        "lang_btn": "🌐  فارسی",
        "theme_light": "☀  Light",
        "theme_dark": "🌙  Dark",
        "no_folder": "Please choose a valid source folder.",
        "error_title": "Error",
        "working": "💫 Working…",
        "undo_title": "Undo",
        "undo_nothing": "Nothing to undo.",
        "undo_confirm": "Undo the last run from the log?",
        "undo_result": "Undo: {undone} restored, {skipped} skipped, {failed} failed.",
        "ops": {
            "fix_names": "fix names (mojibake)",
            "gregorian": "organize by Gregorian calendar",
            "jalali": "organize by Jalali calendar",
            "ext_group": "organize by media type",
            "ext_exact": "organize by exact extension",
            "size": "organize by file size",
        },
        "depth_vals": {
            "full": "full (year/month/day)",
            "skip_year": "no year (month/day)",
            "skip_year_month": "no year, no month",
        },
        "struct_vals": {
            "day_folders": "day folders",
            "flat_by_month": "flat per month",
        },
        "instructions": (
            "🎬 This is a free little tool to organize your photos and videos 🖼️\n"
            "Pick an operation, then click START.\n"
            "\n"
            "💎 Completely free — no malware, no ads, no hidden costs 💎\n"
            "\n"
            "☕ If you'd like to buy me a coffee, find me here ☕\n"
            "   saeedkhalili.com\n"
            "\n"
            " from Saeed Khalili"
        ),
        "sum_operation": "📋 Operation",
        "sum_formula": "✏️  Formula",
        "sum_extensions": "📎 Extensions",
        "sum_processed": "✅ Processed",
        "sum_skipped": "⏭️  Skipped",
        "sum_mojibake": "🔧 Mojibake fixes",
        "sum_empty_cleaned": "🗑️  Empty folders cleaned",
        "sum_from_filename": "📝 from filename",
        "sum_from_exif": "📷 from EXIF",
        "sum_from_ffprobe": "🎬 from ffprobe",
        "sum_csv_saved": "💾 Log saved",
        "sum_csv_undo": "↶ Undo log",
        "sum_no_files": "🔍 No files found",
    },
    "fa": {
        "lang_name": "فارسی",
        "title": "مرتب‌کننده‌ی سعید",
        "subtitle": "از طرف سعید خلیلی  ·",
        "website": "saeedkhalili.com",
        "source_folder": "پوشه‌ی مبدأ:",
        "browse": "انتخاب…",
        "options": "تنظیمات",
        "naming": "نام‌گذاری",
        "operation": "عملیات",
        "depth": "عمق پوشه",
        "structure": "ساختار",
        "formula": "فرمول:",
        "extensions": "پسوندهای مجاز:",
        "legend": "# number  ·  @ date  ·  % day  ·  $ size  ·  ! time  ·  & filename  ·  ^ folder",
        "recursive": "شامل زیرپوشه‌ها",
        "keep_originals": "نگه‌داشتن اصل (کپی)",
        "save_log": "ذخیره لاگ",
        "remove_empty": "حذف پوشه‌های خالی",
        "ffprobe": "ffprobe",
        "undo": "↶ برگرداندن",
        "start": "▶  شروع",
        "running": "در حال اجرا…",
        "done": "تمام شد.",
        "error": "خطا.",
        "ready": "آماده.",
        "summary": "خلاصه",
        "lang_btn": "🌐  English",
        "theme_light": "☀  روشن",
        "theme_dark": "🌙  تیره",
        "no_folder": "لطفاً یک پوشه‌ی معتبر انتخاب کنید.",
        "error_title": "خطا",
        "working": "💫 در حال کار…",
        "undo_title": "برگرداندن",
        "undo_nothing": "چیزی برای برگرداندن نیست.",
        "undo_confirm": "آخرین اجرا بر اساس لاگ برگردانده شود؟",
        "undo_result": "برگرداندن: {undone} بازگردانی، {skipped} رد، {failed} خطا.",
        "ops": {
            "fix_names": "اصلاح نام",
            "gregorian": "مرتب‌سازی بر اساس تقویم میلادی",
            "jalali": "مرتب‌سازی بر اساس تقویم جلالی",
            "ext_group": "مرتب‌سازی بر اساس نوع فایل (کلی)",
            "ext_exact": "مرتب‌سازی بر اساس پسوند دقیق",
            "size": "مرتب‌سازی بر اساس حجم فایل",
        },
        "depth_vals": {
            "full": "کامل (سال/ماه/روز)",
            "skip_year": "بدون سال (ماه/روز)",
            "skip_year_month": "بدون سال و ماه (روز)",
        },
        "struct_vals": {
            "day_folders": "پوشه‌ی روز",
            "flat_by_month": "تخت (یک ماه)",
        },
        "instructions": (
            "🎬 این یک برنامک رایگان برای مرتب کردن عکس‌ها و فیلم‌های شماست 🖼️\n"
            "یک عملیات انتخاب کنید، سپس روی شروع بزنید.\n"
            "\n"
            "💎 کاملاً رایگان — بدون بدافزار، بدون تبلیغات، بدون هزینه‌ی پنهان 💎\n"
            "\n"
            "☕ اگر دوست داشتید برام قهوه بخرید، از طریق سایت پیدام کنید ☕\n"
            "   saeedkhalili.com\n"
            "\n"
            " از طرف سعید خلیلی"
        ),
        "sum_operation": "📋 عملیات",
        "sum_formula": "✏️  فرمول",
        "sum_extensions": "📎 پسوندها",
        "sum_processed": "✅ پردازش شد",
        "sum_skipped": "⏭️  رد شد",
        "sum_mojibake": "🔧 اصلاح نام‌های خراب",
        "sum_empty_cleaned": "🗑️  پوشه‌های خالی مبدأ حذف شد",
        "sum_from_filename": "📝 از نام فایل",
        "sum_from_exif": "📷 از EXIF",
        "sum_from_ffprobe": "🎬 از ffprobe",
        "sum_csv_saved": "💾 لاگ ذخیره شد",
        "sum_csv_undo": "↶ لاگ برگرداندن",
        "sum_no_files": "🔍 هیچ فایلی پیدا نشد",
    },
}


# ======================================================================
# Engine
# ======================================================================
class OrganizerEngine:

    def __init__(self, log_cb=None, progress_cb=None):
        self.log_cb = log_cb or (lambda msg: None)
        self.progress_cb = progress_cb or (lambda c, t: None)

    def _get_exif_date(self, path):
        if not HAS_PIL:
            return None
        try:
            if path.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")):
                exif = Image.open(path).getexif()
                for tag in (36867, 36868, 306):
                    val = exif.get(tag)
                    if not val:
                        continue
                    m = re.search(r'(\d{4})[:\-](\d{2})[:\-](\d{2})', str(val))
                    if m:
                        try:
                            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                        except ValueError:
                            continue
        except Exception:
            pass
        return None

    def _get_image_size(self, path):
        if not HAS_PIL:
            return None
        try:
            with Image.open(path) as img:
                return (img.size[0], img.size[1])
        except Exception:
            return None

    def _get_metadata(self, path, use_ffprobe, need_size):
        ext_l = path.lower()
        is_image = ext_l.endswith(_IMAGE_EXTS)
        is_video = ext_l.endswith(_VIDEO_EXTS)

        fn_date = _parse_date_from_filename(path)
        exif_date = self._get_exif_date(path) if is_image else None
        ffp_date = None
        ffp_size = None
        if is_video and (use_ffprobe or need_size):
            ffp_date, ffp_size = _get_video_ffprobe_full(path)

        if exif_date and fn_date:
            delta = abs((exif_date - fn_date).days)
            if delta <= _FILENAME_VS_EXIF_TOLERANCE_DAYS:
                date, date_source = fn_date, "filename"
            else:
                date, date_source = exif_date, "exif"
        elif fn_date:
            date, date_source = fn_date, "filename"
        elif exif_date:
            date, date_source = exif_date, "exif"
        elif ffp_date:
            date, date_source = ffp_date, "ffprobe"
        else:
            try:
                date = dt.date.fromtimestamp(os.path.getmtime(path))
                date_source = "mtime"
            except Exception:
                date, date_source = dt.date.today(), "today"

        w = h = None
        if is_image:
            sz = self._get_image_size(path)
            if sz:
                w, h = sz
        elif is_video and ffp_size:
            w, h = ffp_size

        try:
            time_str = dt.datetime.fromtimestamp(os.path.getmtime(path)).strftime("%H%M")
            ts_full = os.path.getmtime(path)
        except Exception:
            time_str = "0000"
            ts_full = 0

        try:
            size_bytes = os.path.getsize(path)
        except Exception:
            size_bytes = 0

        return {
            "date": date,
            "date_source": date_source,
            "width": w,
            "height": h,
            "time": time_str,
            "size_bytes": size_bytes,
            "mtime": ts_full,
        }

    def _is_organized_cal(self, src, root, depth, structure):
        parts = os.path.relpath(src, root).split(os.sep)
        parents, filename = parts[:-1], parts[-1]

        if depth == "full":
            if structure == "day_folders":
                return (len(parents) == 3
                        and bool(re.fullmatch(r'\d{4}', parents[0]))
                        and bool(re.match(r'\d{2}_', parents[1]))
                        and bool(re.fullmatch(r'\d{2}', parents[2])))
            return (len(parents) == 2
                    and bool(re.fullmatch(r'\d{4}', parents[0]))
                    and bool(re.match(r'\d{2}_', parents[1])))

        if depth == "skip_year":
            if structure == "day_folders":
                return (len(parents) == 2
                        and bool(re.match(r'\d{2}_', parents[0]))
                        and bool(re.fullmatch(r'\d{2}', parents[1])))
            return (len(parents) == 1
                    and bool(re.match(r'\d{2}_', parents[0])))

        if structure == "day_folders":
            return len(parents) == 1 and bool(re.fullmatch(r'\d{2}', parents[0]))
        return len(parents) == 0

    def _is_organized_named(self, src, root, expected_folder):
        parent = os.path.basename(os.path.dirname(src))
        return parent == expected_folder

    def _consolidate_day(self, month_dir, day):
        prefix = f"{day:02d}_"
        day_dir = os.path.join(month_dir, f"{day:02d}")
        os.makedirs(day_dir, exist_ok=True)
        moved = 0
        for f in list(os.listdir(month_dir)):
            full = os.path.join(month_dir, f)
            if not os.path.isfile(full) or not f.startswith(prefix):
                continue
            stripped = f[len(prefix):]
            dst = os.path.join(day_dir, stripped)
            if os.path.exists(dst):
                stem, ext = os.path.splitext(stripped)
                i = 1
                while os.path.exists(os.path.join(day_dir, f"{stem}_{i:03d}{ext}")):
                    i += 1
                dst = os.path.join(day_dir, f"{stem}_{i:03d}{ext}")
            try:
                shutil.move(full, dst)
                moved += 1
            except Exception as e:
                self.log_cb(f"Consolidate failed: {full} -> {dst}: {e}")
        return moved

    def _consolidate_month(self, month_dir):
        groups = set()
        for f in os.listdir(month_dir):
            if os.path.isfile(os.path.join(month_dir, f)):
                m = re.match(r'^(\d{2})_', f)
                if m:
                    groups.add(int(m.group(1)))
        return sum(self._consolidate_day(month_dir, d) for d in sorted(groups))

    def _consolidate_all(self, root, depth):
        total = 0
        if depth == "full":
            for entry in os.listdir(root):
                ydir = os.path.join(root, entry)
                if not (os.path.isdir(ydir) and re.fullmatch(r'\d{4}', entry)):
                    continue
                for ment in os.listdir(ydir):
                    mdir = os.path.join(ydir, ment)
                    if os.path.isdir(mdir) and re.match(r'\d{2}_', ment):
                        total += self._consolidate_month(mdir)
        elif depth == "skip_year":
            for entry in os.listdir(root):
                mdir = os.path.join(root, entry)
                if os.path.isdir(mdir) and re.match(r'\d{2}_', entry):
                    total += self._consolidate_month(mdir)
        return total

    def _write_csv(self, records, source_root, save_log):
        paths = []
        # Always write for undo
        undo_path = _temp_csv_path()
        try:
            with open(undo_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["action", "src", "dst", "date_used", "date_source", "status", "reason"])
                for r in records:
                    w.writerow([r.get(k, "") for k in
                                ("action", "src", "dst", "date_used", "date_source", "status", "reason")])
            paths.append(undo_path)
        except Exception as e:
            self.log_cb(f"Undo CSV write failed: {e}")

        # Optional user-facing log
        if save_log:
            stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            user_path = os.path.join(source_root, f"sae_organizer_{stamp}.csv")
            try:
                with open(user_path, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["action", "src", "dst", "date_used", "date_source", "status", "reason"])
                    for r in records:
                        w.writerow([r.get(k, "") for k in
                                    ("action", "src", "dst", "date_used", "date_source", "status", "reason")])
                paths.append(user_path)
            except Exception as e:
                self.log_cb(f"CSV write failed: {e}")

        return paths

    def _build_dest(self, formula, tokens, ext, dest_dir):
        counter = 1
        while True:
            name = _apply_formula(formula, tokens, counter)
            name = _sanitize_for_filename(name)
            if not name:
                name = f"file_{counter:03d}"
            target = os.path.join(dest_dir, f"{name}{ext}")
            if not os.path.exists(target):
                return target
            counter += 1
            if counter > 99999:
                raise RuntimeError(f"Too many collisions in {dest_dir}")

    def run(self, source_folder, recursive, operation, folder_depth, structure_mode,
            keep_originals, remove_empty, use_ffprobe,
            naming_formula, allowed_extensions, save_log, lang="fa"):
        L = T.get(lang, T["fa"])
        root = source_folder
        if not os.path.isdir(root):
            return f"Folder not found: {root}"

        exts = _parse_extensions(allowed_extensions)
        records = []

        # ===== fix_names =====
        if operation == "fix_names":
            plans = _scan_mojibake_in_tree(root, exts)
            total = len(plans)
            done = 0
            for idx, (old, new, _is_dir) in enumerate(plans):
                self.progress_cb(idx + 1, total)
                if not os.path.exists(old):
                    records.append({"action": "skip", "src": old, "status": "skipped",
                                    "reason": "missing"})
                    continue
                if os.path.exists(new):
                    records.append({"action": "skip", "src": old, "dst": new,
                                    "status": "skipped", "reason": "target_exists"})
                    continue
                try:
                    os.rename(old, new)
                    records.append({"action": "rename", "src": old, "dst": new, "status": "ok"})
                    done += 1
                except Exception as e:
                    records.append({"action": "skip", "src": old, "dst": new,
                                    "status": "skipped", "reason": f"io_error:{e}"})

            paths = self._write_csv(records, root, save_log)
            lines = []
            lines.append(f"{L['sum_operation']}: {L['ops']['fix_names']}")
            lines.append(f"{L['sum_mojibake']}: {done}")
            lines.append(f"{L['sum_skipped']}: {total - done}")
            if paths:
                lines.append("")
                if save_log and len(paths) > 1:
                    lines.append(f"{L['sum_csv_saved']}: {paths[-1]}")
                lines.append(f"{L['sum_csv_undo']}: {paths[0]}")
            return "\n".join(lines)

        # ===== Date / ext / size =====
        calendar = None
        if operation == "gregorian":
            calendar = "Gregorian"
        elif operation == "jalali":
            calendar = "Jalali (Shamsi)"

        formula = _validate_formula(naming_formula)
        need_size = "$" in formula

        # Consolidate existing day folders for date-based ops
        consolidated = 0
        if calendar and structure_mode == "day_folders":
            consolidated = self._consolidate_all(root, folder_depth)

        # Collect files
        files = []
        if recursive:
            for dp, _, fns in os.walk(root):
                files.extend(os.path.join(dp, f) for f in fns if f.lower().endswith(exts))
        else:
            for f in os.listdir(root):
                full = os.path.join(root, f)
                if os.path.isfile(full) and f.lower().endswith(exts):
                    files.append(full)
        files.sort()

        if not files:
            self._write_csv(records, root, save_log)
            return f"{L['sum_no_files']}"

        moved = skipped = 0
        from_fn = from_exif = from_ffp = 0
        protected = set()
        total = len(files)

        for idx, src in enumerate(files):
            self.progress_cb(idx + 1, total)

            ext_l = os.path.splitext(src)[1].lower()
            try:
                meta = self._get_metadata(src, use_ffprobe, need_size)
            except Exception as e:
                records.append({"action": "skip", "src": src, "status": "skipped",
                                "reason": f"read_error:{e}"})
                skipped += 1
                continue

            # ---- Determine destination folder ----
            dest_dir = None
            already = False
            if calendar:
                if self._is_organized_cal(src, root, folder_depth, structure_mode):
                    already = True
                if not already:
                    fdate = meta["date"]
                    if calendar == "Gregorian":
                        y, m, d = fdate.year, fdate.month, fdate.day
                        mname = GREGORIAN_MONTHS.get(m, str(m))
                    else:
                        y, m, d = gregorian_to_jalali(fdate)
                        mname = JALALI_MONTHS.get(m, str(m))

                    date_str = f"{y:04d}{m:02d}{d:02d}"
                    ystr = f"{y:04d}"
                    mstr = f"{m:02d}_{mname}"

                    if folder_depth == "full":
                        base_dir = os.path.join(root, ystr, mstr)
                    elif folder_depth == "skip_year":
                        base_dir = os.path.join(root, mstr)
                    else:
                        base_dir = root

                    if structure_mode == "day_folders":
                        dest_dir = os.path.join(base_dir, f"{d:02d}")
                    else:
                        dest_dir = base_dir
            elif operation == "ext_group":
                grp = _ext_group(ext_l)
                if self._is_organized_named(src, root, grp):
                    already = True
                dest_dir = os.path.join(root, grp)
                fdate = meta["date"]
                d = fdate.day
                date_str = fdate.strftime("%Y%m%d")
            elif operation == "ext_exact":
                ext_name = ext_l.lstrip(".")
                if self._is_organized_named(src, root, ext_name):
                    already = True
                dest_dir = os.path.join(root, ext_name)
                fdate = meta["date"]
                d = fdate.day
                date_str = fdate.strftime("%Y%m%d")
            elif operation == "size":
                bucket = _size_bucket(meta["size_bytes"])
                if self._is_organized_named(src, root, bucket):
                    already = True
                dest_dir = os.path.join(root, bucket)
                fdate = meta["date"]
                d = fdate.day
                date_str = fdate.strftime("%Y%m%d")
            else:
                records.append({"action": "skip", "src": src, "status": "skipped",
                                "reason": "unknown_operation"})
                skipped += 1
                continue

            if already:
                records.append({"action": "skip", "src": src, "status": "skipped",
                                "reason": "already_organized"})
                skipped += 1
                continue

            # Stats
            if meta["date_source"] == "filename":
                from_fn += 1
            elif meta["date_source"] == "exif":
                from_exif += 1
            elif meta["date_source"] == "ffprobe":
                from_ffp += 1

            os.makedirs(dest_dir, exist_ok=True)
            protected.update([dest_dir, os.path.dirname(dest_dir)])

            # Tokens
            stem = os.path.splitext(os.path.basename(src))[0]
            stem = _fix_mojibake(stem)

            parent_name = os.path.basename(os.path.dirname(src))
            parent_name = _fix_mojibake(parent_name)
            if os.path.abspath(os.path.dirname(src)) == os.path.abspath(root):
                parent_name = ""

            tokens = {
                "@": date_str,
                "!": meta["time"],
                "$": (f"{meta['width']}x{meta['height']}"
                       if meta["width"] and meta["height"] else "unknown"),
                "&": stem,
                "^": parent_name,
                "%": f"{d:02d}",
            }

            try:
                dest = self._build_dest(formula, tokens, ext_l or ".jpg", dest_dir)
            except Exception as e:
                records.append({"action": "skip", "src": src, "status": "skipped",
                                "reason": f"name_error:{e}"})
                skipped += 1
                continue

            rec = {"src": src, "dst": dest,
                   "date_used": fdate.strftime("%Y-%m-%d"),
                   "date_source": meta["date_source"], "status": "ok"}

            try:
                if keep_originals:
                    shutil.copy2(src, dest)
                    rec["action"] = "copy"
                else:
                    shutil.move(src, dest)
                    rec["action"] = "move"
                records.append(rec)
                moved += 1
            except Exception as e:
                rec.update({"action": "skip", "status": "skipped",
                            "reason": f"io_error:{e}"})
                records.append(rec)
                skipped += 1

        # Cleanup empty dirs
        if (not keep_originals) and remove_empty:
            for dp, _, _ in os.walk(root, topdown=False):
                if dp == root or dp in protected:
                    continue
                if any(dp.startswith(p + os.sep) for p in protected):
                    continue
                try:
                    if not os.listdir(dp):
                        os.rmdir(dp)
                except OSError:
                    pass

        paths = self._write_csv(records, root, save_log)

        lines = []
        lines.append(f"{L['sum_operation']}: {L['ops'].get(operation, operation)}")
        lines.append(f"{L['sum_formula']}: {formula}")
        lines.append(f"{L['sum_extensions']}: {' '.join(e.lstrip('.') for e in exts)}")
        if consolidated:
            lines.append(f"🧹 Consolidated: {consolidated}")
        lines.append(f"{L['sum_processed']}: {moved}")
        lines.append(f"{L['sum_skipped']}: {skipped}")
        if moved and calendar:
            lines.append("")
            lines.append(f"{L['sum_from_filename']}: {from_fn}")
            lines.append(f"{L['sum_from_exif']}: {from_exif}")
            if use_ffprobe:
                lines.append(f"{L['sum_from_ffprobe']}: {from_ffp}")
        if (not keep_originals) and remove_empty:
            lines.append("")
            lines.append(L["sum_empty_cleaned"])
        if paths:
            lines.append("")
            if save_log and len(paths) > 1:
                lines.append(f"{L['sum_csv_saved']}: {paths[-1]}")
            lines.append(f"{L['sum_csv_undo']}: {paths[0]}")
        return "\n".join(lines)


# ======================================================================
# GUI
# ======================================================================
class App:

    def __init__(self, root):
        self.root = root
        self.lang = "fa"
        self.theme = "light"
        self.has_run = False
        self.working = False

        self._op_en = "gregorian"
        self._depth_en = "full"
        self._struct_en = "day_folders"

        root.geometry("900x820")
        root.minsize(820, 720)

        self._setup_ui()
        self._retranslate()
        self._apply_theme()
        self._show_instructions()

    def _pick_font(self, size=10, bold=False):
        fams = tkfont.families()
        for f in ("Segoe UI", "Tahoma", "Arial"):
            if f in fams:
                return (f, size, "bold") if bold else (f, size)
        return ("TkDefaultFont", size, "bold") if bold else ("TkDefaultFont", size)

    # ---------- UI ----------
    def _setup_ui(self):
        self.header = ttk.Frame(self.root, style="Header.TFrame", padding=10)
        self.header.pack(fill="x", side="top")

        self.logo_canvas = tk.Canvas(self.header, width=46, height=46,
                                       highlightthickness=0, bd=0)
        self.logo_canvas.pack(side="left", padx=(0, 10))

        self.title_label = ttk.Label(self.header, text="", style="HeaderTitle.TLabel",
                                     font=self._pick_font(14, bold=True))
        self.title_label.pack(side="left")

        self.right_box = ttk.Frame(self.header, style="Header.TFrame")
        self.right_box.pack(side="right")

        self.lang_btn = ttk.Button(self.right_box, text="", style="Header.TButton",
                                    command=self._toggle_lang, width=12)
        self.lang_btn.pack(side="left", padx=4)

        self.theme_btn = ttk.Button(self.right_box, text="", style="Header.TButton",
                                     command=self._toggle_theme, width=10)
        self.theme_btn.pack(side="left", padx=4)

        self.subtitle_frame = ttk.Frame(self.root, style="Header.TFrame", padding=(10, 0, 10, 6))
        self.subtitle_frame.pack(fill="x", side="top")

        self.subtitle_label = ttk.Label(self.subtitle_frame, text="", style="HeaderSubtle.TLabel",
                                         font=self._pick_font(9))
        self.subtitle_label.pack(side="left")

        self.website_label = tk.Label(self.subtitle_frame, text="saeedkhalili.com",
                                       cursor="hand2", font=self._pick_font(9, bold=True))
        self.website_label.pack(side="left", padx=(8, 0))
        self.website_label.bind("<Button-1>", lambda e: webbrowser.open("https://saeedkhalili.com"))

        ttk.Separator(self.root, orient="horizontal").pack(fill="x", side="top")

        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)

        # Folder row
        self.folder_row = ttk.Frame(main)
        self.folder_row.pack(fill="x", pady=(0, 10))

        self.folder_label = ttk.Label(self.folder_row, text="")
        self.folder_label.pack(side="left")

        self.folder_var = tk.StringVar()
        ttk.Entry(self.folder_row, textvariable=self.folder_var).pack(
            side="left", fill="x", expand=True, padx=6)

        self.browse_btn = ttk.Button(self.folder_row, text="", command=self._browse)
        self.browse_btn.pack(side="left")

        # Options box
        self.options_box = ttk.LabelFrame(main, text="", padding=10)
        self.options_box.pack(fill="x", pady=(0, 8))

        # Row 1: operation / depth / structure
        opt_row = ttk.Frame(self.options_box)
        opt_row.pack(fill="x")
        opt_row.columnconfigure(1, weight=3)
        opt_row.columnconfigure(3, weight=1)
        opt_row.columnconfigure(5, weight=1)

        self.operation_var = tk.StringVar()
        self.depth_var = tk.StringVar()
        self.structure_var = tk.StringVar()

        self.op_label = ttk.Label(opt_row, text="")
        self.op_label.grid(row=0, column=0, sticky="w", padx=(4, 6), pady=4)
        self.op_combo = ttk.Combobox(opt_row, textvariable=self.operation_var, state="readonly")
        self.op_combo.grid(row=0, column=1, sticky="ew", padx=(0, 14), pady=4)

        self.depth_label = ttk.Label(opt_row, text="")
        self.depth_label.grid(row=0, column=2, sticky="w", padx=(4, 6), pady=4)
        self.depth_combo = ttk.Combobox(opt_row, textvariable=self.depth_var, state="readonly", width=22)
        self.depth_combo.grid(row=0, column=3, sticky="ew", padx=(0, 14), pady=4)

        self.struct_label = ttk.Label(opt_row, text="")
        self.struct_label.grid(row=0, column=4, sticky="w", padx=(4, 6), pady=4)
        self.struct_combo = ttk.Combobox(opt_row, textvariable=self.structure_var, state="readonly", width=18)
        self.struct_combo.grid(row=0, column=5, sticky="ew", padx=(0, 4), pady=4)

        self.op_combo.bind("<<ComboboxSelected>>", lambda e: self._update_en_from_ui())
        self.depth_combo.bind("<<ComboboxSelected>>", lambda e: self._update_en_from_ui())
        self.struct_combo.bind("<<ComboboxSelected>>", lambda e: self._update_en_from_ui())

        # Row 2: checkboxes in one line
        checks_row = ttk.Frame(self.options_box)
        checks_row.pack(fill="x", pady=(10, 0))
        for c in range(5):
            checks_row.columnconfigure(c, weight=1)

        self.recursive_var = tk.BooleanVar(value=True)
        self.keep_originals_var = tk.BooleanVar(value=False)
        self.save_log_var = tk.BooleanVar(value=False)
        self.remove_empty_var = tk.BooleanVar(value=True)
        self.ffprobe_var = tk.BooleanVar(value=True)

        self.check_buttons = {}
        for idx, (key, var) in enumerate([
            ("recursive", self.recursive_var),
            ("keep_originals", self.keep_originals_var),
            ("save_log", self.save_log_var),
            ("remove_empty", self.remove_empty_var),
            ("ffprobe", self.ffprobe_var),
        ]):
            cb = ttk.Checkbutton(checks_row, text="", variable=var)
            cb.grid(row=0, column=idx, sticky="w", padx=6, pady=2)
            self.check_buttons[key] = cb

        # Naming box
        self.naming_box = ttk.LabelFrame(main, text="", padding=10)
        self.naming_box.pack(fill="x", pady=(0, 8))

        nf = ttk.Frame(self.naming_box)
        nf.pack(fill="x")

        formula_row = ttk.Frame(nf)
        formula_row.pack(fill="x", pady=(0, 2))

        self.formula_label = ttk.Label(formula_row, text="")
        self.formula_label.pack(side="left")

        self.formula_var = tk.StringVar(value=DEFAULT_FORMULA)
        self.formula_entry = ttk.Entry(formula_row, textvariable=self.formula_var)
        self.formula_entry.pack(side="left", fill="x", expand=True, padx=6)

        legend_row = ttk.Frame(nf)
        legend_row.pack(fill="x", pady=(0, 8))

        self.legend_label = ttk.Label(legend_row, text="", style="Legend.TLabel",
                                       font=self._pick_font(9))
        self.legend_label.pack(side="left", padx=(0, 0))

        ext_row = ttk.Frame(nf)
        ext_row.pack(fill="x")

        self.ext_label = ttk.Label(ext_row, text="")
        self.ext_label.pack(side="left")

        self.ext_var = tk.StringVar(value=DEFAULT_EXTENSIONS)
        self.ext_entry = ttk.Entry(ext_row, textvariable=self.ext_var)
        self.ext_entry.pack(side="left", fill="x", expand=True, padx=6)

        # Run + Undo
        self.run_box = ttk.Frame(main)
        self.run_box.pack(fill="x", pady=(0, 8))

        self.run_btn = ttk.Button(self.run_box, text="", style="Accent.TButton",
                                   command=self._start)
        self.run_btn.pack(side="left")

        self.progress = ttk.Progressbar(self.run_box, orient="horizontal", mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=10)

        self.progress_label = ttk.Label(self.run_box, text="")
        self.progress_label.pack(side="left", padx=(0, 10))

        self.undo_btn = ttk.Button(self.run_box, text="", command=self._undo)
        self.undo_btn.pack(side="right")

        # Summary
        self.output_box = ttk.LabelFrame(main, text="", padding=6)
        self.output_box.pack(fill="both", expand=True)

        self.output = scrolledtext.ScrolledText(
            self.output_box, wrap="word", height=12,
            font=self._pick_font(10), state="disabled",
            relief="flat", borderwidth=0,
        )
        self.output.pack(fill="both", expand=True)

        # Status bar
        self.status = ttk.Label(self.root, text="", style="Status.TLabel",
                                 anchor="w", relief="sunken", padding=4)
        self.status.pack(fill="x", side="bottom")

    # ---------- toggles ----------
    def _toggle_lang(self):
        self._update_en_from_ui()
        self.lang = "en" if self.lang == "fa" else "fa"
        self._retranslate()
        if not self.has_run:
            self._show_instructions()

    def _toggle_theme(self):
        self.theme = "dark" if self.theme == "light" else "light"
        self._apply_theme()

    def _update_en_from_ui(self):
        tr = T[self.lang]
        self._op_en = self._lookup_en(self.operation_var.get(), tr["ops"])
        self._depth_en = self._lookup_en(self.depth_var.get(), tr["depth_vals"])
        self._struct_en = self._lookup_en(self.structure_var.get(), tr["struct_vals"])

    @staticmethod
    def _lookup_en(display, mapping):
        for k, v in mapping.items():
            if v == display:
                return k
        return list(mapping.keys())[0]

    # ---------- retranslate ----------
    def _retranslate(self):
        tr = T[self.lang]
        self.root.title(tr["title"])

        self.title_label.configure(text=tr["title"])
        self.subtitle_label.configure(text=tr["subtitle"])
        self.website_label.configure(text=tr["website"])
        self.lang_btn.configure(text=tr["lang_btn"])

        if self.theme == "light":
            self.theme_btn.configure(text=tr["theme_dark"])
        else:
            self.theme_btn.configure(text=tr["theme_light"])

        self.folder_label.configure(text=tr["source_folder"])
        self.browse_btn.configure(text=tr["browse"])

        self.options_box.configure(text=tr["options"])
        self.op_label.configure(text=tr["operation"])
        self.depth_label.configure(text=tr["depth"])
        self.struct_label.configure(text=tr["structure"])

        self.op_combo.configure(values=list(tr["ops"].values()))
        self.depth_combo.configure(values=list(tr["depth_vals"].values()))
        self.struct_combo.configure(values=list(tr["struct_vals"].values()))

        self.operation_var.set(tr["ops"].get(self._op_en, list(tr["ops"].values())[0]))
        self.depth_var.set(tr["depth_vals"].get(self._depth_en, list(tr["depth_vals"].values())[0]))
        self.structure_var.set(tr["struct_vals"].get(self._struct_en, list(tr["struct_vals"].values())[0]))

        for key, cb in self.check_buttons.items():
            cb.configure(text=tr[key])

        self.naming_box.configure(text=tr["naming"])
        self.formula_label.configure(text=tr["formula"])
        self.legend_label.configure(text=tr["legend"])
        self.ext_label.configure(text=tr["extensions"])

        self.run_btn.configure(text=tr["start"])
        self.undo_btn.configure(text=tr["undo"])
        self.output_box.configure(text=tr["summary"])

        if not self.working:
            self.status.configure(text=tr["ready"])

        self.output.configure(font=self._pick_font(10))
        self._draw_logo()

    # ---------- logo ----------
    def _draw_logo(self):
        if not hasattr(self, "logo_canvas"):
            return
        c = self.logo_canvas
        c.delete("all")

        if self.theme == "dark":
            bg = "#181818"
            edge = "#f0f8ff"
        else:
            bg = "#ffffff"
            edge = "#ffffff"

        top_color = "#d4ecff"
        left_color = "#9dc0d9"
        right_color = "#6d95b3"

        c.configure(bg=bg)
        cx = 23
        top_pts = [(cx, 5), (39, 14), (cx, 23), (7, 14)]
        left_pts = [(7, 14), (cx, 23), (cx, 39), (7, 30)]
        right_pts = [(cx, 23), (39, 14), (39, 30), (cx, 39)]

        def flat(pts):
            return [coord for pt in pts for coord in pt]

        c.create_polygon(flat(left_pts), fill=left_color, outline="")
        c.create_polygon(flat(right_pts), fill=right_color, outline="")
        c.create_polygon(flat(top_pts), fill=top_color, outline="")

        c.create_polygon(flat(top_pts), fill="", outline=edge, width=1.2)
        c.create_polygon(flat(left_pts), fill="", outline=edge, width=1.2)
        c.create_polygon(flat(right_pts), fill="", outline=edge, width=1.2)

        c.create_line(cx - 6, 11, cx + 1, 15, fill="#ffffff", width=1.3)
        c.create_line(cx + 1, 15, cx + 6, 12, fill="#ffffff", width=1.3)
        c.create_oval(cx - 3, 10, cx, 13, fill="#ffffff", outline="")

    # ---------- theme ----------
    def _apply_theme(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        if self.theme == "dark":
            bg = "#1e1e1e"; fg = "#e6e6e6"; panel = "#252526"
            field = "#2d2d30"; btn = "#3a3a3d"; btn_hover = "#4a4a4d"
            accent = "#4a8cf7"; header = "#181818"; border = "#3a3a3d"
            subtle = "#9a9a9a"
        else:
            bg = "#f5f5f7"; fg = "#1c1c1e"; panel = "#ffffff"
            field = "#ffffff"; btn = "#e8e8ed"; btn_hover = "#dcdce1"
            accent = "#2563eb"; header = "#ffffff"; border = "#d8d8dd"
            subtle = "#6e6e73"

        self.root.configure(bg=bg)
        style.configure("TFrame", background=bg)
        style.configure("Header.TFrame", background=header)
        style.configure("TLabel", background=bg, foreground=fg)
        style.configure("HeaderTitle.TLabel", background=header, foreground=fg)
        style.configure("HeaderSubtle.TLabel", background=header, foreground=subtle)
        style.configure("Legend.TLabel", background=bg, foreground=subtle)
        style.configure("Status.TLabel", background=panel, foreground=fg)

        style.configure("TLabelframe", background=bg, foreground=fg, bordercolor=border)
        style.configure("TLabelframe.Label", background=bg, foreground=fg)

        style.configure("TButton", background=btn, foreground=fg, bordercolor=border)
        style.map("TButton", background=[("active", btn_hover)], foreground=[("active", fg)])

        style.configure("Header.TButton", background=btn, foreground=fg, bordercolor=border)
        style.map("Header.TButton", background=[("active", btn_hover)])

        style.configure("Accent.TButton", background=accent, foreground="#ffffff", bordercolor=accent)
        style.map("Accent.TButton",
                  background=[("active", "#3a7ce7"), ("pressed", "#2a6cd7")])

        style.configure("TCheckbutton", background=bg, foreground=fg)
        style.map("TCheckbutton", background=[("active", bg)])

        style.configure("TEntry", fieldbackground=field, foreground=fg, bordercolor=border)
        style.configure("TCombobox", fieldbackground=field, foreground=fg,
                        background=btn, bordercolor=border, arrowcolor=fg)
        style.map("TCombobox",
                  fieldbackground=[("readonly", field)],
                  foreground=[("readonly", fg)],
                  background=[("readonly", btn)])

        style.configure("Horizontal.TProgressbar", background=accent,
                        troughcolor=field, bordercolor=border)

        self.website_label.configure(bg=header, fg=accent)
        self.output.configure(bg=field, fg=fg, insertbackground=fg,
                              selectbackground=accent, selectforeground="#ffffff")

        if not self.has_run:
            self._show_instructions()

        tr = T[self.lang]
        self.theme_btn.configure(
            text=tr["theme_dark"] if self.theme == "light" else tr["theme_light"]
        )
        self._draw_logo()

    # ---------- show text ----------
    def _show_instructions(self):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.tag_configure("instructions", justify="center")
        self.output.insert("end", T[self.lang]["instructions"], "instructions")
        self.output.configure(state="disabled")

    def _show_summary(self, text):
        self.has_run = True
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.tag_configure("summary", justify="center")
        self.output.insert("end", text, "summary")
        self.output.configure(state="disabled")

    # ---------- browse ----------
    def _browse(self):
        title = "انتخاب پوشه" if self.lang == "fa" else "Choose the folder to organize"
        folder = filedialog.askdirectory(title=title)
        if folder:
            self.folder_var.set(folder)

    # ---------- progress ----------
    def _set_progress(self, cur, total):
        def _do():
            if total <= 0:
                return
            self.progress["maximum"] = total
            self.progress["value"] = cur
            self.progress_label.configure(text=f"{cur} / {total}")
        self.root.after(0, _do)

    # ---------- undo ----------
    def _undo(self):
        if self.working:
            return
        tr = T[self.lang]
        csv_path = _temp_csv_path()
        if not os.path.isfile(csv_path):
            self._show_summary(tr["undo_nothing"])
            return

        if not messagebox.askyesno(tr["undo_title"], tr["undo_confirm"]):
            return

        undone, skipped, failed, err = _undo_from_csv(csv_path)

        if err:
            self._show_summary(err)
            return

        try:
            os.remove(csv_path)
        except OSError:
            pass

        msg = tr["undo_result"].format(undone=undone, skipped=skipped, failed=failed)
        self._show_summary(msg)
        self.status.configure(text=tr["done"])

    # ---------- start ----------
    def _start(self):
        if self.working:
            return
        folder = self.folder_var.get().strip()
        if not folder or not os.path.isdir(folder):
            messagebox.showerror(T[self.lang]["error_title"], T[self.lang]["no_folder"])
            return

        self._update_en_from_ui()

        self.has_run = True
        self.working = True
        self.run_btn.configure(state="disabled")
        self.undo_btn.configure(state="disabled")
        self.progress["value"] = 0
        self.progress_label.configure(text="")

        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.tag_configure("working", justify="center")
        self.output.insert("end", T[self.lang]["working"], "working")
        self.output.configure(state="disabled")

        self.status.configure(text=T[self.lang]["running"])
        lang = self.lang
        formula = self.formula_var.get()
        exts = self.ext_var.get()

        op = self._op_en
        depth = self._depth_en
        struct = self._struct_en
        keep = self.keep_originals_var.get()
        save_log = self.save_log_var.get()
        recursive = self.recursive_var.get()
        remove_empty = self.remove_empty_var.get()
        use_ffprobe = self.ffprobe_var.get()

        def worker():
            try:
                engine = OrganizerEngine(
                    log_cb=lambda m: self.root.after(0, lambda mm=m: print(mm)),
                    progress_cb=self._set_progress,
                )
                summary = engine.run(
                    source_folder=folder,
                    recursive=recursive,
                    operation=op,
                    folder_depth=depth,
                    structure_mode=struct,
                    keep_originals=keep,
                    remove_empty=remove_empty,
                    use_ffprobe=use_ffprobe,
                    naming_formula=formula,
                    allowed_extensions=exts,
                    save_log=save_log,
                    lang=lang,
                )
                self.root.after(0, lambda: self._show_summary(summary))
                self.root.after(0, lambda: self.status.configure(text=T[lang]["done"]))
            except Exception as e:
                tb = traceback.format_exc()
                self.root.after(0, lambda: self._show_summary(f"ERROR: {e}\n\n{tb}"))
                self.root.after(0, lambda: self.status.configure(text=T[lang]["error"]))
            finally:
                self.root.after(0, self._finish)

        threading.Thread(target=worker, daemon=True).start()

    def _finish(self):
        self.working = False
        self.run_btn.configure(state="normal")
        self.undo_btn.configure(state="normal")


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()