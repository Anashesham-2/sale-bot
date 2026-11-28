import concurrent.futures
import html
import json
import os
import re
import statistics
import threading
import time
from urllib.parse import quote_plus
import requests

import product_intelligence as pi

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MARKET_CACHE_FILE = os.path.join(BASE_DIR, ".market_price_cache.json")
MAIN_HISTORY_FILE = os.path.join(BASE_DIR, "price_history.json")
MARKET_CACHE_TTL = 12 * 3600  # 12 ساعة كاش لتسريع الفحص ومنع الحظر

_UA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8,en;q=0.7",
}

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٬٫", "0123456789,.")
_cache_lock = threading.Lock()
_market_cache = {}
if os.path.exists(MARKET_CACHE_FILE):
    try:
        with open(MARKET_CACHE_FILE, "r", encoding="utf-8") as _cf:
            _market_cache = json.load(_cf) or {}
    except Exception:
        _market_cache = {}

# كاش خفيف للقراءة فقط من price_history.json لخدمة المقارنة العكسية (أمازون <-> نون) بدون تعديل الملف
_readonly_hist_cache = {"mtime": 0.0, "data": {}}


def save_market_cache():
    with _cache_lock:
        now = time.time()
        pruned = {
            k: v for k, v in _market_cache.items()
            if isinstance(v, dict) and now - (v.get("ts") or 0) < MARKET_CACHE_TTL
        }
        if len(pruned) > 2500:
            items = sorted(pruned.items(), key=lambda kv: kv[1].get("ts", 0), reverse=True)[:2000]
            pruned = dict(items)
        _market_cache.clear()
        _market_cache.update(pruned)
        try:
            with open(MARKET_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(_market_cache, f, ensure_ascii=False, separators=(",", ":"))
        except Exception:
            pass


def _get_readonly_main_history():
    try:
        if not os.path.exists(MAIN_HISTORY_FILE):
            return {}
        mt = os.path.getmtime(MAIN_HISTORY_FILE)
        if mt != _readonly_hist_cache["mtime"]:
            with open(MAIN_HISTORY_FILE, "r", encoding="utf-8") as f:
                _readonly_hist_cache["data"] = json.load(f) or {}
            _readonly_hist_cache["mtime"] = mt
        return _readonly_hist_cache["data"]
    except Exception:
        return {}


def _to_float(val):
    if val is None:
        return None
    s = str(val).translate(_AR_DIGITS)
    m = re.search(r'(\d[\d,]*(?:\.\d+)?)', s)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 1. كاشف فخ مصاريف الشحن المخفية (Shipping Trap Detector)
# ---------------------------------------------------------------------------
def parse_shipping_fee_egp(delivery_text):
    """
    يستخرج قيمة مصاريف الشحن بالجنيه من سطر التوصيل في صفحة أمازون أو نون:
    - "توصيل مجاني" / "FREE delivery" -> 0.0
    - "توصيل مقابل 95.00 ج.م" / "EGP 110.00 delivery" -> 95.0 / 110.0
    - لو لم يظهر نص شحن واضح -> None
    """
    if not delivery_text:
        return None
    t = re.sub(r'\s+', ' ', str(delivery_text).translate(_AR_DIGITS)).strip()
    if not t:
        return None
    if re.search(r'مجاني|مجاناً|مجانا|\bfree\s*(?:delivery|shipping)\b', t, re.I):
        # نتأكد ألا يكون مشروطاً بحد أدنى بعيد فقط مع وجود رقم رسوم صريح قبله
        m_paid_before = re.search(
            r'(?:توصيل\s*(?:مقابل|بـ)|رسوم\s*(?:الشحن|التوصيل))\s*(?:جنيه|ج\.م|EGP)?\s*(\d[\d,]*(?:\.\d+)?)',
            t, re.I,
        )
        if not m_paid_before:
            return 0.0

    patterns = [
        r'(?:توصيل|شحن)\s*(?:مقابل|بقيمة|بسعر|برسوم)?\s*(?:جنيه|ج\.م|EGP|LE)?\s*(\d{2,4}(?:\.\d+)?)',
        r'(\d{2,4}(?:\.\d+)?)\s*(?:جنيه|ج\.م|EGP|LE)\s*(?:توصيل|شحن|رسوم\s*التوصيل|delivery|shipping)',
        r'(?:EGP|LE|ج\.م|جنيه)\s*(\d{2,4}(?:\.\d+)?)\s*(?:delivery|shipping)',
        r'(?:delivery|shipping)\s*(?:for|fee)?\s*(?:EGP|LE)?\s*(\d{2,4}(?:\.\d+)?)',
    ]
    for pat in patterns:
        m = re.search(pat, t, re.I)
        if m:
            fee = _to_float(m.group(1))
            if fee is not None and 0 <= fee <= 1500:
                return fee
    return None


def is_shipping_trap(price, list_price=None, shipping_fee=None, market_median=None):
    """
    يرجع (True, reason) فقط عندما يكون الشحن فخاً مبالغاً فيه من بائع خارجي يبتلع الخصم.
    الشحن الطبيعي الرمزي لأمازون/نون (مجاني أو حتى 55 ج.م) لا يُمس إطلاقاً!
    """
    if shipping_fee is None or price is None or shipping_fee <= 55:
        return False, ""
    total_cost = price + shipping_fee
    # حالة 1: شحن مبالغ فيه (>= 65 ج.م) ويساوي 45%+ من سعر المنتج الرخيص نفسه
    if price <= 350 and shipping_fee >= max(65.0, price * 0.45):
        if not list_price or total_cost >= list_price * 0.88:
            return True, f"فخ شحن مرتفع ({shipping_fee:.0f} ج.م شحن على منتج بـ {price:.0f} ج.م)"
    # حالة 2: السعر شامل الشحن يلغي الخصم المزعوم تماماً
    if list_price and list_price > price and shipping_fee >= 75:
        if total_cost >= list_price * 0.93:
            return True, f"الشحن ({shipping_fee:.0f} ج.م) يبتلع الخصم بالكامل (الإجمالي {total_cost:.0f} ج.م)"
    # حالة 3: السعر شامل الشحن أغلى من سعر السوق المعتاد
    if market_median and shipping_fee >= 70 and total_cost >= market_median * 0.98:
        return True, f"السعر مع الشحن ({total_cost:.0f} ج.م) مساوٍ أو أغلى من سعر السوق ({market_median:.0f} ج.م)"
    return False, ""


# ---------------------------------------------------------------------------
# 2. مطابقة الهوية والمواصفات الصارمة (لمنع مقارنة حجم أو موديل مختلف)
# ---------------------------------------------------------------------------
_STOP_MATCH_WORDS = {
    "من", "مع", "في", "على", "إلى", "الى", "عن", "أو", "او", "و", "كل", "جميع",
    "جديد", "أصلي", "اصلي", "عرض", "خصم", "مجانا", "مجاناً", "عبوة", "قطعة",
    "ماركة", "براند", "موديل", "طراز", "لون", "أسود", "اسود", "أبيض", "ابيض",
    "أزرق", "ازرق", "أحمر", "احمر", "وردي", "بينك", "ذهبي", "فضي", "رمادي", "بيج",
    "the", "and", "for", "with", "from", "new", "original", "pack", "black", "white",
    "blue", "red", "pink", "gold", "silver", "grey", "gray", "beige", "egypt", "official",
}

_ACCESSORY_GUARD_RE = re.compile(
    r'(?:\b(?:جراب|كفر|حافظة|واقي\s*شاش[ةه]|شاش[ةه]\s*حماية|لاصق[ةه]|سكرين|سوار|أستيك|استيك|غطاء|شنطة\s*حماية|سيليكون|ورق\s*قلاية|فلتر\s*بديل|قطع\s*غيار|متوافق\s*مع)\b|'
    r'\b(?:case|cover|screen\s*protector|tempered\s*glass|strap|band|sleeve|pouch|silicone\s*case|liner|replacement\s*filter|compatible\s*with)\b)',
    re.I,
)


def _extract_pack_qty(t):
    """يكتشف عدد القطع/العبوات في العنوان (مثل قطعتين، عبوة من 3، 2 Pack، 1+1) لمنع مقارنة عبوة مجمعة بقطعة فردية."""
    if re.search(r'\b(?:قطعتين|عبوتين|عدد\s*2|1\s*\+\s*1|twin\s*pack|double\s*pack)\b', t, re.I):
        return 2
    if re.search(r'\b(?:3\s*قطع|ثلاث\s*قطع|2\s*\+\s*1|triple\s*pack)\b', t, re.I):
        return 3
    for pat in (
        r'(?:عبوة\s*من|مجموعة\s*من|مكون[ةه]?\s*من|عدد|pack\s*of|set\s*of)\s*([2-9]|1[02])\b',
        r'\b([2-9]|1[02])\s*(?:قطع[ةه]?|عبوات|زجاجات|علب|أكياس|pcs|pieces|packs|bottles)\b',
        r'\b([2-6])\s*[x×]\s*\d+\s*(?:ml|مل|g|جم|جرام)\b',
    ):
        m = re.search(pat, t, re.I)
        if m:
            return int(m.group(1))
    return 1


def _extract_tier_flags(t):
    """يميز فئات الإصدارات الفرعية (مثل Pro / Max / Ultra / Plus / Lite / Mini / FE / NC) لمنع خلط R50i مع R50i NC أو Note 13 مع Note 13 Pro."""
    flags = set()
    patterns = (
        ("pro", r'\b(?:pro|برو)\b'),
        ("max", r'\b(?:max|ماكس)\b'),
        ("ultra", r'\b(?:ultra|ألترا|الترا)\b'),
        ("plus", r'(?:(?<=\d)\+|\b(?:plus|بلس)\b)'),
        ("lite", r'\b(?:lite|لايت)\b'),
        ("mini", r'\b(?:mini|ميني)\b'),
        ("fe", r'\bfe\b'),
        ("nc", r'\b(?:nc|anc)\b|إلغاء\s*الضوضاء|الغاء\s*الضوضاء'),
    )
    for name, pat in patterns:
        if re.search(pat, t, re.I):
            flags.add(name)
    return frozenset(flags)


def _extract_unit_signature(text):
    """يستخرج البصمة الرقمية للسعة/الحجم/عدد القطع/الإصدار (مثل 256gb، 200ml، Pro، NC، 2 pack) لمنع مقارنة إصدارين مختلفين."""
    t = str(text or "").translate(_AR_DIGITS).lower()
    sigs = {
        "pack_qty": _extract_pack_qty(t),
        "tiers": _extract_tier_flags(t),
    }
    # تخزين / رام
    gb_vals = sorted({
        int(m.group(1)) for m in re.finditer(r'(\d{1,4})\s*(?:gb|جيجا(?:بايت)?)\b', t)
        if int(m.group(1)) in (2, 3, 4, 6, 8, 12, 16, 24, 32, 64, 128, 256, 512, 1024)
    })
    if gb_vals:
        high_gb = [v for v in gb_vals if v >= 32]
        low_gb = [v for v in gb_vals if v <= 24]
        if high_gb:
            sigs["storage_gb"] = max(high_gb)
        if low_gb and (high_gb or len(gb_vals) == 1):
            sigs["ram_gb"] = min(low_gb)
    for m in re.finditer(r'(\d)\s*(?:tb|تيرا(?:بايت)?)\b', t):
        sigs["storage_gb"] = max(sigs.get("storage_gb", 0), int(m.group(1)) * 1024)
    # الجيل الشبكي للهواتف (4G vs 5G)
    if re.search(r'\b5g\b', t):
        sigs["net_gen"] = 5
    elif re.search(r'\b4g\b', t):
        sigs["net_gen"] = 4
    # حجم السوائل (مل / لتر)
    for m in re.finditer(r'(\d{2,4})\s*(?:ml|مل(?:لي|ل)?)\b', t):
        sigs["vol_ml"] = int(m.group(1))
    for m in re.finditer(r'(\d{1,2}(?:\.\d)?)\s*(?:l|liter|لتر)\b', t):
        val_l = float(m.group(1))
        if 0.3 <= val_l <= 25:
            sigs["vol_ml"] = int(round(val_l * 1000))
    # الوزن (جم / كجم)
    for m in re.finditer(r'(\d{2,4})\s*(?:g|gm|جم|جرام)\b', t):
        sigs["wt_g"] = int(m.group(1))
    # مقاس الشاشة بالبوصة
    for m in re.finditer(r'\b(22|24|27|32|34|40|43|50|55|58|65|75)\s*(?:inch|بوصة|انش|\")\b', t):
        sigs["inch"] = int(m.group(1))
    return sigs


def _extract_model_codes(text, brand_en=""):
    """يستخرج أكواد الموديل المميزة (مثل r50i, a15, g34wqi, i5-13420h, hd9252, a3959)."""
    s = str(text or "").translate(_AR_DIGITS)
    b_low = (brand_en or "").lower()
    codes = set()
    for m in re.finditer(r'\b([A-Za-z]{1,5}[-]?[0-9]{2,5}[A-Za-z0-9]{0,4}|[0-9]{2,4}[A-Za-z]{1,4})\b', s):
        tok = m.group(1).lower().replace("-", "")
        # استبعاد الوحدات الشائعة حتى لا تعامل كموديل
        if re.fullmatch(r'\d+(?:gb|tb|mb|ml|gm|kg|cm|mm|hz|mah|wh|w|v|mp|fps|pcs|spf)', tok):
            continue
        if tok in ("5g", "4g", "2k", "4k", "3d", "ps4", "ps5", "usb", "cat6", "cat8", "ddr4", "ddr5", "spf50", "spf30"):
            continue
        if b_low and tok == re.sub(r'[^a-z0-9]', '', b_low):
            continue
        codes.add(tok)
    return codes


def _core_tokens(text, brand_en=""):
    norm = pi.norm_ar_token(str(text or "").translate(_AR_DIGITS))
    b_norm = pi.norm_ar_token(brand_en)
    out = set()
    for w in norm.split():
        if len(w) < 2 or w in _STOP_MATCH_WORDS:
            continue
        if b_norm and w in b_norm.split():
            continue
        out.add(w)
    return out


def _is_same_product_match(target_title_ar, target_title_en, brand_en, deal_price, cand_title, cand_price):
    """يتحقق بصرامة أن المنتج الخارجي هو نفس المنتج والموديل والحجم وليس إكسسواراً أو حجماً آخر."""
    if not cand_title or not cand_price or cand_price <= 0 or not deal_price or deal_price <= 0:
        return False
    # استبعاد أي تفاوت سعري جنوني يدل على منتج مختلف أو عبوة جملة (أقل من 35% أو أكثر من 3.2 أضعاف)
    ratio = cand_price / deal_price
    if ratio < 0.35 or ratio > 3.2:
        return False

    tgt_full = f"{target_title_ar or ''} {target_title_en or ''}"
    tgt_is_acc = bool(_ACCESSORY_GUARD_RE.search(tgt_full))
    cand_is_acc = bool(_ACCESSORY_GUARD_RE.search(cand_title))
    if tgt_is_acc != cand_is_acc:
        return False

    # التحقق من الماركة إن وجدت
    if brand_en and len(brand_en) >= 2:
        if not pi._title_contains_brand(cand_title, brand_en):
            return False

    # التحقق من عدد العبوات وفئة الإصدار (Pro/NC/...) والسعة / الحجم عند توفرهما في الطرفين
    sig_t = _extract_unit_signature(tgt_full)
    sig_c = _extract_unit_signature(cand_title)
    if sig_t.get("pack_qty", 1) != sig_c.get("pack_qty", 1):
        return False
    if sig_t.get("tiers", frozenset()) != sig_c.get("tiers", frozenset()):
        return False
    for k_exact in ("ram_gb", "net_gen"):
        if k_exact in sig_t and k_exact in sig_c and sig_t[k_exact] != sig_c[k_exact]:
            return False
    for k_u in ("storage_gb", "vol_ml", "wt_g", "inch"):
        if k_u in sig_t and k_u in sig_c:
            v1, v2 = sig_t[k_u], sig_c[k_u]
            if abs(v1 - v2) / max(v1, v2, 1) > 0.15:
                return False

    # التحقق من كود الموديل (إن وجد كود موديل صريح مثل R50i أو A15 أو G34WQi)
    t_codes = _extract_model_codes(tgt_full, brand_en=brand_en)
    c_codes = _extract_model_codes(cand_title, brand_en=brand_en)
    if t_codes:
        if c_codes:
            if not (t_codes & c_codes):
                return False
        else:
            # لو الهدف له موديل صريح والمرشح بلا أي رقم موديل في عنوانه، نشترط تطابقاً نصياً عالياً جداً
            cand_low = cand_title.lower().replace("-", "")
            if not any(tc in cand_low for tc in t_codes):
                return False

    # نسبة تقاطع الكلمات الجوهرية (بالعربي أو الإنجليزي)
    ar_t = _core_tokens(target_title_ar, brand_en)
    en_t = _core_tokens(target_title_en, brand_en)
    c_toks = _core_tokens(cand_title, brand_en)
    best_overlap = 0.0
    for ref_set in (ar_t, en_t):
        if ref_set:
            denom = min(len(ref_set), 5)
            ov = len(ref_set & c_toks) / max(denom, 1)
            best_overlap = max(best_overlap, ov)

    # لو الماركة + كود الموديل متطابقان تماماً (مثل Anker + R50i)، يكفي overlap >= 0.25
    if t_codes and (t_codes & c_codes) and brand_en:
        return best_overlap >= 0.20 or len(t_codes & c_codes) >= 1
    return best_overlap >= 0.50


# ---------------------------------------------------------------------------
# 3. محركات البحث السريعة في المتاجر المصرية (B.TECH / 2B / eParkville / Bloom)
# ---------------------------------------------------------------------------
def _build_search_query(name_ar, name_en, brand_en=""):
    """يبني جملة بحث مركزة ودقيقة (الماركة + الموديل/الاسم الأساسي) لأفضل نتائج في متاجر مصر."""
    src = (name_en or "").strip()
    if src and len(src) >= 5:
        # نأخذ أول 5 كلمات جوهرية من العنوان الإنجليزي النظيف (الأدق في موديلات الإلكترونيات والتجميل)
        clean_en = re.sub(r'[^\w\s\.\-\+]', ' ', src)
        toks = [w for w in clean_en.split() if w.lower() not in _STOP_MATCH_WORDS]
        q = " ".join(toks[:5]).strip()
        if brand_en and brand_en.lower() not in q.lower():
            q = f"{brand_en} {q}".strip()
        return q[:65]
    clean_ar = re.sub(r'—.*$', '', name_ar or "").strip()
    toks_ar = [w for w in clean_ar.split() if w not in _STOP_MATCH_WORDS]
    return " ".join(toks_ar[:5])[:65]


def _search_btech(query, timeout=4.2):
    """يبحث في B.TECH مصر ويستخرج السعر النقدي الفعلي (final_price) للمنتجات المتوفرة فقط."""
    out = []
    if not query:
        return out
    try:
        r = requests.get(
            f"https://btech.com/ar/s?q={quote_plus(query)}",
            headers=_UA_HEADERS,
            timeout=timeout,
        )
        if not r.ok or len(r.text) < 2000:
            return out
        # بيانات B.TECH مبنية بـ Next.js RSC وتحتوي على كائنات JSON مهربة بداخلها name + slug + final_price + is_in_stock
        unesc = r.text.replace('\\"', '"')
        pattern = re.compile(
            r'"name"\s*:\s*"([^"]{6,160})"\s*,\s*"brand"\s*:\s*"([^"]{0,50})".*?'
            r'"price"\s*:\s*\{\s*"final_price"\s*:\s*([\d.]+).*?'
            r'"is_in_stock"\s*:\s*(true|false).*?'
            r'"slug"\s*:\s*"([^"]{4,160})"',
            re.S,
        )
        for m in pattern.finditer(unesc):
            nm, br, pr_s, in_stk, slug = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
            if in_stk != "true":
                continue
            pr = _to_float(pr_s)
            if pr and pr >= 25:
                slug_words = slug.replace("-", " ")
                out.append(("بي تك", f"{nm} {br} {slug_words}", pr))
            if len(out) >= 8:
                break
    except Exception:
        pass
    return out


def _search_2b(query, timeout=4.2):
    """يبحث في 2B مصر عبر واجهة الإكمال التلقائي السريعة (AJAX JSON)."""
    out = []
    if not query:
        return out
    try:
        headers = dict(_UA_HEADERS)
        headers["X-Requested-With"] = "XMLHttpRequest"
        r = requests.get(
            "https://2b.com.eg/ar/amasty_xsearch/autocomplete/index/",
            params={"q": query},
            headers=headers,
            timeout=timeout,
        )
        if not r.ok:
            return out
        txt = r.text
        try:
            j = r.json()
            txt = json.dumps(j, ensure_ascii=False)
        except Exception:
            pass
        # استخراج اسم المنتج والسعر النهائي من كروت 2B المرتجعة
        unesc = html.unescape(txt.replace('\\"', '"').replace("\\/", "/"))
        for m in re.finditer(
            r'class="product-item-link"[^>]*>\s*([^<]{6,150})\s*</a>.*?(?:data-price-amount="([\d.]+)"|([\d,]+(?:\.\d+)?)\s*(?:ج\.م|جنيه|EGP))',
            unesc,
            re.S | re.I,
        ):
            nm = re.sub(r'\s+', ' ', m.group(1)).strip()
            pr = _to_float(m.group(2) or m.group(3))
            if nm and pr and pr >= 25:
                out.append(("2B", nm, pr))
            if len(out) >= 6:
                break
    except Exception:
        pass
    return out


def _search_eparkville(query, timeout=4.2):
    """يبحث في eParkville (الوكيل الرسمي في مصر لمنتجات لاروش بوزيه وفيشي وسيرافي ولوريال وغارنييه)."""
    out = []
    if not query:
        return out
    try:
        r = requests.get(
            "https://eparkville.com/search",
            params={"q": query, "type": "product"},
            headers=_UA_HEADERS,
            timeout=timeout,
        )
        if not r.ok or len(r.text) < 2000:
            return out
        body = r.text.split("<body", 1)[-1]
        for m in re.finditer(
            r'<h3[^>]*class="([^"]*(?:product-item|text-title)[^"]*)"[^>]*>(.*?)</h3>.*?class="product-item__price-main"[^>]*>(.*?)</span>\s*</span>',
            body,
            re.S | re.I,
        ):
            h3_cls = (m.group(1) or "").lower()
            if "mobile-menu-promoted" in h3_cls:
                continue
            nm = re.sub(r'<[^>]+>|\s+', ' ', html.unescape(m.group(2))).strip()
            pr_raw = re.sub(r'<[^>]+>|\s+', ' ', html.unescape(m.group(3))).strip()
            pr = _to_float(pr_raw)
            if nm and pr and pr >= 25:
                out.append(("eParkville", nm, pr))
            if len(out) >= 10:
                break
    except Exception:
        pass
    return out


def _search_bloom_pharmacy(query, timeout=4.0):
    """يبحث في صيدليات ومتجر التجميل Bloom Pharmacy عبر JSON API السريع."""
    out = []
    if not query:
        return out
    try:
        r = requests.get(
            "https://www.bloompharmacy.com/search/suggest.json",
            params={"q": query, "resources[type]": "product", "resources[limit]": "8"},
            headers=_UA_HEADERS,
            timeout=timeout,
        )
        if not r.ok:
            return out
        prods = ((r.json().get("resources") or {}).get("results") or {}).get("products") or []
        for p in prods:
            if p.get("available") is False:
                continue
            nm = str(p.get("title") or "").strip()
            pr = _to_float(p.get("price"))
            if nm and pr and pr >= 25:
                out.append(("بلوم فارماسي", nm, pr))
    except Exception:
        pass
    return out


def _search_rival_store_history(name_ar, name_en, brand_en, deal_price, current_store):
    """يقارن السعر مع المتجر المنافس (أمازون <-> نون) من قاعدة سجل الأسعار المحلية (قراءة فقط وبدون أي تأخير شبكي)."""
    out = []
    hist = _get_readonly_main_history()
    if not hist:
        return out
    is_amz_now = str(current_store).lower() == "amazon"
    now = time.time()
    for u, ent in hist.items():
        if not isinstance(ent, dict):
            continue
        u_is_amz = "amazon." in u.lower()
        if u_is_amz == is_amz_now:
            continue
        pts = ent.get("prices") or []
        if not pts:
            continue
        last_ts, last_p = pts[-1][0], pts[-1][1]
        if now - last_ts > 21 * 86400:
            continue
        cand_nm = ent.get("last_sent_name_ar") or ent.get("title_key") or ""
        if len(cand_nm) < 6:
            continue
        if _is_same_product_match(name_ar, name_en, brand_en, deal_price, cand_nm, last_p):
            rival_lbl = "أمازون" if u_is_amz else "نون"
            out.append((rival_lbl, cand_nm, float(last_p)))
            if len(out) >= 3:
                break
    return out


def fetch_egypt_market_prices(name_ar, name_en="", brand_en="", deal_price=None, store="Amazon", is_girls=False):
    """
    يفحص أسعار المنتج بالتوازي في متاجر مصر (أقل من ثانية بفضل التوازي والكاش لـ 12 ساعة):
    - للبوت العام: B.TECH + 2B + المتجر المنافس (أمازون <-> نون) (+ Bloom/eParkville لمنتجات العناية)
    - لبوت البنات: eParkville + Bloom Pharmacy + B.TECH (لأجهزة الشعر) + المتجر المنافس
    """
    if not deal_price or deal_price < 35:
        return []
    q_en = _build_search_query(name_ar, name_en, brand_en)
    q_ar = _build_search_query(name_ar, "", brand_en)
    mode = "girls" if is_girls else "general"
    cache_key = f"{mode}|{brand_en.lower()}|{q_en.lower() or q_ar.lower()}"

    raw_hits = None
    now = time.time()
    with _cache_lock:
        cached = _market_cache.get(cache_key)
        if cached and now - (cached.get("ts") or 0) < MARKET_CACHE_TTL:
            raw_hits = cached.get("hits") or []

    if raw_hits is None:
        raw_hits = []
        tasks = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            if is_girls:
                tasks.append(ex.submit(_search_eparkville, q_en or q_ar))
                tasks.append(ex.submit(_search_bloom_pharmacy, q_en or q_ar))
                q_words = (q_en or "").split()
                if len(q_words) >= 4:
                    short_q = " ".join(q_words[:3])
                    tasks.append(ex.submit(_search_eparkville, short_q))
                if re.search(r'مجفف|مكواة|فرشاة|سشوار|بيبي\s*ليس|راش\s*براش|ليزر|إزالة|straightener|dryer|styler|epilator', f"{name_ar} {name_en}", re.I):
                    tasks.append(ex.submit(_search_btech, q_en or q_ar))
            else:
                tasks.append(ex.submit(_search_btech, q_en or q_ar))
                tasks.append(ex.submit(_search_2b, q_en or q_ar))
                if q_ar and q_ar.lower() != (q_en or "").lower():
                    tasks.append(ex.submit(_search_btech, q_ar))
                if re.search(r'شامبو|غسول|كريم|سيروم|واقي\s*شمس|عطر|مزيل\s*عرق|لاروش|سيرافي|غارنييه|لوريال', f"{name_ar} {name_en}", re.I):
                    tasks.append(ex.submit(_search_bloom_pharmacy, q_en or q_ar))

            for fut in concurrent.futures.as_completed(tasks, timeout=4.8):
                try:
                    raw_hits.extend(fut.result() or [])
                except Exception:
                    pass

        with _cache_lock:
            _market_cache[cache_key] = {"ts": int(now), "hits": raw_hits[:20]}

    # نضيف المقارنة الفورية مع المتجر المنافس من السجل المحلي
    rival_hits = _search_rival_store_history(name_ar, name_en, brand_en, deal_price, store)
    all_hits = list(raw_hits) + rival_hits

    matched = []
    seen_store_price = set()
    for st_name, c_title, c_price in all_hits:
        key_sp = (st_name, round(float(c_price), 0))
        if key_sp in seen_store_price:
            continue
        if _is_same_product_match(name_ar, name_en, brand_en, deal_price, c_title, c_price):
            seen_store_price.add(key_sp)
            matched.append({"store": st_name, "title": c_title[:80], "price": float(c_price)})
    return matched


# ---------------------------------------------------------------------------
# 4. المحكم الذكي الشامل لصحة العرض (سوق مصر + سجل 90 يوم + فخ الشحن)
# ---------------------------------------------------------------------------
def evaluate_deal_authenticity(
    link,
    name_ar,
    name_en="",
    brand_en="",
    price=None,
    list_price=None,
    claimed_discount=0.0,
    store="Amazon",
    is_girls=False,
    history_entry=None,
    shipping_fee=None,
    has_bundle_promo=False,
):
    """
    يفحص العرض من 3 زوايا حاسمة ويرجع قراراً دقيقاً:
    1) هل هو فخ شحن مبالغ فيه؟
    2) هل السعر القديم منفوخ مقارنةً بسجله التاريخي (90 يوم)؟
    3) هل هو عرض وهمي مقارنةً بأسعار السوق المصري الحية (B.TECH / 2B / eParkville / Bloom / المنافس)؟
    ويرجع أيضاً وسام الموثوقية الجاهز للعرض في البوست عند ثبوت تفوق السعر!
    """
    result = {
        "ok": True,
        "reject_reason": "",
        "honest_list_price": list_price,
        "honest_discount": float(claimed_discount or 0.0),
        "market_median": None,
        "market_stores": [],
        "is_90d_low": False,
        "trust_lines_ar": [],
    }
    if price is None or price <= 0:
        result["ok"] = False
        result["reject_reason"] = "سعر غير صالح"
        return result

    # أ) فحص السجل التاريخي لـ 90 يوماً (من الإدخال الممرر أو من السجل العام للقراءة فقط)
    ent = history_entry
    if ent is None:
        ent = _get_readonly_main_history().get(link) or {}
    now = time.time()
    older_pts = [
        float(p[1]) for p in (ent.get("prices") or [])
        if isinstance(p, (list, tuple)) and len(p) >= 2 and p[0] < now - 3600 and p[1] and p[1] > 0
    ]
    hist_min = min(older_pts) if older_pts else None
    hist_median = statistics.median(older_pts) if len(older_pts) >= 3 else None
    span_days = ((now - ent["prices"][0][0]) / 86400.0) if (ent.get("prices") and len(ent["prices"]) >= 2) else 0.0

    if hist_median and span_days >= 2.0:
        # إذا كان السعر الحالي مساوياً أو أعلى من سعره المعتاد طوال الأيام الماضية -> خصم وهمي (حتى لو ادعى البائع 75% ببلاش)!
        if price >= hist_median * 0.97 and not has_bundle_promo:
            result["ok"] = False
            result["reject_reason"] = f"خصم وهمي تاريخياً (السعر الحالي {price:.0f} ج.م هو سعره المعتاد {hist_median:.0f} ج.م)"
            return result
        # تصحيح السعر القديم المبالغ فيه إذا نفخه البائع فوق أعلى سعر معتاد بأكثر من 25%
        if list_price and list_price > hist_median * 1.25 and hist_median > price:
            result["honest_list_price"] = round(hist_median, 2)
            result["honest_discount"] = round((1.0 - price / hist_median) * 100.0, 1)

    if hist_min and span_days >= 3.0 and len(older_pts) >= 3:
        if price > hist_min * 1.07 and not has_bundle_promo:
            result["ok"] = False
            result["reject_reason"] = f"السعر الحالي ({price:.0f}) أعلى من أقل سعر سابق مسجل ({hist_min:.0f})"
            return result
        if price <= hist_min * 1.01:
            result["is_90d_low"] = True

    # ب) المقارنة الحية مع متاجر السوق المصري (B.TECH / 2B / eParkville / Bloom / المنافس)
    matches = fetch_egypt_market_prices(
        name_ar=name_ar,
        name_en=name_en,
        brand_en=brand_en,
        deal_price=price,
        store=store,
        is_girls=is_girls,
    )
    if matches:
        ext_prices = [m["price"] for m in matches]
        mkt_med = round(statistics.median(ext_prices), 2)
        mkt_min = min(ext_prices)
        store_names = list(dict.fromkeys(m["store"] for m in matches))
        result["market_median"] = mkt_med
        result["market_stores"] = store_names

        # كشف العرض الوهمي: البائع يدّعي خصماً كبيراً بينما السعر الحالي أغلى أو مساوٍ لسعر السوق في المتاجر الأخرى!
        if price >= mkt_min * 0.98 and price >= mkt_med * 0.96 and not has_bundle_promo:
            result["ok"] = False
            result["reject_reason"] = (
                f"عرض وهمي مقارنة بالسوق: معروض بـ {price:.0f} ج.م بينما يباع في ({'، '.join(store_names[:2])}) بـ {mkt_min:.0f} ج.م!"
            )
            return result

        # تصحيح السعر القديم المبالغ فيه إذا نفخه البائع فوق متوسط السوق الحقيقي بأكثر من 25%
        if result["honest_list_price"] and result["honest_list_price"] > mkt_med * 1.25 and mkt_med > price:
            result["honest_list_price"] = round(mkt_med, 2)
            result["honest_discount"] = round((1.0 - price / mkt_med) * 100.0, 1)

        # لو كان أرخص فعلياً من السوق المصري بفارق حقيقي (>= 10% و >= 35 ج.م)، نمنحه ختم الثقة!
        mkt_saving = mkt_med - price
        mkt_pct = (mkt_saving / mkt_med) * 100.0 if mkt_med > 0 else 0.0
        if mkt_pct >= 10.0 and mkt_saving >= 35.0:
            st_str = " و".join(store_names[:2])
            mkt_fmt = f"{int(round(mkt_med)):,}"
            sav_fmt = f"{int(round(mkt_saving)):,}"
            result["trust_lines_ar"].append(
                f"✅ <b>مقارنة السوق:</b> أرخص سعر في مصر حالياً! (متوسط سعره في {st_str} ~{mkt_fmt} ج.م — توفير فعلي {sav_fmt} ج.م)"
            )

    # ج) فحص فخ مصاريف الشحن المخفية
    trap, trap_reason = is_shipping_trap(
        price=price,
        list_price=result["honest_list_price"],
        shipping_fee=shipping_fee,
        market_median=result["market_median"],
    )
    if trap:
        result["ok"] = False
        result["reject_reason"] = trap_reason
        return result

    # د) وسام أقل سعر تاريخي خلال 90 يوماً
    if result["is_90d_low"] and (result["market_median"] is None or price < result["market_median"] * 0.93):
        result["trust_lines_ar"].append("💎 <b>وسام لقطة:</b> أقل سعر تاريخي وصل له المنتج خلال آخر 90 يوم!")

    return result


# ---------------------------------------------------------------------------
# 5. التحقق الحي اللحظي من صلاحية العروض قبل إرسال التقرير الليلي (9:00 م / 9:30 م)
# ---------------------------------------------------------------------------
async def verify_digest_candidates_live(context, candidates, is_girls=False):
    """
    يفحص قائمة عروض اليوم لايف على أمازون ونون قبل إرسال الملخص الليلي مباشرةً:
    - candidates: list of dicts [{"url"|"link", "name_ar", "price", "list_price", "discount", "store", "score"}]
    - يرجع (active_deals, expired_hot_deals):
      * active_deals: العروض المتاحة فعلياً الآن وبنفس سعر اللقطة (مع تحديث السعر الحي) -> تأخذ أزرار شراء!
      * expired_hot_deals: العروض القوية التي نفدت أو انتهى خصمها ورجع سعرها للارتفاع -> تُعرض كـ FOMO بدون أزرار شراء!
    """
    active_deals = []
    expired_hot = []
    min_hot_disc = 22.0 if is_girls else 25.0
    min_hot_sav = 140.0 if is_girls else 250.0

    for cand in candidates[:8]:
        url = cand.get("url") or cand.get("link") or ""
        if not url:
            continue
        posted_p = float(cand["price"] or 0)
        disc = float(cand.get("discount") or 0)
        lp = float(cand.get("list_price") or 0)
        sav = (lp - posted_p) if lp > posted_p else 0
        is_amz = "amazon." in url.lower()

        page = await context.new_page()
        live_p = None
        in_stock = True
        checked_ok = False
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=28000)
            await page.wait_for_timeout(1200)
            if is_amz:
                info = await page.evaluate("""() => {
                    const q = s => document.querySelector(s)?.innerText?.trim() || '';
                    const blocked = Boolean(document.querySelector('form[action*="validateCaptcha"]')) || /robot check|captcha/i.test(document.title);
                    if (blocked) return {blocked: true};
                    const pTxt = q('#corePriceDisplay_desktop_feature_div .priceToPay .a-offscreen')
                        || q('#corePriceDisplay_desktop_feature_div .priceToPay')
                        || q('#corePrice_feature_div .a-price:not(.a-text-price) .a-offscreen')
                        || q('#apex_desktop .priceToPay .a-offscreen')
                        || q('.a-price .a-offscreen');
                    const hasCart = Boolean(document.querySelector('#add-to-cart-button, #buy-now-button, input[name="submit.add-to-cart"], #buybox-see-all-buying-choices'));
                    const outBox = Boolean(document.querySelector('#outOfStock, .out-of-stock'));
                    const availTxt = q('#availability, #availability_feature_div');
                    const explicitOut = /غير متوفر حالياً|غير متوفر مؤقتاً|currently unavailable/i.test(availTxt);
                    const shipOnly = /غير متوفر للشحن|cannot be shipped|موقع التوصيل/i.test(availTxt);
                    const oos = (!hasCart) && (outBox || (explicitOut && !shipOnly));
                    return {blocked: false, pTxt, oos, hasCart};
                }""")
                if not info.get("blocked"):
                    checked_ok = True
                    live_p = _to_float(info.get("pTxt"))
                    if info.get("oos") or (not live_p and not info.get("hasCart")):
                        in_stock = False
            else:
                info = await page.evaluate("""() => {
                    const hasContainer = Boolean(document.querySelector('[data-qa="pdp-container"], h1'));
                    if (!hasContainer) return {blocked: true};
                    let p = null, inStock = true;
                    try {
                        const nj = JSON.parse(document.querySelector('#__NEXT_DATA__')?.textContent || '{}');
                        const prod = nj?.props?.pageProps?.catalog?.product
                            || nj?.props?.pageProps?.product
                            || nj?.props?.pageProps?.initialData?.product;
                        if (prod) {
                            const v = (prod.variants && prod.variants[0]) || prod;
                            const offers = (v && v.offers) || prod.offers || [];
                            const off = Array.isArray(offers) ? offers[0] : offers;
                            if (!off && Array.isArray(offers) && offers.length === 0) inStock = false;
                            const sp = off?.sale_price ?? off?.price ?? prod?.sale_price ?? prod?.price_min;
                            if (sp) p = Number(sp);
                            if (prod.is_buyable === false) inStock = false;
                        }
                    } catch (e) {}
                    const pBox = document.querySelector('[data-qa="pdp-price"], [class*="priceNow"]')?.innerText || '';
                    const bodyTxt = document.querySelector('[data-qa="pdp-container"]')?.innerText || '';
                    if (/نفدت الكمية|غير متوفر حالياً|sold out|out of stock/i.test(bodyTxt) && !p && !pBox) {
                        inStock = false;
                    }
                    return {blocked: false, p, pBox, inStock};
                }""")
                if not info.get("blocked"):
                    checked_ok = True
                    live_p = _to_float(info.get("p")) or _to_float(info.get("pBox"))
                    in_stock = bool(info.get("inStock")) and bool(live_p)
        except Exception:
            checked_ok = False
        finally:
            await page.close()

        # لو الصفحة كانت محجوبة مؤقتاً ولم نتمكن من الجزم، نبقي العرض نشطاً بسعره الأخير بشرط حداثته (< 8 ساعات)
        if not checked_ok:
            if time.time() - (cand.get("ts") or time.time()) < 8 * 3600:
                c_copy = dict(cand)
                active_deals.append(c_copy)
            continue

        if not in_stock:
            if disc >= min_hot_disc or sav >= min_hot_sav:
                c_exp = dict(cand)
                c_exp["expired_reason"] = "نفدت الكمية بالكامل"
                expired_hot.append(c_exp)
        elif live_p and live_p > posted_p * 1.10:
            # السعر رجع غلي تاني بأكثر من 10% -> انتهى العرض!
            if disc >= min_hot_disc or sav >= min_hot_sav:
                c_exp = dict(cand)
                c_exp["expired_reason"] = f"انتهى الخصم وارتفع السعر إلى {int(round(live_p)):,} ج.م"
                expired_hot.append(c_exp)
        elif live_p:
            c_act = dict(cand)
            c_act["price"] = live_p
            if lp and lp > live_p:
                c_act["discount"] = (1.0 - live_p / lp) * 100.0
            active_deals.append(c_act)

        if len(active_deals) >= 5 and len(expired_hot) >= 2:
            break

    return active_deals[:5], expired_hot[:2]
