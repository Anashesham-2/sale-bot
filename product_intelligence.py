import html
import io
import json
import os
import re
import threading
import time
import requests

# ---------------------------------------------------------------------------
# 1. قاموس شامل لأشهر الماركات العالمية والمحلية في أمازون مصر ونون مصر (420+ ماركة)
#    يضمن كتابة الماركة دائماً بالإنجليزية الصحيحة والنظيفة في كل الرسائل.
# ---------------------------------------------------------------------------
_GENERIC_BRAND_SET = {
    "generic", "عام", "أخرى", "اخرى", "other", "others", "no brand", "unbranded",
    "بدون ماركة", "بدون علامة تجارية", "غير محدد", "n/a", "oem", "none", "unknown",
    "جينيريك", "جينريك", "جينيرك", "جنريك", "جنيرك", "gynyrk", "ماركة غير محددة",
    "متعدد الماركات", "بدون براند", "عامة", "تشكيلة", "غير معروف",
    "متنوع", "متعدد", "brand", "travel", "traveling",
    "outdoor", "household", "portable", "universal", "classic", "fashion",
    # كلمات نتجت سابقاً عن الترجمة الحرفية الخاطئة لأسماء الماركات العربية
    "firstly", "nationalism", "the bride", "bride", "fish", "featured", "quality",
    "product", "deal", "store", "official", "original", "egypt", "noon",
}

# ماركات إكسسوارات وصوتيات وطرفيات لا تصنع موبايلات أو تابلت أو لابتوب أو تلفزيونات أو ثلاجات
_NO_MAJOR_DEVICE_BRANDS = {
    "UGREEN", "Anker", "Soundcore", "Baseus", "Joyroom", "Oraimo", "iLock", "LDNIO",
    "Belkin", "Promate", "Spigen", "Ringke", "ESR", "Sekai", "Havit", "Onikuma",
    "Fantech", "JBL", "Logitech", "HyperX", "SanDisk", "Kingston", "Lexar", "Memo",
    "Niimbot", "Choetech", "Arselo", "G-Power", "X-Fast", "Cellularline", "Hama",
    "AULA", "ATTACK SHARK", "Redragon", "Razer", "Cooler Master", "Corsair", "DeepCool",
}

_STORE_BRAND_NOISE_RE = re.compile(
    r'^(?:قم\s+بزيارة\s+متجر|زيارة\s+متجر|العلامة\s+التجارية\s*:?|الماركة\s*:?|متجر|'
    r'visit\s+the|brand\s*:?)\s*|\s*(?:official\s+store|store|المتجر\s+الرسمي)$',
    re.IGNORECASE,
)

def norm_ar_token(text):
    """توحيد الحروف العربية والإنجليزية للمطابقة الدقيقة."""
    if not text:
        return ""
    t = str(text).lower()
    t = re.sub(r'[أإآا]', 'ا', t)
    t = re.sub(r'[ةه]', 'ه', t)
    t = re.sub(r'[يى]', 'ي', t)
    t = re.sub(r'[\u064B-\u065F\u0640\u200b-\u200f]', '', t)
    t = re.sub(r'[^\w\s\+\-\']', ' ', t)
    return re.sub(r'\s+', ' ', t).strip()

# المفتاح: عربي أو إنجليزي -> القيمة: الاسم الرسمي المعتمد بالإنجليزية (Canonical English Brand)
RAW_BRAND_EN_MAP = {
    # شواحن، كابلات، صوتيات، إلكترونيات وهاردوير
    "انكر": "Anker", "أنكر": "Anker", "anker": "Anker",
    "ساوند كور": "Soundcore", "ساوندكور": "Soundcore", "soundcore": "Soundcore",
    "يوفي": "Eufy", "eufy": "Eufy",
    "اي لوك": "iLock", "آي لوك": "iLock", "اى لوك": "iLock", "أيلوك": "iLock", "ايلوك": "iLock", "آيلوك": "iLock", "ilock": "iLock", "i-lock": "iLock",
    "يوجرين": "UGREEN", "يوغرين": "UGREEN", "يو جرين": "UGREEN", "ugreen": "UGREEN",
    "بيسوس": "Baseus", "باسيوس": "Baseus", "baseus": "Baseus",
    "جوي روم": "Joyroom", "جوي رووم": "Joyroom", "جويروم": "Joyroom", "joyroom": "Joyroom",
    "اورايمو": "Oraimo", "أورايمو": "Oraimo", "oraimo": "Oraimo",
    "لدنيو": "LDNIO", "ال دي نيو": "LDNIO", "ldnio": "LDNIO",
    "تشويتك": "Choetech", "تشوتيك": "Choetech", "شوتيك": "Choetech", "choetech": "Choetech", "tshotyk": "Choetech",
    "ارسيلو": "Arselo", "أرسيلو": "Arselo", "arselo": "Arselo",
    "توليب هوم": "Tulip Home", "tulip home": "Tulip Home",
    "هاينو تيكو": "Haino Teko", "هاينو تيكو ألمانيا": "Haino Teko", "هاينو تيكو المانيا": "Haino Teko", "haino teko": "Haino Teko",
    "تيكزون": "Techzone", "techzone": "Techzone",
    "نيمبوت": "Niimbot", "niimbot": "Niimbot",
    "بيلكن": "Belkin", "بيلكين": "Belkin", "belkin": "Belkin",
    "بروميت": "Promate", "promate": "Promate",
    "هاما": "Hama", "hama": "Hama",
    "انرجايزر": "Energizer", "إنرجايزر": "Energizer", "energizer": "Energizer",
    "دوراسيل": "Duracell", "duracell": "Duracell",
    "جي- بور": "G-Power", "جي باور": "G-Power", "g-power": "G-Power",
    "اكس فاست": "X-Fast", "x-fast": "X-Fast",
    "سيلولار لاين": "Cellularline", "cellularline": "Cellularline",
    "ميمو": "Memo", "memo": "Memo",
    "هافيت": "Havit", "havit": "Havit",
    "اونيكوما": "Onikuma", "أونيكوما": "Onikuma", "onikuma": "Onikuma", "onkuma": "Onikuma",
    "تي داجر": "T-Dagger", "t-dagger": "T-Dagger", "tdagger": "T-Dagger",
    "ني فو": "Ni Fo", "ni fo": "Ni Fo",
    "هولدكس": "Holdx", "holdx": "Holdx",
    "ريدراجون": "Redragon", "ريد دراجون": "Redragon", "redragon": "Redragon",
    "لوجيتك": "Logitech", "لوجيتيك": "Logitech", "logitech": "Logitech",
    "ريزر": "Razer", "razer": "Razer",
    "هايبر اكس": "HyperX", "hyperx": "HyperX",
    "فانتك": "Fantech", "fantech": "Fantech",
    "لانجتو": "Langtu", "langtu": "Langtu",
    "تي بي لينك": "TP-Link", "tp-link": "TP-Link", "tplink": "TP-Link",
    "تابو": "Tapo", "tapo": "Tapo",
    "ميركوسيس": "Mercusys", "mercusys": "Mercusys",
    "دي لينك": "D-Link", "d-link": "D-Link",
    "ايمو": "Imou", "إيمو": "Imou", "imou": "Imou",
    "هيكفيجن": "Hikvision", "hikvision": "Hikvision",
    "ezviz": "EZVIZ", "ايزفيز": "EZVIZ",
    "سانديسك": "SanDisk", "sandisk": "SanDisk",
    "كينجستون": "Kingston", "kingston": "Kingston",
    "ليكسر": "Lexar", "lexar": "Lexar",
    "ويسترن ديجيتال": "WD", "wd": "WD", "western digital": "WD",
    "سيجيت": "Seagate", "seagate": "Seagate",
    "كروشال": "Crucial", "crucial": "Crucial",
    "هولي لاند": "Hollyland", "hollyland": "Hollyland",
    "فوجي فيلم": "Fujifilm", "fujifilm": "Fujifilm", "instax": "Instax",
    "كانون": "Canon", "canon": "Canon",
    "نيكون": "Nikon", "nikon": "Nikon",
    "إبسون": "Epson", "ابسون": "Epson", "epson": "Epson",
    "كاسيو": "Casio", "casio": "Casio",
    "فاسينيشن": "Fascination", "fascination": "Fascination",
    "سيكاي": "Sekai", "sekai": "Sekai",
    "وهووب": "Whoop", "ووب": "Whoop", "whoop": "Whoop",
    "لافيتنو": "Lavento", "لافينتو": "Lavento", "lavento": "Lavento",
    "ميدياتيك": "MediaTech", "ميديا تيك": "MediaTech", "mediatech": "MediaTech",
    "بيوتي بيست": "Beauty Beast", "بيوتى بيست": "Beauty Beast", "beauty beast": "Beauty Beast",
    "سيسيجاد": "Sisigad", "sisigad": "Sisigad",
    "اسبيجن": "Spigen", "سبيجن": "Spigen", "spigen": "Spigen",
    "رينجكي": "Ringke", "ringke": "Ringke",
    "إي إس آر": "ESR", "اي اس ار": "ESR", "esr": "ESR",
    "أكس-سكوت": "X-SCOOT", "اكس سكوت": "X-SCOOT", "اكس-سكوت": "X-SCOOT", "أكس سكوت": "X-SCOOT", "aks-skot": "X-SCOOT", "x-scot": "X-SCOOT", "x-scoot": "X-SCOOT",
    "جولدن ماسك": "Golden Mask", "golden mask": "Golden Mask",
    "فو ميالتكنولوجيا المحدودة": "Fomi", "فومي": "Fomi", "fomi": "Fomi",
    "امازون": "Amazon", "أمازون": "Amazon", "amazon": "Amazon", "amazon basics": "Amazon Basics",
    "كيندل": "Kindle", "kindle": "Kindle",
    "ادهوماكس": "Edhomax", "edhomax": "Edhomax",
    "جيبيربز": "JEPEErbz", "jepeerbz": "JEPEErbz",

    # موبايلات، لابتوبات، شاشات وصوتيات كبرى
    "سامسونج": "Samsung", "samsung": "Samsung",
    "ابل": "Apple", "أبل": "Apple", "آبل": "Apple", "apple": "Apple",
    "شاومي": "Xiaomi", "xiaomi": "Xiaomi",
    "ريدمي": "Xiaomi", "redmi": "Xiaomi",
    "بوكو": "POCO", "poco": "POCO",
    "هواوي": "Huawei", "huawei": "Huawei",
    "هونر": "Honor", "هونور": "Honor", "اونر": "Honor", "أونر": "Honor", "honor": "Honor",
    "ريلمي": "Realme", "realme": "Realme",
    "اوبو": "OPPO", "أوبو": "OPPO", "oppo": "OPPO",
    "فيفو": "Vivo", "vivo": "Vivo",
    "انفينكس": "Infinix", "إنفينيكس": "Infinix", "انفينيكس": "Infinix", "infinix": "Infinix",
    "تكنو": "Tecno", "tecno": "Tecno",
    "نوكيا": "Nokia", "nokia": "Nokia",
    "موتورولا": "Motorola", "motorola": "Motorola",
    "سوني": "Sony", "sony": "Sony",
    "جي بي ال": "JBL", "جي بي إل": "JBL", "جيه بي ال": "JBL", "jbl": "JBL",
    "بوز": "Bose", "bose": "Bose",
    "سنهايزر": "Sennheiser", "sennheiser": "Sennheiser",
    "إديفاير": "Edifier", "اديفاير": "Edifier", "edifier": "Edifier",
    "ديل": "Dell", "dell": "Dell",
    "اتش بي": "HP", "إتش بي": "HP", "hp": "HP",
    "لينوفو": "Lenovo", "lenovo": "Lenovo",
    "اسوس": "ASUS", "أسوس": "ASUS", "اسس": "ASUS", "asus": "ASUS",
    "أيسر": "Acer", "ايسر": "Acer", "acer": "Acer",
    "msi": "MSI", "ام اس اي": "MSI",
    "جيجابايت": "Gigabyte", "gigabyte": "Gigabyte",
    "ال جي": "LG", "إل جي": "LG", "lg": "LG",
    "توشيبا": "Toshiba", "toshiba": "Toshiba",
    "شارب": "Sharp", "sharp": "Sharp",
    "هايسينس": "Hisense", "هايسنس": "Hisense", "hisense": "Hisense",
    "هاير": "Haier", "haier": "Haier",
    "اي تي اي": "ATA", "أي تي إيه": "ATA", "اى تى اى": "ATA", "ata": "ATA",
    "سابل": "Sable", "sable": "Sable",

    # أجهزة منزلية، مطبخ، عدد وأدوات
    "فيليبس": "Philips", "كتاب فيليب": "Philips", "philips": "Philips",
    "براون": "Braun", "braun": "Braun",
    "تورنيدو": "Tornado", "تورنادو": "Tornado", "tornado": "Tornado",
    "فريش": "Fresh", "fresh": "Fresh",
    "ميانتا": "Mienta", "مينتا": "Mienta", "mienta": "Mienta",
    "مولينكس": "Moulinex", "moulinex": "Moulinex",
    "تيفال": "Tefal", "tefal": "Tefal",
    "كينوود": "Kenwood", "kenwood": "Kenwood",
    "ديلونجي": "DeLonghi", "delonghi": "DeLonghi",
    "كروبس": "Krups", "krups": "Krups",
    "نسبرسو": "Nespresso", "نيسبريسو": "Nespresso", "نسبريسو": "Nespresso", "nespresso": "Nespresso",
    "نيوتري كوك": "Nutricook", "نيوتريكوك": "Nutricook", "nutricook": "Nutricook",
    "بلاك اند ديكر": "Black+Decker", "بلاك + ديكر": "Black+Decker", "black+decker": "Black+Decker", "black & decker": "Black+Decker",
    "بوش": "Bosch", "bosch": "Bosch",
    "بيكو": "Beko", "beko": "Beko",
    "ميديا": "Midea", "مديا": "Midea", "midea": "Midea",
    "باناسونيك": "Panasonic", "panasonic": "Panasonic",
    "كاريير": "Carrier", "carrier": "Carrier",
    "يونيون إير": "Unionaire", "يونيون اير": "Unionaire", "unionaire": "Unionaire",
    "أريستون": "Ariston", "اريستون": "Ariston", "ariston": "Ariston",
    "أوليمبيك": "Olympic", "اوليمبيك": "Olympic", "olympic": "Olympic",
    "زانوسي": "Zanussi", "zanussi": "Zanussi",
    "هوفر": "Hoover", "hoover": "Hoover",
    "بيسيل": "Bissell", "bissell": "Bissell",
    "كارشر": "Karcher", "karcher": "Karcher",
    "فيليدا": "Vileda", "vileda": "Vileda",
    "تانك": "Tank", "tank": "Tank",
    "كولداير": "Coldair", "coldair": "Coldair",
    "يورك": "York", "york": "York",
    "سوكاني": "Sokany", "sokany": "Sokany",
    "سوناي": "Sonai", "sonai": "Sonai",
    "راف": "RAF", "raf": "RAF",
    "أكانه": "Akane", "اكانه": "Akane", "أكاني": "Akane", "اكاني": "Akane", "akane": "Akane",
    "هوم جاليري": "Home Gallery", "hom galyry": "Home Gallery", "home gallery": "Home Gallery",
    "توتال": "Total", "total": "Total",
    "توتال انرجيز": "TotalEnergies", "totalenergies": "TotalEnergies",
    "إنجكو": "Ingco", "انجكو": "Ingco", "ingco": "Ingco",
    "ايه بي تي": "APT", "apt": "APT",
    "وودفو": "Wadfow", "wadfow": "Wadfow",
    "انيرجي الحداد": "Energy Elhadad", "energy elhadad": "Energy Elhadad",
    "سيفتي تيك": "Safety Tech", "safety tech": "Safety Tech",
    "كاستويف": "Castwave", "castwave": "Castwave",
    "كينج سميث": "KingSmith", "kingsmith": "KingSmith",
    "جرانزيا": "Granzia", "granzia": "Granzia",
    "تروفال": "Truval", "truval": "Truval",
    "زينوكس": "Zinox", "zinox": "Zinox",
    "نوفال": "Nouval", "nouval": "Nouval",
    "زهران": "Zahran", "zahran": "Zahran",
    "لومينارك": "Luminarc", "luminarc": "Luminarc",
    "بايركس": "Pyrex", "pyrex": "Pyrex",
    "كوريس": "Kores", "kores": "Kores",
    "ايكيا": "IKEA", "إيكيا": "IKEA", "ikea": "IKEA",
    "سنوز": "Snooze", "snooze": "Snooze",
    "هابي هوم": "Happy Home", "happy home": "Happy Home",
    "مودرن هوم": "Modern Home", "modern home": "Modern Home",
    "ديان هاوس": "Diane House", "diane house": "Diane House",
    "تى ام هوم": "TM Home", "تي ام هوم": "TM Home", "tm home": "TM Home",
    "لايف ستايل": "Lifestyle", "lifestyle": "Lifestyle",
    "تريس كاسا": "Tres Casa", "tres casa": "Tres Casa",
    "كيتشينو": "Kitcheno", "kitcheno": "Kitcheno",
    "توب شيف": "Top Chef", "top chef": "Top Chef",
    "فكرة": "Fikra", "fikra": "Fikra",
    "تريدو ايجيبت": "Trado Egypt", "ترادو": "Trado Egypt", "trado": "Trado Egypt",
    "سيمبل ديلوكس": "Simple Deluxe", "simple deluxe": "Simple Deluxe",
    "ديلي": "Deli", "deli": "Deli",
    "كيديليو": "Kidilo", "kidilo": "Kidilo",
    "تانجبلب": "Tangplp", "tangplp": "Tangplp",
    "جانفيثا": "Janvitha", "janvitha": "Janvitha",
    "أنيوي": "Anyway", "انيوي": "Anyway", "anyway": "Anyway",

    # عناية شخصية، تجميل، أطفال، منظفات، سوبرماركت، أزياء
    "راش براش": "Rush Brush", "rush brush": "Rush Brush",
    "بيبي ليس": "BaByliss", "babyliss": "BaByliss",
    "كيمي": "Kemei", "kemei": "Kemei",
    "كاماي": "Camay", "camay": "Camay",
    "في جي ار": "VGR", "في جي آر": "VGR", "vgr": "VGR",
    "دوركو": "Dorco", "dorco": "Dorco",
    "جيليت": "Gillette", "gillette": "Gillette",
    "أورال بي": "Oral-B", "اورال بي": "Oral-B", "oral-b": "Oral-B",
    "نيفيا": "Nivea", "nivea": "Nivea",
    "لوريال": "L'Oreal Paris", "لوريال باريس": "L'Oreal Paris", "loreal": "L'Oreal Paris", "l'oreal": "L'Oreal Paris", "l’oréal": "L'Oreal Paris", "l'oréal": "L'Oreal Paris",
    "غارنييه": "Garnier", "جارنييه": "Garnier", "garnier": "Garnier",
    "دوف": "Dove", "دوف سبراي": "Dove", "dove": "Dove",
    "سيرافي": "CeraVe", "cerave": "CeraVe",
    "لاروش": "La Roche-Posay", "لا روش بوزيه": "La Roche-Posay", "لاروش بوزيه": "La Roche-Posay", "لاروش بوزاي": "La Roche-Posay", "لا روش بوزاي": "La Roche-Posay", "la roche": "La Roche-Posay", "la roche-posay": "La Roche-Posay", "la roche posay": "La Roche-Posay",
    "بيوتي اوف جوسون": "Beauty of Joseon", "بيوتي أوف جوسون": "Beauty of Joseon", "بيوتي اوف جوسيون": "Beauty of Joseon", "بيوتى اوف جوسون": "Beauty of Joseon", "بيوتي اوف جوسيهون": "Beauty of Joseon", "beauty of joseon": "Beauty of Joseon",
    "كيرفري": "Carefree", "كير فري": "Carefree", "carefree": "Carefree",
    "أولويز": "Always", "اولويز": "Always", "always": "Always",
    "برايفت": "Private", "برايفيت": "Private", "private": "Private",
    "انفينيتي كير": "Infinity Care", "إنفينيتي كير": "Infinity Care", "انفينيتي": "Infinity Care", "إنفينيتي": "Infinity Care", "infinity care": "Infinity Care",
    "كوزمو ابي": "Cosmo Appe", "كوزمو آبي": "Cosmo Appe", "cosmo appe": "Cosmo Appe",
    "روت تو اند": "Root To End", "رووت تو اند": "Root To End", "root to end": "Root To End",
    "بليس": "Bless", "bless": "Bless",
    "مونايا": "Monaya", "monaya": "Monaya",
    "ليفز": "LEAVES", "leaves": "LEAVES",
    "اوسوم": "OSSUM", "أوسوم": "OSSUM", "ossum": "OSSUM",
    "لطافة": "Lattafa", "لطافه": "Lattafa", "lattafa": "Lattafa",
    "بورجوا": "Bourjois", "bourjois": "Bourjois",
    "ون ستيب": "One Step", "وان ستيب": "One Step", "one step": "One Step",
    "يوسيرين": "Eucerin", "eucerin": "Eucerin",
    "بيوديرما": "Bioderma", "بايوديرما": "Bioderma", "bioderma": "Bioderma",
    "فيتشي": "Vichy", "فيشي": "Vichy", "vichy": "Vichy",
    "إيفا": "Eva", "ايفا": "Eva", "eva": "Eva",
    "بيزلين": "Beesline", "بيزلاين": "Beesline", "beesline": "Beesline",
    "بوباى": "Bobai", "بوباي": "Bobai", "bobai": "Bobai",
    "كابيكسي": "Capixy", "capixy": "Capixy",
    "فاكيشين": "Vacation", "فاكيشن": "Vacation", "vacation": "Vacation",
    "سانوسان": "Sanosan", "sanosan": "Sanosan",
    "بندولين": "Penduline", "بيندولين": "Penduline", "penduline": "Penduline",
    "فاتيكا": "Vatika", "فاتيكا ناتشرالز": "Vatika Naturals", "vatika": "Vatika",
    "بيوكسين": "Bioxcin", "bioxcin": "Bioxcin",
    "دابور": "Dabur", "dabur": "Dabur",
    "صانسيلك": "Sunsilk", "sunsilk": "Sunsilk",
    "كلير": "Clear", "clear": "Clear",
    "بانتين": "Pantene", "pantene": "Pantene",
    "هيد اند شولدرز": "Head & Shoulders", "head & shoulders": "Head & Shoulders",
    "تريسمي": "TRESemme", "tresemme": "TRESemme",
    "كارسيل": "Karseell", "karseell": "Karseell",
    "ميبيلين": "Maybelline", "ميبلين": "Maybelline", "maybelline": "Maybelline",
    "سيجنال": "Signal", "signal": "Signal",
    "سنسوداين": "Sensodyne", "sensodyne": "Sensodyne",
    "ليسترين": "Listerine", "listerine": "Listerine",
    "كاماي": "Camay", "camay": "Camay",
    "جونسون": "Johnson's", "جونسون اند جونسون": "Johnson & Johnson", "johnson": "Johnson's",
    "شور": "Sure", "sure": "Sure",
    "اكس": "Axe", "أكس": "Axe", "axe": "Axe",
    "ريكسونا": "Rexona", "rexona": "Rexona",
    "فوج": "Fogg", "fogg": "Fogg",
    "افنان": "Afnan", "أفنان": "Afnan", "afnan": "Afnan",
    "دافيدوف": "Davidoff", "davidoff": "Davidoff",
    "فكتوريا سيكريت": "Victoria's Secret", "victoria's secret": "Victoria's Secret",
    "دولتشي اند غابانا": "Dolce & Gabbana", "dolce & gabbana": "Dolce & Gabbana",
    "ديفا": "Diva", "diva": "Diva",
    "مولفيكس": "Molfix", "molfix": "Molfix",
    "بامبرز": "Pampers", "pampers": "Pampers",
    "بيبي جوي": "Babyjoy", "babyjoy": "Babyjoy",
    "فاين": "Fine", "fine": "Fine",
    "فاين بيبي": "Fine Baby", "fine baby": "Fine Baby",
    "بابيا": "Papia", "papia": "Papia",
    "فاميليا": "Familia", "familia": "Familia",
    "زينة": "Zeina", "zeina": "Zeina",
    "وايت": "White", "white": "White",
    "باهي": "Bahi", "bahi": "Bahi",
    "اريال": "Ariel", "أريال": "Ariel", "ايريال": "Ariel", "ariel": "Ariel",
    "برسيل": "Persil", "persil": "Persil",
    "تايد": "Tide", "tide": "Tide",
    "او اكس اي": "OXI", "أو إكس آي": "OXI", "اوكسي": "OXI", "oxi": "OXI",
    "داوني": "Downy", "downy": "Downy",
    "بريل": "Pril", "pril": "Pril",
    "فيبا": "Feba", "feba": "Feba",
    "فينش": "Finish", "فينيش": "Finish", "finish": "Finish",
    "فانيش": "Vanish", "فانش": "Vanish", "vanish": "Vanish",
    "هاربيك": "Harpic", "harpic": "Harpic",
    "ديتول": "Dettol", "dettol": "Dettol",
    "كلوركس": "Clorox", "clorox": "Clorox",
    "جليد": "Glade", "غليد": "Glade", "glade": "Glade",
    "ريد": "Raid", "raid": "Raid",
    "دايفرسي": "Diversey", "diversey": "Diversey",
    "نسكافيه": "Nescafe", "nescafe": "Nescafe",
    "كوفي-ميت": "Coffee-mate", "كوفي ميت": "Coffee-mate", "coffee-mate": "Coffee-mate",
    "لافازا": "Lavazza", "lavazza": "Lavazza",
    "ليبتون": "Lipton", "lipton": "Lipton",
    "أحمد تي": "Ahmad Tea", "احمد تي": "Ahmad Tea", "ahmad tea": "Ahmad Tea",
    "ابو عوف": "Abu Auf", "أبو عوف": "Abu Auf", "abu auf": "Abu Auf",
    "فيتراك": "Vitrac", "vitrac": "Vitrac",
    "ريتش ماكس": "Rich Mix", "ريتش ميكس": "Rich Mix", "rich mix": "Rich Mix",
    "سوكرادورف": "Sukradorf", "sukradorf": "Sukradorf",
    "عافية": "Afia", "afia": "Afia",
    "سلايت": "Slite", "slite": "Slite",
    "كريستال": "Crystal", "crystal": "Crystal",
    "قليه": "Qalya", "قلية": "Qalya", "qalya": "Qalya",
    "روابي": "Rawabi", "rawabi": "Rawabi",
    "جهينه": "Juhayna", "جهينة": "Juhayna", "juhayna": "Juhayna",
    "إيتاليانو": "Italiano", "ايتاليانو": "Italiano", "italiano": "Italiano",
    "سنبلة الفرات": "Sunbulat Al Furat",
    "حلوة": "Helwa", "helwa": "Helwa",
    "كيت كات": "KitKat", "kitkat": "KitKat",
    "ترايدنت": "Trident", "trident": "Trident",
    "بون": "Bon", "bon": "Bon",
    "دولفين": "Dolphin", "dolphin": "Dolphin",
    "سيمبا": "Simba", "simba": "Simba",
    "ليميتليس": "Limitless", "ليميتليس ناتشورالز": "Limitless Naturals", "limitless": "Limitless",
    "تشالنجر نيوترشن": "Challenger Nutrition", "تشالنجر نيوتريشن": "Challenger Nutrition", "challenger nutrition": "Challenger Nutrition",
    "اوبتيموم نوتريشن": "Optimum Nutrition", "optimum nutrition": "Optimum Nutrition",
    "سينتروم": "Centrum", "centrum": "Centrum",
    "نوفوجين": "Novogen", "novogen": "Novogen",
    "اديداس": "Adidas", "أديداس": "Adidas", "adidas": "Adidas",
    "نايكي": "Nike", "نايك": "Nike", "nike": "Nike",
    "بوما": "Puma", "puma": "Puma",
    "ريبوك": "Reebok", "reebok": "Reebok",
    "سكيتشرز": "Skechers", "skechers": "Skechers",
    "ديفاكتو": "DeFacto", "defacto": "DeFacto",
    "ال سي وايكيكي": "LC Waikiki", "lc waikiki": "LC Waikiki",
    "قطونيل": "Cottonil", "cottonil": "Cottonil",
    "دايس": "Dice", "dice": "Dice",
    "سيزار": "Cesar", "cesar": "Cesar",
    "تيستا تورو": "Testa Toro", "testa toro": "Testa Toro",
    "نافيفورس": "Naviforce", "نافي فورس": "Naviforce", "naviforce": "Naviforce",
    "لاكوست": "Lacoste", "lacoste": "Lacoste",
    "راي بان": "Ray-Ban", "ray-ban": "Ray-Ban",
    "هوت شوبينج": "Hot Shopping", "hot shopping": "Hot Shopping",
    "سبورت كيو": "Sport Q", "sport q": "Sport Q",
    "ابلس": "Aplus", "aplus": "Aplus",
    "جوهار": "Johar", "johar": "Johar",
    # ماركات محلية وعالمية إضافية لمنع أي ترجمة حرفية خاطئة (مثل العروسة / الوطنية / برافو / AULA)
    "العروسة": "El Arosa", "شاي العروسة": "El Arosa", "el arosa": "El Arosa", "elarosa": "El Arosa",
    "الوطنية": "El Wataniya", "وطنية": "El Wataniya", "el wataniya": "El Wataniya",
    "ايزي كير": "Easy Care", "إيزي كير": "Easy Care", "ايزى كير": "Easy Care", "easy care": "Easy Care", "ayzd kyr": "Easy Care",
    "برافو": "Bravo", "bravo": "Bravo", "brafo": "Bravo",
    "أولا": "AULA", "أولاً": "AULA", "اولا": "AULA", "aula": "AULA",
    "أتاك شارك": "ATTACK SHARK", "اتاك شارك": "ATTACK SHARK", "attack shark": "ATTACK SHARK",
    "كامينا": "Kamina", "kamina": "Kamina",
    "لوق": "Looq", "looq": "Looq",
    "بيتي": "Byty", "بيتى": "Byty", "byty": "Byty",
    "نيوب": "Neop", "neop": "Neop",
    "ليسيد": "Leseed", "leseed": "Leseed",
    "كولر ماستر": "Cooler Master", "cooler master": "Cooler Master",
    "كورسير": "Corsair", "corsair": "Corsair",
    "ديب كول": "DeepCool", "deepcool": "DeepCool",
    "ثرمالتيك": "Thermaltake", "thermaltake": "Thermaltake",
    "ان زد اكس تي": "NZXT", "nzxt": "NZXT",
    "روتو": "Roto", "roto": "Roto",
    "فابير كاستل": "Faber-Castell", "فابر كاستل": "Faber-Castell", "faber-castell": "Faber-Castell",
    "بيك": "BIC", "bic": "BIC",
    "بريما": "Prima", "prima": "Prima",
    "فيبكس": "Vebix", "vebix": "Vebix",
    "ستارفيل": "Starville", "ستاركي": "Starville", "starville": "Starville",
    "شان": "Shaan", "shaan": "Shaan",
    "كليو": "Cleo", "cleo": "Cleo",
    "درمينا": "Dermina", "dermina": "Dermina",
    "أفين": "Avene", "افين": "Avene", "avene": "Avene",
    "ذا اورديناري": "The Ordinary", "the ordinary": "The Ordinary",
    "هاينز": "Heinz", "heinz": "Heinz",
    "كنور": "Knorr", "knorr": "Knorr",
    "ماجي": "Maggi", "maggi": "Maggi",
    "المراعي": "Almarai", "almarai": "Almarai",
    "الضحى": "El Doha", "el doha": "El Doha",
    "ريتش بيك": "Rich Bake", "rich bake": "Rich Bake",
    "امتنان": "Imtenan", "إمتنان": "Imtenan", "imtenan": "Imtenan",
    "كادبوري": "Cadbury", "cadbury": "Cadbury",
    "نستله": "Nestle", "نسلة": "Nestle", "nestle": "Nestle",
    # ماركات شاشات، طرفيات، شواحن، عطور، وعناية إضافية (لمنع أي تحويل حرفي خاطئ مثل Byn Kyo / Ty Sy El / Tshotyk)
    "بين كيو": "BenQ", "بن كيو": "BenQ", "بينكيو": "BenQ", "benq": "BenQ", "byn kyo": "BenQ", "mobiuz": "BenQ",
    "تي سي إل": "TCL", "تي سي ال": "TCL", "تى سى ال": "TCL", "tcl": "TCL", "ty sy el": "TCL",
    "فيوسونيك": "ViewSonic", "فيو سونيك": "ViewSonic", "viewsonic": "ViewSonic",
    "لي سيكريتس": "Les Secrets", "لي سيكرتس": "Les Secrets", "les secrets": "Les Secrets", "lys sykryts": "Les Secrets",
    "ميز": "MIIIW", "ميييو": "MIIIW", "miiiw": "MIIIW", "myz": "MIIIW",
    "جيم سير": "GameSir", "جيمسير": "GameSir", "gamesir": "GameSir", "gym syr": "GameSir",
    "دي اس بي": "DSP", "دي إس بي": "DSP", "دى اس بى": "DSP", "dsp": "DSP", "dy as by": "DSP",
    "دبليو اي دبليو يو": "WIWU", "دبليو آي دبليو يو": "WIWU", "وايو": "WIWU", "ويوو": "WIWU", "wiwu": "WIWU", "dblyo ay dblyo yo": "WIWU",
    "اس كيه دي كيه": "SKDK", "إس كيه دي كيه": "SKDK", "skdk": "SKDK", "as kyh dy kyh": "SKDK",
    "اي بي تي": "APT", "أيه بي تي": "APT", "ay by ty": "APT",
    "ويننج ستار": "Winning Star", "وينينج ستار": "Winning Star", "winning star": "Winning Star", "oynng star": "Winning Star",
    "اورجانيك نيشن": "Organic Nation", "أورجانيك نيشن": "Organic Nation", "organic nation": "Organic Nation", "aorganyk nyshn": "Organic Nation",
    "أورجانيك روت ستيميولايتور": "Organic Root Stimulator", "aorganyk rot stymyolaytor": "Organic Root Stimulator",
    "كوين": "Queen", "queen": "Queen", "koyn": "Queen",
    "سيميتيك": "Cimetech", "سيمتيك": "Cimetech", "cimetech": "Cimetech", "symytyk": "Cimetech",
    "ماي تيك": "My Tech", "ماي ماي تيك": "My Tech", "my tech": "My Tech", "may tyk": "My Tech",
    "امامي": "Emami", "إيمامي": "Emami", "ايمامي": "Emami", "emami": "Emami", "amamy": "Emami",
    "جورجيو ارماني": "Giorgio Armani", "جورجيو أرماني": "Giorgio Armani", "giorgio armani": "Giorgio Armani", "gorgyo armany": "Giorgio Armani",
    "كاندل ايجيبت": "Candel Egypt", "candel egypt": "Candel Egypt", "kandl aygybt": "Candel Egypt",
    "كاباس بلاست": "Kapas Plast", "kapas plast": "Kapas Plast", "kabas blast": "Kapas Plast",
    "اريكس": "Arex", "أريكس": "Arex", "arex": "Arex", "aryks": "Arex",
    "اينوبي": "Inobe", "أينوبي": "Inobe", "inobe": "Inobe", "aynoby": "Inobe",
    "فريماز": "Frimaz", "frimaz": "Frimaz", "frymaz": "Frimaz",
    "ماستر إلكترون": "Master Electron", "ماستر الكترون": "Master Electron", "master electron": "Master Electron",
    "أريون": "Arion", "اريون": "Arion", "arion": "Arion",
    "لطافة": "Lattafa", "عطور لطافة": "Lattafa", "lattafa": "Lattafa", "ator ltafa": "Lattafa",
    "ارماف": "Armaf", "أرماف": "Armaf", "armaf": "Armaf",
    "ماء الذهب": "Maa Althahab", "maa althahab": "Maa Althahab", "ma el zhb": "Maa Althahab",
    "ايزيس": "Isis", "إيزيس": "Isis", "isis": "Isis", "ayzys": "Isis",
    "الرشيدي الميزان": "El Rashidi El Mizan", "الميزان": "El Rashidi El Mizan", "el rshydy el myzan": "El Rashidi El Mizan",
    "المطبخ المصري": "El Matbakh El Masry", "el mtbkh el msra": "El Matbakh El Masry",
    "نيوتريجينا": "Neutrogena", "نوتروجينا": "Neutrogena", "neutrogena": "Neutrogena", "nyotrygyna": "Neutrogena",
    "جارنيير": "Garnier", "garnyyr": "Garnier",
    "ايفلين": "Eveline Cosmetics", "إيفلين": "Eveline Cosmetics", "ايفلين كوزمتيكس": "Eveline Cosmetics", "إيفلين كوزمتيكس": "Eveline Cosmetics", "eveline": "Eveline Cosmetics", "ayflyn kozmtyks": "Eveline Cosmetics",
    "فيذر": "Feather", "feather": "Feather", "fyzr": "Feather",
    "ديفول": "Divol", "divol": "Divol", "dyfol": "Divol",
    "هايلو": "Haylou", "haylou": "Haylou", "haylo": "Haylou",
    "لودويك": "Ludwik", "ludwik": "Ludwik", "lodoyk": "Ludwik",
    "لوتس": "Lotus", "lotus": "Lotus",
    "زينا": "Zeina", "zyna": "Zeina",
    "لونا": "Luna", "luna": "Luna", "lona": "Luna",
    "نور": "Noor", "noor": "Noor", "nor": "Noor",
    "كاجيتو": "Cagito", "cagito": "Cagito", "kagyto": "Cagito",
    "بونجورنو": "Bonjorno", "bonjorno": "Bonjorno", "bongorno": "Bonjorno",
    "علي كافيه": "Ali Cafe", "على كافيه": "Ali Cafe", "ali cafe": "Ali Cafe", "aly kafyh": "Ali Cafe",
    "ون لايف": "One Life", "one life": "One Life", "on layf": "One Life",
    "سيجنولا": "Signola", "signola": "Signola", "syghnola": "Signola",
    "نيوفلام": "Neoflam", "neoflam": "Neoflam", "nyoflam": "Neoflam",
    "باساب": "Passap", "passap": "Passap", "basab": "Passap",
    "باشاباهتشه": "Pasabahce", "باساباهس": "Pasabahce", "pasabahce": "Pasabahce", "basabahs": "Pasabahce",
    "رابو": "Rapoo", "rapoo": "Rapoo", "rabo": "Rapoo",
    "تيليسن": "Telesin", "telesin": "Telesin", "tylysn": "Telesin",
    "فيلفيتا": "Velveta", "فلفيتا": "Velveta", "velveta": "Velveta", "fylfyta": "Velveta", "flfyta": "Velveta",
    "ماكسيل": "Maxell", "maxell": "Maxell", "maksyl": "Maxell",
    "مينترا": "Mintra", "mintra": "Mintra", "myntra": "Mintra",
    "نيرف": "Nerf", "nerf": "Nerf", "nyrf": "Nerf",
    "هومكوم": "HOMCOM", "هوم كوم": "HOMCOM", "homcom": "HOMCOM", "homkom": "HOMCOM",
    "فيلتروكس": "Viltrox", "viltrox": "Viltrox", "fyltroks": "Viltrox",
    "اندست": "Indesit", "إنديست": "Indesit", "انديست": "Indesit", "indesit": "Indesit", "andyst": "Indesit",
    "ناو": "Now Foods", "ناو فودز": "Now Foods", "now foods": "Now Foods", "nao": "Now Foods",
    "ماكس ماصل": "Max Muscle", "ماكس ماسل": "Max Muscle", "max muscle": "Max Muscle", "maks masl": "Max Muscle",
    "ريد ريكس": "Red Rex", "red rex": "Red Rex",
    "بلاتو": "Plato", "plato": "Plato",
    "جيمي": "Gemei", "gemei": "Gemei", "geemy": "Geemy",
    "هيلال اند غولدن ستار": "Hilal & Golden Star",
    "فريدا": "Farida", "farida": "Farida",
    "ضيافة": "Diyafa", "diyafa": "Diyafa",
    "كامارا": "Camara", "camara": "Camara",
    "وايت لاين": "White Line", "white line": "White Line",
    "بوبانا": "Bobana", "bobana": "Bobana",
    "روزا": "Rosa", "roza": "Rosa",
    "ماكدودو": "Mcdodo", "mcdodo": "Mcdodo",
    "هوكو": "Hoco", "hoco": "Hoco",
    "ريماكس": "Remax", "remax": "Remax",
    "يسيدو": "Yesido", "yesido": "Yesido",
    "بورودو": "Porodo", "porodo": "Porodo",
    "جرين ليون": "Green Lion", "green lion": "Green Lion",
    "هيكسيمي": "HIKSEMI", "هيك سيمي": "HIKSEMI", "hiksemi": "HIKSEMI",
    "العروسة": "Al-Arousa", "شاي العروسة": "Al-Arousa", "al-arosh": "Al-Arousa",
    "كامينا": "Kamena", "kamena": "Kamena", "kamyna": "Kamena",
    "الوطنية": "Al-Wataniya", "al-otnya": "Al-Wataniya",
    "ايزد كير": "IZD Care", "أيزد كير": "IZD Care", "ayzd kyr": "IZD Care",
    "برافو": "Bravo", "bravo": "Bravo", "brafo": "Bravo",
    "5 مينتس": "5 Minutes", "5 mynts": "5 Minutes",
    "سيليماكس": "Celimax", "celimax": "Celimax", "sylymaks": "Celimax",
    "بنكولين": "Penduline", "بندولين": "Penduline", "penduline": "Penduline",
    "ماستر إلكترون": "Master Electron", "ماستر الكترون": "Master Electron", "mastr el yktron": "Master Electron",
    "ميز": "MIIIW", "miz": "MIIIW", "myz": "MIIIW", "miiiw": "MIIIW",
    "سوكرادورف": "Sukradorf", "sukradorf": "Sukradorf",
    "أرسيلو": "Arselo", "ارسيلو": "Arselo", "arselo": "Arselo", "rsilou": "Arselo",
    "أكس سكوت": "X-SCOOT", "اكس سكوت": "X-SCOOT", "x-scot": "X-SCOOT",
    "هامر": "Hummer", "hummer": "Hummer", "hamr": "Hummer",
    "دوبي": "DOBE", "dobe": "DOBE", "doby": "DOBE",
    "زون": "Zun", "zun": "Zun",
    "إيديتا": "Edita", "ايديتا": "Edita", "edita": "Edita",
    "سلايت": "Slite", "slite": "Slite",
    "كريستال": "Crystal", "crystal": "Crystal",
    "عافية": "Afia", "عافيه": "Afia", "afia": "Afia",
    "جهينة": "Juhayna", "جهينه": "Juhayna", "juhayna": "Juhayna",
    "المراعي": "Almarai", "almarai": "Almarai",
    "لمار": "Lamar", "lamar": "Lamar",
    "بيتي": "Beyti", "beyti": "Beyti",
    "دومتي": "Domty", "domty": "Domty",
    "عبور لاند": "Obour Land", "obour land": "Obour Land",
    "الملكة": "El Maleka", "الملكه": "El Maleka", "el maleka": "El Maleka",
    "إيطاليانو": "Italiano", "ايطاليانو": "Italiano", "italiano": "Italiano",
    "ريجينا": "Regina", "regina": "Regina",
    "الضحى": "El Doha", "الضحي": "El Doha", "el doha": "El Doha",
    "بايركس": "Pyrex", "pyrex": "Pyrex",
    "كوريس": "Kores", "kores": "Kores",
    "كولدير": "Coldair", "coldair": "Coldair",
    "دايموند هوم": "Diamond Home", "diamond home": "Diamond Home",
    # أشهر ماركات الجمال والمكياج والسكين كير والعطور والفوط الصحية في مصر
    "ميبيلين": "Maybelline", "مايبيلين": "Maybelline", "maybelline": "Maybelline",
    "لوريال": "L'Oreal Paris", "لوريال باريس": "L'Oreal Paris", "loreal": "L'Oreal Paris", "l'oreal": "L'Oreal Paris",
    "شيجلام": "Sheglam", "شي جلام": "Sheglam", "sheglam": "Sheglam",
    "ايسنس": "Essence", "إيسنس": "Essence", "essence": "Essence",
    "سيبيل": "Cybele", "سايبيل": "Cybele", "cybele": "Cybele",
    "اماندا": "Amanda", "أماندا": "Amanda", "amanda": "Amanda",
    "بورجوا": "Bourjois", "bourjois": "Bourjois",
    "فلورمار": "Flormar", "flormar": "Flormar",
    "نيكس": "NYX", "nyx": "NYX",
    "كيكو": "KIKO", "kiko": "KIKO",
    "كاتريس": "Catrice", "catrice": "Catrice",
    "ريميل": "Rimmel", "rimmel": "Rimmel",
    "غارنييه": "Garnier", "جارنييه": "Garnier", "garnier": "Garnier",
    "لاروش بوزيه": "La Roche-Posay", "لا روش بوزيه": "La Roche-Posay", "la roche-posay": "La Roche-Posay", "la roche posay": "La Roche-Posay",
    "سيرافي": "CeraVe", "سيرافى": "CeraVe", "cerave": "CeraVe",
    "فيشي": "Vichy", "فيشى": "Vichy", "vichy": "Vichy",
    "يوسيرين": "Eucerin", "eucerin": "Eucerin",
    "بيوديرما": "Bioderma", "bioderma": "Bioderma",
    "ستارفيل": "Starville", "ستافيل": "Starville", "starville": "Starville",
    "انفينيتي": "Infinity", "إنفينيتي": "Infinity", "انفينتى": "Infinity", "انفينيتى": "Infinity", "انفينيتي كير": "Infinity", "إنفينيتي كير": "Infinity", "انفينيتي فارما": "Infinity", "infinity": "Infinity", "infinity care": "Infinity", "infinity pharma": "Infinity",
    "بيزلين": "Beesline", "beesline": "Beesline",
    "كولاجرا": "Kolagra", "kolagra": "Kolagra", "collagra": "Kolagra",
    "ايفا": "Eva", "إيفا": "Eva", "الو ايفا": "Eva", "ألو إيفا": "Eva", "ايفا سكين": "Eva", "إيفا سكين كلينك": "Eva", "eva": "Eva", "alo eva": "Eva", "eva skin clinic": "Eva", "eva cosmetics": "Eva",
    "شان": "Shaan", "shaan": "Shaan", "shan": "Shaan",
    "كلاري": "Clary", "كلارى": "Clary", "كلارا": "Clary", "clary": "Clary",
    "كابري": "Capri", "كابرى": "Capri", "capri": "Capri",
    "مايت سينما": "Might Cinema", "مايت سينيما": "Might Cinema", "might cinema": "Might Cinema",
    "روز بيري": "Rose Berry", "روز بيرى": "Rose Berry", "روزبيري": "Rose Berry", "rose berry": "Rose Berry", "roseberry": "Rose Berry",
    "روز جولد": "Rose Gold", "روز جولد كوزمتيكس": "Rose Gold", "rose gold": "Rose Gold", "rose gold cosmetics": "Rose Gold",
    "ساندرا": "Sandra", "ساندرا كوزمتيكس": "Sandra", "sandra": "Sandra", "sandra cosmetics": "Sandra",
    "مود": "MOOD", "mood": "MOOD",
    "رو افريكان": "Raw African", "رو أفريكان": "Raw African", "روافريكان": "Raw African", "raw african": "Raw African",
    "دايزر": "Disaar", "ديزار": "Disaar", "ديسار": "Disaar", "ديسار بيوتي": "Disaar", "disaar": "Disaar",
    "ناتافيس": "Natavis", "نتافيس": "Natavis", "natavis": "Natavis",
    "ميلاتكس": "Melatex", "ميلتكس": "Melatex", "ميلاكتس": "Melatex", "حياة ميلاتكس": "Melatex", "melatex": "Melatex", "hayah melatex": "Melatex",
    "فاكيشين": "Vacation", "فاكيشن": "Vacation", "فاكشين": "Vacation", "ڤاكيشن": "Vacation", "vacation": "Vacation",
    "سترونج فيل": "Strongville", "سترونجفيل": "Strongville", "strongville": "Strongville",
    "بليس": "Bless", "bless": "Bless",
    "كارسيل": "Karseell", "karseell": "Karseell",
    "سيروبايب": "Seropipe", "seropipe": "Seropipe",
    "باث اند بودي": "Bath & Body Works", "باث آند بودي": "Bath & Body Works", "bath & body works": "Bath & Body Works", "bath and body works": "Bath & Body Works",
    "فيكتوريا سيكريت": "Victoria's Secret", "فيكتوريا سيكرت": "Victoria's Secret", "victoria's secret": "Victoria's Secret",
    "تريسمي": "TRESemme", "تريسمى": "TRESemme", "tresemme": "TRESemme",
    "بانتين": "Pantene", "pantene": "Pantene",
    "إلفيف": "Elvive", "الفيف": "Elvive", "elvive": "Elvive",
    "جليس": "Gliss", "gliss": "Gliss",
    "فاتيكا": "Vatika", "vatika": "Vatika",
    "اولويز": "Always", "أولويز": "Always", "always": "Always",
    "سوفي": "Sofy", "سوفى": "Sofy", "sofy": "Sofy",
    "كوتكس": "Kotex", "kotex": "Kotex",
    "برايفت": "Private", "private": "Private",
    "كاري فري": "Carefree", "كاريفري": "Carefree", "carefree": "Carefree",
    "ذا أورديناري": "The Ordinary", "ذا اورديناري": "The Ordinary", "the ordinary": "The Ordinary",
    "كوسركس": "COSRX", "cosrx": "COSRX",
    "انوا": "Anua", "أنوا": "Anua", "anua": "Anua",
    "بيوتي اوف جوسون": "Beauty of Joseon", "beauty of joseon": "Beauty of Joseon",
    "نيوتري كوك": "Nutricook", "نيوتريكوك": "Nutricook", "nutricook": "Nutricook",
    "إيتل": "Itel", "ايتل": "Itel", "آيتل": "Itel", "اي تل": "Itel", "itel": "Itel", "eytyl": "Itel",
    "باساب": "Passap", "بساب": "Passap", "passap": "Passap", "basab": "Passap",
    "جيم سير": "GameSir", "جيمسير": "GameSir", "gamesir": "GameSir", "gym syr": "GameSir",
    "ريد ريكس": "Red Rex", "رد ريكس": "Red Rex", "red rex": "Red Rex",
}

NORM_BRAND_EN_MAP = {}
for _k, _v in RAW_BRAND_EN_MAP.items():
    NORM_BRAND_EN_MAP[norm_ar_token(_k)] = _v
    NORM_BRAND_EN_MAP[_k.lower().strip()] = _v

_NORM_GENERIC_BRAND_SET = {norm_ar_token(g) for g in _GENERIC_BRAND_SET if g}

# كلمات تقنية لا نعتبرها أسماء ماركات عند البحث عن اسم لاتيني
_NON_BRAND_LATIN = {
    "usb", "led", "lcd", "oled", "amole", "amoled", "qled", "uhd", "fhd", "hd", "ips",
    "pro", "max", "plus", "mini", "lite", "ultra", "air", "neo", "tws", "anc", "enc",
    "rgb", "argb", "pwm", "wifi", "bluetooth", "gps", "nfc", "pd", "gan", "qc", "type", "aux", "hdmi",
    "vga", "lan", "ssd", "hdd", "ram", "rom", "cpu", "gpu", "fps", "dpi", "mah", "watt",
    "egp", "new", "for", "with", "and", "the", "pack", "pcs", "set", "kit", "box", "bag",
    "car", "home", "smart", "fast", "super", "power", "water", "series", "gen", "model",
    "travel", "traveling", "outdoor", "household", "portable", "universal", "classic",
    "fashion", "women", "men", "kids", "baby", "storage", "clothing", "white", "black",
    "double", "single", "triple", "reusable", "zipper", "plastic", "silicone", "stainless",
    "steel", "magnetic", "foldable", "electric", "digital", "automatic", "manual", "heavy",
    "duty", "multi", "adjustable", "premium", "professional", "original", "piece", "pieces",
    "kitchen", "bathroom", "food", "water", "bags", "bag", "holder", "stand", "cover", "case",
}

# جدول نطق الحروف الإنجليزية المكتوبة بالعربية لاكتشاف الاختصارات تلقائياً (مثل: تي سي إل -> TCL، دي اس بي -> DSP)
_AR_LETTER_NAME_MAP = {
    "ايه": "A", "إيه": "A", "أيه": "A", "اي": "A", "أي": "A", "آي": "I",
    "بي": "B", "بى": "B",
    "سي": "C", "سى": "C",
    "دي": "D", "دى": "D",
    "إي": "E",
    "إف": "F", "اف": "F",
    "جي": "G", "جى": "G",
    "إتش": "H", "اتش": "H",
    "جيه": "J", "جية": "J",
    "كي": "K", "كيه": "K", "كى": "K", "كية": "K",
    "إل": "L", "ال": "L",
    "إم": "M", "ام": "M",
    "إن": "N", "ان": "N",
    "أو": "O", "او": "O",
    "كيو": "Q",
    "آر": "R", "ار": "R", "أر": "R",
    "إس": "S", "اس": "S",
    "تي": "T", "تى": "T",
    "يو": "U",
    "في": "V", "فى": "V",
    "دبليو": "W",
    "إكس": "X", "اكس": "X", "أكس": "X",
    "واي": "Y", "واى": "Y",
    "زد": "Z", "زيد": "Z",
}

def _try_parse_ar_acronym(text):
    """يحول أسماء الماركات المكونة من حروف إنجليزية منطوقة بالعربية إلى اختصار رسمي (مثل: تي سي إل -> TCL)."""
    if not text or not re.search(r'[\u0600-\u06FF]', str(text)):
        return ""
    tokens = [t.strip() for t in re.split(r'[\s\-]+', str(text).strip()) if t.strip()]
    if not (2 <= len(tokens) <= 5):
        return ""
    letters = []
    for tok in tokens:
        mapped = _AR_LETTER_NAME_MAP.get(tok)
        if not mapped:
            return ""
        letters.append(mapped)
    return "".join(letters)

_AR_BRAND_MORPHEMES = {
    "تيك": "Tech", "تك": "Tech", "تكنولوجي": "Technology",
    "ستار": "Star", "هوم": "Home", "هاوس": "House",
    "كير": "Care", "لاين": "Line", "بلاست": "Plast",
    "ماكس": "Max", "بلس": "Plus", "بلاس": "Plus",
    "برو": "Pro", "لايت": "Lite", "لايف": "Life",
    "كافيه": "Cafe", "سبورت": "Sport", "سبورتس": "Sports",
    "فارما": "Pharma", "كوزمتيكس": "Cosmetics", "كوزمتكس": "Cosmetics",
    "ايجيبت": "Egypt", "إيجيبت": "Egypt", "مصر": "Masr",
    "فودز": "Foods", "نيوترشن": "Nutrition", "نيوتريشن": "Nutrition",
    "الكترون": "Electron", "إلكترون": "Electron", "ماستر": "Master",
    "جاليري": "Gallery", "شوب": "Shop", "ستور": "Store",
}

_AR_TRANSLIT_TABLE = {
    'ا': 'a', 'أ': 'a', 'إ': 'e', 'آ': 'a', 'ب': 'b', 'ت': 't', 'ث': 'th',
    'ج': 'g', 'ح': 'h', 'خ': 'kh', 'د': 'd', 'ذ': 'z', 'ر': 'r', 'ز': 'z',
    'س': 's', 'ش': 'sh', 'ص': 's', 'ض': 'd', 'ط': 't', 'ظ': 'z', 'ع': 'a',
    'غ': 'gh', 'ف': 'f', 'ق': 'q', 'ك': 'k', 'ل': 'l', 'م': 'm', 'ن': 'n',
    'ه': 'h', 'ة': 'a', 'و': 'o', 'ي': 'i', 'ى': 'a', 'ئ': 'e', 'ؤ': 'o', 'ء': '',
    'ڤ': 'v', 'پ': 'p', 'چ': 'ch', 'گ': 'g',
}

def _phonetic_skeleton(s):
    """يستخرج الهيكل الصوتي الساكن للكلمة للمقارنة الذكية بين الاسم العربي واللاتيني (مثلاً Choetech <-> تشوتيك)."""
    if not s:
        return ""
    low = str(s).lower()
    low = re.sub(r'تش|ch|sh', 'C', low)
    low = re.sub(r'ف|ph|f|v', 'F', low)
    low = re.sub(r'ك|س|c|k|q|x', 'K', low)
    low = re.sub(r'ج|غ|g|j', 'G', low)
    low = re.sub(r'ب|پ|b|p', 'B', low)
    low = re.sub(r'ت|ط|t', 'T', low)
    low = re.sub(r'د|ض|d', 'D', low)
    low = re.sub(r'ر|r', 'R', low)
    low = re.sub(r'ل|l', 'L', low)
    low = re.sub(r'م|m', 'M', low)
    low = re.sub(r'ن|n', 'N', low)
    low = re.sub(r'ز|ذ|ظ|ص|s|z', 'S', low)
    skel = re.sub(r'[^CFKGBTDRLMNS]', '', low)
    return re.sub(r'(.)\1+', r'\1', skel)

def transliterate_ar_to_en(text):
    """تحويل صوتي احتياطي لأي اسم ماركة عربي غير معروف إلى حروف إنجليزية نظيفة (بدون ترجمة دلالية خاطئة)."""
    acr = _try_parse_ar_acronym(text)
    if acr:
        return acr
    words = []
    for w in re.split(r'\s+', (text or "").strip()):
        if not w:
            continue
        if not re.search(r'[\u0600-\u06FF]', w):
            words.append(w)
            continue
        w_norm = norm_ar_token(w)
        if w_norm in NORM_BRAND_EN_MAP:
            words.append(NORM_BRAND_EN_MAP[w_norm])
            continue
        if w in _AR_BRAND_MORPHEMES:
            words.append(_AR_BRAND_MORPHEMES[w])
            continue
        has_al = bool(re.match(r'^ال', w)) and len(w) > 3
        w_core = re.sub(r'^ال', '', w) if has_al else w
        if w_core in _AR_BRAND_MORPHEMES:
            words.append(f"El {_AR_BRAND_MORPHEMES[w_core]}" if has_al else _AR_BRAND_MORPHEMES[w_core])
            continue
        # معالجة المقاطع الصوتية المركبة مثل (تش -> ch) و (تيك -> tech)
        w_proc = re.sub(r'تش', 'ch', w_core)
        w_proc = re.sub(r'تيك$', 'tech', w_proc)
        out = []
        for idx, ch in enumerate(w_proc):
            if ch in _AR_TRANSLIT_TABLE:
                if ch == 'ي' and idx == 0:
                    out.append('y')
                else:
                    out.append(_AR_TRANSLIT_TABLE[ch])
            elif re.match(r'[A-Za-z0-9\-]', ch):
                out.append(ch)
        s = "".join(out)
        s = re.sub(r'(.)\1{2,}', r'\1\1', s)
        if s:
            cap = s.capitalize()
            if has_al:
                words.append(f"El {cap}")
            else:
                words.append(cap)
    return " ".join(words).strip()

_tr_cache = {}
_tr_lock = threading.Lock()
_TR_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".en_tr_cache.json")
if os.path.exists(_TR_CACHE_FILE):
    try:
        with open(_TR_CACHE_FILE, "r", encoding="utf-8") as _tf:
            _tr_cache = json.load(_tf)
    except Exception:
        _tr_cache = {}

# تصحيح الكلمات العربية المشتركة لفظياً ومصطلحات التجارة الإلكترونية قبل الترجمة لمنع أخطاء مثل (فيش -> Fish، حامل -> pregnant، وسادة ماوس -> mouse pillow)
_AR_PRE_TRANSLATE_FIXES = [
    (re.compile(r'وساد[ةه]\s*(?:ماوس|فأرة|للفأرة)|لوح[ةه]\s*ماوس|بساط\s*(?:ماوس|فأرة)|ماوس\s*باد|ماوسباد'), "ماوس باد"),
    (re.compile(r'مفرش\s*مكتب|حصير[ةه]\s*(?:مكتب|ماوس)|وساد[ةه]\s*مكتب'), "مفرش مكتب"),
    (re.compile(r'حامل\s*(?:إضاءة|اضاءة)\s*ثلاثي(?:\s*القوائم)?'), "ستاند إضاءة ثلاثي القوائم"),
    (re.compile(r'حامل\s*ثلاثي(?:\s*القوائم)?'), "ستاند ثلاثي القوائم"),
    (re.compile(r'شاش[ةه]\s*حماية|واقي\s*(?:ال)?شاش[ةه]|لاصق[ةه]\s*حماية\s*(?:ال)?شاش[ةه]'), "واقي شاشة"),
    (re.compile(r'قالب\s*صابون'), "صابونة"),
    (re.compile(r'شاور\s*ج[ي]?ل'), "جل استحمام"),
    (re.compile(r'مزيل\s*(?:ال)?عرق'), "مزيل عرق"),
    (re.compile(r'قلاية\s*هوائية'), "قلاية هوائية"),
    (re.compile(r'هاند\s*بلندر'), "خلاط يدوي"),
    (re.compile(r'سبيكر'), "مكبر صوت بلوتوث"),
    (re.compile(r'كيبورد'), "لوحة مفاتيح"),
    (re.compile(r'لابتوب|لاب\s*توب'), "لابتوب"),
    (re.compile(r'باور\s*بانك'), "باور بانك"),
    (re.compile(r'اير\s*تاج|إير\s*تاج|ايرتاج'), "AirTag"),
    (re.compile(r'كامي(?=\s*(?:قالب\s*)?صابون)'), "Camay"),
    (re.compile(r'\bفيش(?:ة|ه)?\b'), "قابس كهربائي"),
    (re.compile(r'\bمشترك\b'), "مشترك كهربائي"),
    (re.compile(r'\bكبة\b'), "مفرمة طعام"),
    (re.compile(r'\bمنشر\b'), "ستاند تجفيف ملابس"),
    (re.compile(r'\bحامل\b'), "ستاند"),
    (re.compile(r'\bجراب\b|\bكفر\b'), "جراب حماية"),
    (re.compile(r'ار\s*جي\s*بي|آر\s*جي\s*بي'), "RGB"),
    (re.compile(r'دلـ?ع\s*موبايلك'), ""),
]

_EN_TO_AR_POST_FIXES = [
    (re.compile(r'وساد[ةه]\s*(?:ال)?فأرة|لوح[ةه]\s*(?:ال)?فأرة|وساد[ةه]\s*(?:ال)?ماوس|لوح[ةه]\s*(?:ال)?ماوس'), "ماوس باد"),
    (re.compile(r'ورق[ةه]\s*غش'), "دليل اختصارات"),
    (re.compile(r'\bالفأرة\b'), "الماوس"),
    (re.compile(r'\bفأرة\b'), "ماوس"),
    (re.compile(r'كمبيوتر\s*محمول|حاسوب\s*محمول'), "لابتوب"),
    (re.compile(r'سجاد[ةه]\s*(?:ال)?مكتب|بساط\s*(?:ال)?مكتب'), "مفرش مكتب"),
    (re.compile(r'قابس\s*جداري'), "شاحن حائط"),
    (re.compile(r'مفتاح\s*اختصار'), "اختصارات"),
    (re.compile(r'شريط\s*(?:ال)?طاقة'), "مشترك كهربائي"),
    (re.compile(r'بنك\s*(?:ال)?طاقة'), "باور بانك"),
]


def _replace_ar_brand_aliases_with_en(text, brand_en=""):
    """يستبدل كتابة الماركة بالعربي باسمها الإنجليزي الصحيح قبل الترجمة للإنجليزية حتى لا يترجمها المحرك دلالياً."""
    if not text or not brand_en:
        return text
    out = text
    aliases = [
        k for k, v in RAW_BRAND_EN_MAP.items()
        if v.lower() == brand_en.lower() and re.search(r'[\u0600-\u06FF]', k)
    ]
    aliases.sort(key=len, reverse=True)
    for ar_k in aliases:
        out = re.sub(r'(?:^|\s)' + re.escape(ar_k) + r'(?=\s|$)', f' {brand_en} ', out)
    return re.sub(r'\s+', ' ', out).strip()


def translate_ar_to_en_fast(text, timeout=3.5, brand_en=""):
    """ترجمة سريعة ومخزنة مؤقتاً لتحويل اسم منتج عربي إلى إنجليزي نظيف مع حماية أسماء الماركات وبديل احتياطي مجاني."""
    q = re.sub(r'\s+', ' ', (text or "")).strip()[:160]
    if not q or not re.search(r'[\u0600-\u06FF]', q):
        return q
    if brand_en:
        q = _replace_ar_brand_aliases_with_en(q, brand_en)
    for rx_fix, repl_ar in _AR_PRE_TRANSLATE_FIXES:
        q = rx_fix.sub(repl_ar, q)
    q = re.sub(r'\s+', ' ', q).strip()
    if not q or not re.search(r'[\u0600-\u06FF]', q):
        return q
    with _tr_lock:
        if q in _tr_cache:
            return _tr_cache[q]

    res = ""
    # 1) المحرك الأساسي: Google Translate GTX
    try:
        r = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "ar", "tl": "en", "dt": "t", "q": q},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=timeout,
        )
        if r.ok:
            data = r.json()
            cand = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0]).strip()
            cand = re.sub(r'\s+', ' ', cand)
            if cand and not re.search(r'[\u0600-\u06FF]', cand):
                res = cand
    except Exception:
        pass

    # 2) المحرك الاحتياطي المجاني: MyMemory API (يمنع ظهور Featured Product عند ضغط الطلبات)
    if not res:
        try:
            r2 = requests.get(
                "https://api.mymemory.translated.net/get",
                params={"q": q[:140], "langpair": "ar|en"},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=timeout,
            )
            if r2.ok:
                cand2 = html.unescape((r2.json().get("responseData") or {}).get("translatedText") or "").strip()
                cand2 = re.sub(r'\s+', ' ', cand2)
                if cand2 and not re.search(r'[\u0600-\u06FF]', cand2) and "MYMEMORY WARNING" not in cand2.upper():
                    res = cand2
        except Exception:
            pass

    if res:
        with _tr_lock:
            _tr_cache[q] = res
            if len(_tr_cache) % 25 == 0:
                try:
                    with open(_TR_CACHE_FILE, "w", encoding="utf-8") as f:
                        json.dump(_tr_cache, f, ensure_ascii=False)
                except Exception:
                    pass
        return res
    return ""


def translate_en_to_ar_fast(text, brand_en="", timeout=3.5):
    """
    يترجم عنوان منتج إنجليزي نظيف إلى عربية طبيعية واحترافية مع حماية أسماء الماركات وأكواد الموديلات
    (مثل UGREEN, ATTACK SHARK, AirTag, G34WQi, X68 HE, 8000Hz, USB-C, GaN, DDR5, SSD) حتى لا تُترجم حرفياً!
    """
    q_orig = re.sub(r'\s+', ' ', (text or "")).strip()[:160]
    if not q_orig or not re.search(r'[A-Za-z]{2,}', q_orig):
        return q_orig

    cache_key = f"en2ar:{brand_en.lower()}|{q_orig}"
    with _tr_lock:
        if cache_key in _tr_cache:
            return _tr_cache[cache_key]

    # حماية الماركة والموديلات والرموز التقنية داخل رموز محايدة رقمية لا يمسها المترجم
    protected = []
    q_work = q_orig

    def _stash(val):
        idx = len(protected)
        tok = f"XQZ{idx}ZQ"
        protected.append((tok, val))
        return tok

    if brand_en and len(brand_en) >= 2:
        q_work = re.sub(rf'\b{re.escape(brand_en)}\b', lambda m: _stash(brand_en), q_work, flags=re.I)

    # حماية رموز الموديلات والتقنيات (مثل G34WQi, i5-13420H, X68, 8000Hz, 512GB, SSD, DDR5, USB-C, GaN, RGB, TWS, AirTag, Cat8, WQHD, VA, IPS, OLED, QLED)
    tech_pat = re.compile(
        r'\b(?:'
        r'(?:Core\s+)?i[3579]-\d{4,5}[A-Z]{0,2}|Ryzen\s*[3579]\s*\d{4}[A-Z]{0,2}|'
        r'RTX\s*\d{4}(?:\s*Ti)?|GTX\s*\d{4}|DDR[45]|NVMe|PCIe|'
        r'USB-?C|Type-?C|HDMI|DisplayPort|RJ45|Cat\s*[5678][ae]?|GaN|PD\s*\d+W?|'
        r'AirTag|AirPods|MagSafe|MacBook|iPad|iPhone|ThinkPad|IdeaPad|VivoBook|ZenBook|OneBlade|Soundcore|Nexode|'
        r'Rapid\s+Trigger|RGB|ARGB|TWS|ANC|ENC|WQHD|QHD|FHD|UHD|OLED|QLED|AMOLED|IPS|VA|LED|LCD|SSD|HDD|RAM|DPI|FPS|'
        r'\d+(?:\.\d+)?\s*(?:GB|TB|MB|GHz|MHz|Hz|mAh|Wh|W|mm|cm|m)\b|'
        r'[A-Z]{1,4}\d{2,5}[A-Za-z0-9\-]*|\d{2,4}[A-Z]{1,3}'
        r')\b',
        re.I,
    )
    q_work = tech_pat.sub(lambda m: _stash(m.group(0)), q_work)

    res = ""
    try:
        r = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "en", "tl": "ar", "dt": "t", "q": q_work},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=timeout,
        )
        if r.ok:
            data = r.json()
            cand = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0]).strip()
            if cand and re.search(r'[\u0600-\u06FF]', cand):
                res = cand
    except Exception:
        pass

    if not res:
        try:
            r2 = requests.get(
                "https://api.mymemory.translated.net/get",
                params={"q": q_work[:140], "langpair": "en|ar"},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=timeout,
            )
            if r2.ok:
                cand2 = html.unescape((r2.json().get("responseData") or {}).get("translatedText") or "").strip()
                if cand2 and re.search(r'[\u0600-\u06FF]', cand2) and "MYMEMORY WARNING" not in cand2.upper():
                    res = cand2
        except Exception:
            pass

    if res:
        for tok, val in protected:
            res = re.sub(re.escape(tok), lambda _, v=val: v, res, flags=re.I)
        for rx_p, repl_p in _EN_TO_AR_POST_FIXES:
            res = rx_p.sub(repl_p, res)
        res = re.sub(r'\s+', ' ', res).strip(" -—,:;.")
        with _tr_lock:
            _tr_cache[cache_key] = res
            if len(_tr_cache) % 25 == 0:
                try:
                    with open(_TR_CACHE_FILE, "w", encoding="utf-8") as f:
                        json.dump(_tr_cache, f, ensure_ascii=False)
                except Exception:
                    pass
        return res
    return ""

def save_tr_cache():
    with _tr_lock:
        try:
            with open(_TR_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(_tr_cache, f, ensure_ascii=False)
        except Exception:
            pass
    save_en_meta_cache()

# ---------------------------------------------------------------------------
# 1-ب. جلب بيانات المنتج الرسمية بالإنجليزية من المتجر (/-/en/dp/<ASIN>)
#      تكتشف فوراً أي ترجمة عربية آلية خاطئة من أمازون (مثل تسمية شاحن UGREEN X516 كابلاً!)
# ---------------------------------------------------------------------------
_en_meta_cache = {}
_en_meta_lock = threading.Lock()
_EN_META_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".en_meta_cache.json")
if os.path.exists(_EN_META_CACHE_FILE):
    try:
        with open(_EN_META_CACHE_FILE, "r", encoding="utf-8") as _emf:
            _en_meta_cache = json.load(_emf)
    except Exception:
        _en_meta_cache = {}

def save_en_meta_cache():
    with _en_meta_lock:
        try:
            with open(_EN_META_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(_en_meta_cache, f, ensure_ascii=False)
        except Exception:
            pass

def extract_amazon_asin(url_or_text):
    if not url_or_text:
        return None
    s = str(url_or_text).strip()
    if re.fullmatch(r'[A-Z0-9]{10}', s):
        return s
    m = re.search(r'/(?:dp|gp/product)/([A-Z0-9]{10})\b', s, re.I)
    return m.group(1).upper() if m else None

def fetch_amazon_en_metadata(url_or_asin, timeout=5.0):
    """
    يجلب العنوان الرسمي باللغة الإنجليزية والماركة ومسار الفئة من صفحة أمازون الإنجليزية:
    https://www.amazon.eg/-/en/dp/<ASIN>
    سريع جداً (~0.3 ثانية) ومخزن مؤقتاً لمنع تكرار الطلبات لنفس المنتج.
    """
    asin = extract_amazon_asin(url_or_asin)
    if not asin:
        return {}
    with _en_meta_lock:
        if asin in _en_meta_cache and "image" in _en_meta_cache[asin]:
            return _en_meta_cache[asin]

    en_url = f"https://www.amazon.eg/-/en/dp/{asin}"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    try:
        r = requests.get(en_url, headers=headers, timeout=timeout)
        if not r.ok or len(r.text) < 2000:
            return {}
        raw = r.text
        if "validateCaptcha" in raw or "Robot Check" in raw:
            return {}

        # 1) العنوان الرسمي بالإنجليزية (#productTitle)
        en_title = ""
        m_t = re.search(r'<span[^>]*id=["\']productTitle["\'][^>]*>(.*?)</span>', raw, re.S | re.I)
        if m_t:
            en_title = html.unescape(re.sub(r'<[^>]+>', ' ', m_t.group(1)))
            en_title = re.sub(r'\s+', ' ', en_title).strip()
        if not en_title:
            m_mt = re.search(r'<title[^>]*>(.*?)</title>', raw, re.S | re.I)
            if m_mt:
                cand_t = html.unescape(re.sub(r'<[^>]+>', ' ', m_mt.group(1)))
                cand_t = re.split(r'\s*:\s*(?:Buy Online|Amazon\.eg)|\s*\|\s*Amazon\.eg', cand_t, maxsplit=1, flags=re.I)[0]
                cand_t = re.sub(r'^Amazon\.eg\s*:\s*', '', cand_t, flags=re.I).strip()
                if len(cand_t) >= 6 and "Page Not Found" not in cand_t and "Sorry!" not in cand_t:
                    en_title = re.sub(r'\s+', ' ', cand_t).strip()

        # 2) الماركة الرسمية بالإنجليزية (po-brand أو #bylineInfo)
        en_brand = ""
        m_pb = re.search(r'<tr[^>]*\bpo-brand\b[^>]*>.*?<td[^>]*\ba-span9\b[^>]*>(.*?)</td>', raw, re.S | re.I)
        if m_pb:
            en_brand = html.unescape(re.sub(r'<[^>]+>', ' ', m_pb.group(1)))
        if not en_brand:
            m_by = re.search(r'<a[^>]*id=["\']bylineInfo["\'][^>]*>(.*?)</a>', raw, re.S | re.I)
            if m_by:
                en_brand = html.unescape(re.sub(r'<[^>]+>', ' ', m_by.group(1)))
        if en_brand:
            en_brand = re.sub(r'\s+', ' ', en_brand).strip()
            en_brand = re.sub(r'^(?:Visit the|Brand\s*:?)\s*', '', en_brand, flags=re.I)
            en_brand = re.sub(r'\s*Store$', '', en_brand, flags=re.I).strip()

        # 3) مسار الفئة الرسمي بالإنجليزية (Breadcrumbs)
        en_breadcrumbs = []
        m_bc_div = re.search(
            r'id=["\']wayfinding-breadcrumbs_feature_div["\'][^>]*>(.*?)</div>',
            raw,
            re.S | re.I,
        )
        if m_bc_div:
            for a_txt in re.findall(r'<a[^>]*>(.*?)</a>', m_bc_div.group(1), re.S | re.I):
                c_item = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', a_txt))).strip()
                if c_item:
                    en_breadcrumbs.append(c_item)

        if not en_title and not en_brand and not en_breadcrumbs:
            return {}

        # 4) صورة المنتج الرسمية عالية الدقة (og:image أو JSON-LD أو hiRes/large)
        en_image = ""
        m_img = re.search(r'<meta[^>]*property=["\']og:image["\'][^>]*content=["\'](https://[^"\']+)["\']', raw, re.I)
        if m_img:
            en_image = m_img.group(1).strip()
        if not en_image:
            m_hires = re.search(r'["\'](?:hiRes|large)["\']\s*:\s*["\'](https://[^"\']+)["\']', raw, re.I)
            if m_hires:
                en_image = m_hires.group(1).strip()
        if not en_image:
            for s_ld in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', raw, re.S | re.I):
                try:
                    j = json.loads(s_ld)
                    im = j.get("image")
                    if isinstance(im, list) and im:
                        im = im[0]
                    if isinstance(im, dict):
                        im = im.get("url")
                    if isinstance(im, str) and im.startswith("http"):
                        en_image = im.strip()
                        break
                except Exception:
                    pass

        meta = {
            "en_title": en_title,
            "en_brand": en_brand,
            "en_breadcrumbs": en_breadcrumbs,
        }
        if en_image:
            meta["image"] = en_image
        with _en_meta_lock:
            _en_meta_cache[asin] = meta
            if len(_en_meta_cache) % 20 == 0:
                try:
                    with open(_EN_META_CACHE_FILE, "w", encoding="utf-8") as f:
                        json.dump(_en_meta_cache, f, ensure_ascii=False)
                except Exception:
                    pass
        return meta
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# استخراج وتوحيد الماركة بالإنجليزية دائماً (بدون ترجمة دلالية لأسماء العلم!)
# ---------------------------------------------------------------------------
COMPAT_SPLIT_RE = re.compile(
    r'(?:\b(?:متوافق(?:ة)?\s*مع|مناسب(?:ة)?\s*لـ?|مخصص(?:ة)?\s*لـ?|مصمم(?:ة)?\s*لـ?|خاص(?:ة)?\s*ب(?:جهاز|هاتف|موبايل|ساعة|تابلت)?|بديل(?:ة)?\s*لـ?|'
    r'بتصميم\s*شعار|مزود(?:ة|ه)?\s*بدلاية|'
    r'لحماية|لسماع(?:ة|ات)|لساع(?:ة|ات)|لتابلت|لأجهزة|لاجهزة|لهواتف|لموبايل|للموبايل|لهاتف|للهاتف|لجهاز|لباور\s*بانك|'
    r'compatible\s+with|designed\s+for|fit\s+for|made\s+for|replacement\s+for|case\s+for|cover\s+for|strap\s+for|protector\s+for)\b|'
    r'\bل(?=ايفون|آيفون|أيفون|ايباد|آيباد|سامسونج|جالكسي|جالاكسي|شاومي|ريدمي|هواوي|سماعة|سماعات|ساعة)|'
    r'\bfor(?=\s+(?:iphone|ipad|ipod|macbook|airpods|apple\s*watch|samsung|galaxy|xiaomi|redmi|huawei|honor|oppo|realme|vivo|infinix|soundcore|anker|jbl|sony|earbuds|headphones|smartwatch|laptop|ps[45]|xbox)\b))',
    re.IGNORECASE,
)

_ECOSYSTEM_DEVICE_BRANDS = {
    "apple", "samsung", "xiaomi", "huawei", "honor", "oppo", "realme",
    "vivo", "infinix", "oneplus", "sony", "nintendo",
}

_LEADING_ACCESSORY_PREFIX_RE = re.compile(
    r'^\s*(?:[\w\u0600-\u06FF\-]+\s+){0,2}(?:جراب|كفر|حافظة|واقي\s*(?:ال)?شاش[ةه]|شاش[ةه]\s*حماية|لاصق[ةه]\s*حماية|سكرين|سوار|أستيك|استيك|طوق|غطاء|حامل|case|cover|screen\s*protector|tempered\s*glass|strap|band|collar)\b',
    re.IGNORECASE,
)

_NON_BRAND_FIRST_WORDS = {
    "foldable", "portable", "wireless", "adjustable", "electric", "digital",
    "rechargeable", "magnetic", "stainless", "waterproof", "multifunctional",
    "automatic", "professional", "original", "mini", "large", "small", "pack",
    "set", "pair", "men", "mens", "women", "womens", "kids", "baby", "cotton",
    "replacement", "universal", "heavy", "smart", "fast", "super", "quick",
    "excel", "office", "photoshop", "shortcuts", "shortcut", "gaming", "mechanical",
    "wired", "bluetooth", "optical", "ergonomic", "transparent", "clear", "tempered",
    "silicone", "leather", "aluminum", "aluminium", "metal", "plastic", "wooden",
    "wood", "ceramic", "glass", "rubber", "ultra", "extra", "anti", "non", "slip",
    "desk", "mouse", "mousepad", "keyboard", "laptop", "phone", "mobile", "tablet",
    "screen", "camera", "cat", "dog", "pet", "car", "home", "kitchen", "bath",
    "shower", "body", "face", "hair", "skin", "hand", "nail", "lip", "eye",
    "bar", "soap", "cream", "gel", "oil", "serum", "spray", "lotion", "powder",
    "mask", "pad", "mat", "stand", "holder", "mount", "tripod", "cable", "charger",
    "adapter", "plug", "power", "usb", "type", "high", "low", "new", "hot", "pro",
    "max", "plus", "led", "rgb", "hd", "uhd", "full", "wide", "curved", "round",
    "flat", "long", "short", "soft", "hard", "multi", "dual", "triple", "single",
    "double", "black", "white", "red", "blue", "green", "pink", "gray", "grey",
    "silver", "gold", "brown", "beige", "yellow", "orange", "purple", "colored",
    "colorful", "reflective", "compatible", "for", "with", "box", "bag", "case",
    "cover", "strap", "band", "collar", "glue", "adhesive", "tape", "paper",
    "sheet", "liner", "filter", "classic", "modern", "luxury", "premium",
    "industrial", "commercial", "household", "outdoor", "indoor", "travel",
    "sport", "sports", "fitness", "running", "walking", "boys", "girls", "unisex",
    "adult", "braided", "shielded", "compact", "slim", "thin", "thick", "durable",
    "shockproof", "protective", "water", "thermal", "stainless", "steel",
}

def _clean_latin_brand_candidate(cand):
    if not cand:
        return ""
    c = _STORE_BRAND_NOISE_RE.sub("", str(cand)).strip()
    c = re.sub(r'[>›«»™®©]', '', c).strip(" -—,:;.|/")
    cn = norm_ar_token(c)
    if not c or c.lower() in _GENERIC_BRAND_SET or cn in _NORM_GENERIC_BRAND_SET:
        return ""
    if cn in NORM_BRAND_EN_MAP:
        return NORM_BRAND_EN_MAP[cn]
    if c.lower() in NORM_BRAND_EN_MAP:
        return NORM_BRAND_EN_MAP[c.lower()]
    acr = _try_parse_ar_acronym(c)
    if acr:
        return acr
    if not re.search(r'[\u0600-\u06FF]', c) and re.search(r'[A-Za-z]{2,}', c):
        if c.islower() and len(c) > 3:
            return c.title()[:40]
        return c[:40]
    return ""


# بصمات الموديلات الحصرية التي تحدد الماركة يقيناً حتى لو سقط اسم الماركة من العنوان
_MODEL_BRAND_SIGNATURES = [
    (re.compile(r'\b(?:MG\d{4}(?:/\d{2})?|QP\d{4}(?:/\d{2})?|OneBlade|HD\d{4}(?:/\d{2})?|BHD\d{3}|BHS\d{3}|DST\d{4}|GC\d{4})\b', re.I), "Philips"),
    (re.compile(r'\bKM\d{5}[A-Z]?\b', re.I), "Mienta"),
    (re.compile(r'\b(?:K631|K673|K617|K552|K630|K686|M711|M908|H510\s*Zeus)\b', re.I), "Redragon"),
    (re.compile(r'\b(?:MOBIUZ|EX\d{4}[A-Z]*|ZOWIE)\b', re.I), "BenQ"),
    (re.compile(r'\bSuper\s*Si\b', re.I), "Baseus"),
    (re.compile(r'\b(?:Soundcore\s*)?(?:R50i|P20i|P30i|P40i|K20i|A20i|Liberty\s*4)\b', re.I), "Soundcore"),
    (re.compile(r'\b(?:Nexode|X5\d{2}|CD\d{3})\b', re.I), "UGREEN"),
    (re.compile(r'\b(?:Tapo\s*[A-Z]?\d{2,3}|TL-(?:MR|WR|SG|SF|WA)\d+|Archer\s*[A-Z]?\d+|Deco\s*[A-Z]?\d+)\b', re.I), "TP-Link"),
    (re.compile(r'\b(?:WIN\s*6[08]\s*HE|F75|F87|F99)\b', re.I), "AULA"),
    (re.compile(r'\b(?:CH-\d{3}|XS-\d{3})\b', re.I), "X-SCOOT"),
]

_APPLE_VERIFY_RE = re.compile(
    r'(?:\b(?:apple|iphone|ipad|ipod|airpods|macbook|imac|mac\s*mini|airtag|magsafe|earpods|homepod|apple\s*watch|apple\s*pencil)\b|'
    r'أبل|ابل|آبل|ايفون|آيفون|أيفون|ايباد|آيباد|ايربودز|إيربودز|ماك\s*بوك|ساعة\s*(?:أبل|ابل|آبل)|قلم\s*(?:أبل|ابل|آبل))',
    re.IGNORECASE,
)

_AMAZON_VERIFY_RE = re.compile(
    r'(?:\b(?:amazon\s*basics?|kindle|echo\s*(?:dot|show|pop|studio)?|fire\s*(?:tv|hd|stick)|ring\s*(?:video|doorbell|camera))\b|'
    r'أمازون\s*بيسكس|امازون\s*بيسكس|كيندل|إيكو\s*دوت|ايكو\s*دوت)',
    re.IGNORECASE,
)


_AMBIGUOUS_TITLE_BRAND_TOKENS = {
    norm_ar_token(w) for w in (
        "جيجابايت", "gigabyte", "تانك", "tank", "توتال", "total", "فريش", "fresh",
        "وايت", "white", "نيكست", "next", "كوين", "queen", "نور", "noor",
        "لونا", "luna", "زينا", "zeina", "روزا", "rosa", "برافو", "bravo",
        "ناو", "now", "ون لايف", "one life", "ايكون", "أيكون", "icon",
        "امازون", "أمازون", "amazon", "فينش", "فينيش", "finish",
        "بليس", "bless", "ليفز", "leaves", "برايفت", "private", "أولويز", "اولويز", "always",
        "مود", "mood", "روز جولد", "rose gold", "vacation", "كابري", "capri",
    )
}

_FINISH_VERIFY_RE = re.compile(
    r'(?:غسال[ةه]\s*(?:أطباق|اطباق|صحون)|أقراص\s*(?:غسالة|تنظيف)|جل\s*غسالات|ملمع\s*(?:أطباق|صحون)|ملح\s*غسال|dishwasher|rinse\s*aid|powerball|quantum)',
    re.IGNORECASE,
)


def _is_stolen_accessory_device_brand(cand_en, title="", en_title=""):
    """يمنع سرقة ماركة الجهاز المستهدف (مثل Xiaomi في 'واقي شاشة شاومي 17 تي' أو Apple في 'طوق قطط بدلاية أبل') كماركة مصنّعة للإكسسوار."""
    if not cand_en or cand_en.lower() not in _ECOSYSTEM_DEVICE_BRANDS:
        return False
    c_low = cand_en.lower()
    aliases = [c_low] + [
        norm_ar_token(k) for k, v in RAW_BRAND_EN_MAP.items()
        if v.lower() == c_low and len(norm_ar_token(k)) >= 2
    ]
    for src in (title or "", en_title or ""):
        m_acc = _LEADING_ACCESSORY_PREFIX_RE.match(src)
        if not m_acc:
            continue
        before_acc = norm_ar_token(src[:m_acc.start()])
        # لو الماركة لم تظهر قبل كلمة الإكسسوار نفسها (مثل: واقي شاشة شاومي، شاشة حماية شاومي، طوق قطط أبل) -> فهي الجهاز المستهدف!
        acc_word_match = re.search(
            r'(?:جراب|كفر|حافظة|واقي\s*(?:ال)?شاش[ةه]|شاش[ةه]\s*حماية|لاصق[ةه]\s*حماية|سكرين|سوار|أستيك|استيك|طوق|غطاء|حامل|case|cover|screen\s*protector|tempered\s*glass|strap|band|collar)\b',
            src, re.I,
        )
        prefix_before_acc_word = norm_ar_token(src[:acc_word_match.start()]) if acc_word_match else before_acc
        brand_before_acc = any(
            re.search(r'(?:^|\s)' + re.escape(al) + r'(?:\s|$)', prefix_before_acc_word)
            for al in aliases if al
        )
        if not brand_before_acc:
            return True
    return False


def _extract_brand_from_primary_text(en_primary, t_primary, extra_text=""):
    """يستخرج الماركة المذكورة صراحةً في رأس عنوان المنتج أو عبر بصمة الموديل الحصرية."""
    # تفريق "كامي" بين صابون Camay وماكينة حلاقة Kemei بناءً على السياق
    full_ctx = f"{t_primary or ''} {en_primary or ''} {extra_text or ''}"
    if re.search(r'(?:^|\s)كامي(?:\s|$)', t_primary or ""):
        if re.search(r'صابون|شاور|غسول|عطر|استحمام|كلاسيك|رومانتيك|soap|shower|bar', full_ctx, re.I):
            return "Camay"
        if re.search(r'حلاقة|ماكينة|شعر|تريمير|لحية|km-|trimmer|shaver|clipper', full_ctx, re.I):
            return "Kemei"
    # تفريق الماركات التجميلية التي تشترك لفظياً مع ألوان أو كلمات عامة (Rose Gold / MOOD / Vacation / Capri)
    prim_both = f"{t_primary or ''} {en_primary or ''}"
    if re.search(r'(?:^|\s)(?:روز\s*جولد|rose\s*gold)(?:\s|$)', prim_both, re.I):
        if re.search(r'مكياج|ميكب|بلاشر|روج|كونسيلر|فاونديشن|جلوس|آيشادو|ايشادو|ماسكارا|ماسكرا|تنت|هايلايتر|بودرة|شفاه|عيون|حواجب|باليت|makeup|blush|lipstick|lip\s*(?:gloss|oil|liner)|foundation|concealer|mascara|eyeshadow|palette', full_ctx, re.I) and not re.search(r'جراب|كفر|ساعة|موبايل|ايفون|آيفون|سامسونج|case|watch|iphone|galaxy', prim_both, re.I):
            return "Rose Gold"
    if re.search(r'(?:^|\s)(?:مود|mood)(?:\s|$)', prim_both, re.I):
        if re.search(r'سبلاش|ميست|بدي\s*ميلك|بودي\s*ميلك|بادي|لوشن|كريم\s*يد|body\s*(?:splash|mist|milk|lotion)|hand\s*cream|fragrance\s*mist', full_ctx, re.I):
            return "MOOD"
    if re.search(r'\bvacation\b', prim_both, re.I):
        if re.search(r'غسول|مرطب|سيروم|واقي\s*شمس|صن|شفاه|بشرة|cleanser|serum|sunscreen|spf|moisturizer|lip\s*balm|gel', full_ctx, re.I):
            return "Vacation"
    if re.search(r'(?:^|\s)(?:كابري|كابرى|capri)(?:\s|$)', prim_both, re.I):
        if re.search(r'عطر|برفان|أو\s*دو\s*بارفان|سبلاش|ميست|parfum|perfume|body\s*(?:mist|splash)', full_ctx, re.I):
            return "Capri"

    for src_primary in (en_primary, t_primary):
        if not src_primary:
            continue
        for m_from in re.finditer(r'\b(?:من|ماركة|براند|by)\s+([\w\u0600-\u06FF\-\+]+(?:\s+[\w\u0600-\u06FF\-\+]+)?)', src_primary, re.I):
            phrase = m_from.group(1).strip()
            for candidate in (phrase, phrase.split()[0]):
                cn = norm_ar_token(candidate)
                if cn in NORM_BRAND_EN_MAP and cn not in ("جيجابايت", "gigabyte", "امازون", "أمازون", "amazon"):
                    cand_b = NORM_BRAND_EN_MAP[cn]
                    if not _is_stolen_accessory_device_brand(cand_b, t_primary, en_primary):
                        return cand_b
                acr = _try_parse_ar_acronym(candidate)
                if acr and acr.lower() != "amazon":
                    return acr

        cleaned_src = re.sub(r'\b\d+\s*(?:جيجا\s*بايت|جيجابايت|تيرا\s*بايت|تيرابايت|ميجا\s*بايت|ميجابايت|gigabytes?|terabytes?)\b', ' ', src_primary, flags=re.I)
        head_words = norm_ar_token(" ".join(cleaned_src.split()[:9]))
        best_match = None  # (start_pos, -length, brand_en)
        for k_norm, v_en in NORM_BRAND_EN_MAP.items():
            if len(k_norm) < 2 or k_norm in _AMBIGUOUS_TITLE_BRAND_TOKENS:
                continue
            m_pos = re.search(r'(?:^|\s)(' + re.escape(k_norm) + r')(?:\s|$)', head_words)
            if m_pos:
                if _is_stolen_accessory_device_brand(v_en, t_primary, en_primary):
                    continue
                cand_tuple = (m_pos.start(1), -len(k_norm), v_en)
                if best_match is None or cand_tuple < best_match:
                    best_match = cand_tuple
        if best_match is not None:
            return best_match[2]

    combined_prim = f"{en_primary or ''} {t_primary or ''} {extra_text or ''}"
    for sig_re, sig_brand in _MODEL_BRAND_SIGNATURES:
        if sig_re.search(combined_prim):
            return sig_brand
    return ""


def _is_scraped_brand_valid(cand_en, t_primary, en_primary, extra_text="", title_brand_en=""):
    """
    يتحقق من صحة الماركة المسحوبة من المتجر (en_brand / brand_raw) لمنع تسرب ماركة الهيدر (مثل Apple في نون)
    أو تعارضها مع الماركة الصريحة المكتوبة في عنوان المنتج نفسه!
    """
    if not cand_en:
        return False
    c_low = cand_en.lower().strip()
    if c_low in _GENERIC_BRAND_SET or norm_ar_token(c_low) in _NORM_GENERIC_BRAND_SET:
        return False

    prim_ctx = f"{t_primary or ''} {en_primary or ''}"
    # 1. حارس خاص ضد تسرب ماركة Apple من شريط تنقل المتجر أو إكسسوارات الطرف الثالث، وضد تسرب Amazon من اسم المتجر/البائع
    if c_low == "apple":
        if not _APPLE_VERIFY_RE.search(prim_ctx):
            return False
        if _detect_leading_accessory(t_primary) or _detect_leading_accessory(en_primary) or re.search(r'\b(?:watch\s*band|ocean\s*band|strap\s*for|case\s*for|cover\s*for|compatible\s*with|replacement|240w|100w|65w)\b', prim_ctx, re.I):
            return False
    if c_low == "amazon":
        if not _AMAZON_VERIFY_RE.search(prim_ctx):
            return False
    if c_low == "finish":
        if not _FINISH_VERIFY_RE.search(f"{prim_ctx} {extra_text or ''}"):
            return False
    if _is_stolen_accessory_device_brand(cand_en, t_primary, en_primary):
        return False

    # 2. لو عنوان المنتج الأساسي يذكر ماركة أخرى صراحةً، والماركة المسحوبة غير مذكورة إطلاقاً في العنوان -> الماركة المسحوبة خاطئة
    if title_brand_en and title_brand_en.lower() != c_low:
        prim_both_low = f"{t_primary or ''} {en_primary or ''}".lower()
        prim_both_norm = norm_ar_token(prim_both_low)
        cand_in_title = (c_low in prim_both_low) or any(
            norm_ar_token(k) in prim_both_norm
            for k, v in RAW_BRAND_EN_MAP.items()
            if v.lower() == c_low
        )
        if not cand_in_title:
            return False

    return True


def normalize_brand_english(brand_raw, title="", extra_text="", en_brand="", en_title="", allow_network=True):
    """
    يرجع دائماً اسم الماركة بالإنجليزية النظيفة فقط (مثل Philips, Xiaomi, AULA, El Arosa, UGREEN).
    لا يترجم أسماء الماركات ترجمة دلالية أبداً (فلا يكتب The bride أو Nationalism أو Firstly!).
    """
    t_full = f"{title or ''} {en_title or ''} {extra_text or ''}".strip()
    t_primary = COMPAT_SPLIT_RE.split(title or "", maxsplit=1)[0]
    en_primary = COMPAT_SPLIT_RE.split(en_title or "", maxsplit=1)[0]

    # تفريق كامي (Camay صابون vs Kemei ماكينة حلاقة) على الماركة الخام أيضاً
    if norm_ar_token(brand_raw) == norm_ar_token("كامي"):
        if re.search(r'صابون|شاور|غسول|عطر|استحمام|كلاسيك|رومانتيك|soap|shower|bar', t_full, re.I):
            return "Camay"
        if re.search(r'حلاقة|ماكينة|شعر|تريمير|لحية|km-|trimmer|shaver|clipper', t_full, re.I):
            return "Kemei"

    # استخراج الماركة الصريحة من عنوان المنتج الأساسي أولاً للمقارنة والتحقق
    title_brand_en = _extract_brand_from_primary_text(en_primary, t_primary, extra_text=extra_text)

    # 0. الأولوية القصوى: الماركة الرسمية من النسخة الإنجليزية للمتجر (بشرط اجتياز فحص عدم التعارض مع العنوان!)
    clean_en_b = _clean_latin_brand_candidate(en_brand)
    if clean_en_b and _is_scraped_brand_valid(clean_en_b, t_primary, en_primary, extra_text, title_brand_en):
        return clean_en_b

    # 1. تنظيف الماركة الخام من عبارات المتجر
    b = _STORE_BRAND_NOISE_RE.sub("", str(brand_raw or "")).strip()
    b = re.sub(r'[>›«»™®©]', '', b).strip(" -—,:;.|/")
    if b.lower() in _GENERIC_BRAND_SET or norm_ar_token(b) in _NORM_GENERIC_BRAND_SET:
        b = ""

    # حالة التصحيح الخاص لترجمة أمازون الحرفية لـ Philips ('كتاب فيليب')
    if norm_ar_token(b) == norm_ar_token("كتاب فيليب"):
        return "Philips"

    if b:
        paren_m = re.findall(r'[A-Za-z][A-Za-z0-9\+\-\'&\.\s]{1,28}', b)
        if "/" in b or "|" in b:
            parts = [p.strip() for p in re.split(r'[/\|]', b) if p.strip()]
            matched_part = None
            t_norm = norm_ar_token(t_full)
            for p in parts:
                pn = norm_ar_token(p)
                en_mapped = NORM_BRAND_EN_MAP.get(pn) or NORM_BRAND_EN_MAP.get(p.lower())
                if (pn and pn in t_norm) or (en_mapped and en_mapped.lower() in t_full.lower()):
                    matched_part = en_mapped or p
                    break
            b = matched_part or parts[0]

        bn = norm_ar_token(b)
        mapped_b = NORM_BRAND_EN_MAP.get(bn) or NORM_BRAND_EN_MAP.get(b.lower()) or _try_parse_ar_acronym(b)
        if mapped_b and _is_scraped_brand_valid(mapped_b, t_primary, en_primary, extra_text, title_brand_en):
            return mapped_b

        if paren_m and re.search(r'[\u0600-\u06FF]', b):
            cand = paren_m[0].strip()
            if cand.lower() not in _GENERIC_BRAND_SET:
                cand_mapped = NORM_BRAND_EN_MAP.get(cand.lower(), cand)
                if _is_scraped_brand_valid(cand_mapped, t_primary, en_primary, extra_text, title_brand_en):
                    return cand_mapped

        if not re.search(r'[\u0600-\u06FF]', b):
            if b.lower() not in _GENERIC_BRAND_SET:
                cand_lat = b.title()[:40] if (b.islower() and len(b) > 3) else b[:40]
                if _is_scraped_brand_valid(cand_lat, t_primary, en_primary, extra_text, title_brand_en):
                    return cand_lat
            b = ""

    # 2. الماركة المستخرجة من العنوان الأساسي أو بصمة الموديل
    if title_brand_en:
        return title_brand_en

    # لو لدينا عنوان إنجليزي رسمي يبدأ باسم ماركة لاتيني واضح (مثل Looq Strawberry Fluff...) وليس صفة أو نوع منتج!
    if en_primary:
        first_tok = re.sub(r'[^\w\+\-&]', '', en_primary.split()[0]) if en_primary.split() else ""
        if (
            len(first_tok) >= 3
            and re.match(r'^[A-Z][A-Za-z0-9\+\-&]{2,18}$', first_tok)
            and first_tok.lower() not in _NON_BRAND_LATIN
            and first_tok.lower() not in _GENERIC_BRAND_SET
            and first_tok.lower() not in _NON_BRAND_FIRST_WORDS
            and not re.search(r'^\d', first_tok)
        ):
            cand_first = NORM_BRAND_EN_MAP.get(first_tok.lower(), first_tok)
            if _is_scraped_brand_valid(cand_first, t_primary, en_primary, extra_text, title_brand_en):
                return cand_first

    # 3. لو الماركة المعطاة بالعربي ولم نجدها في القاموس: نطابق هيكلها الصوتي مع أي اسم لاتيني في العنوان أو الوصف أولاً!
    if b and re.search(r'[\u0600-\u06FF]', b):
        b_translit = transliterate_ar_to_en(b)
        b_skel = _phonetic_skeleton(b)
        for lat in re.findall(r'[A-Za-z][A-Za-z0-9\+\-]{2,20}', f"{en_primary} {t_primary} {extra_text}"):
            lat_low = lat.lower()
            if lat_low not in _NON_BRAND_LATIN and lat_low not in _GENERIC_BRAND_SET and lat_low not in _NON_BRAND_FIRST_WORDS and not re.search(r'\d', lat):
                if lat_low in NORM_BRAND_EN_MAP:
                    cand_m = NORM_BRAND_EN_MAP[lat_low]
                    if _is_scraped_brand_valid(cand_m, t_primary, en_primary, extra_text, title_brand_en):
                        return cand_m
                lat_skel = _phonetic_skeleton(lat)
                if (b_skel and len(b_skel) >= 2 and lat_skel == b_skel) or (
                    b_translit and len(b_translit) >= 3 and lat_low[:3] == b_translit.lower()[:3]
                ):
                    cand_t = lat if not lat.islower() else lat.title()
                    if _is_scraped_brand_valid(cand_t, t_primary, en_primary, extra_text, title_brand_en):
                        return cand_t
        # لا نرجع كتابة صوتية حرفية مشوهة (مثل Siliktif Kolikshn أو Bioti Aof Gosihon) إذا لم تطابق اسماً إنجليزياً حقيقياً!
        return ""

    return ""


# ---------------------------------------------------------------------------
# 2. محرك الرؤية الحاسوبية (CLIP Vision Zero-Shot عبر ONNX Runtime الخفيف والسريع)
#    يفحص صورة المنتج الحقيقية ليتعرف على ماهية المنتج بصرياً ويمنع أي تعارض مع النص!
# ---------------------------------------------------------------------------
VISION_PROMPTS = [
    ("kettle", "a product photo of an electric water kettle"),
    ("stand_fan", "a product photo of a standing pedestal fan or electric cooling fan"),
    ("pc_cooler", "a product photo of a PC case cooling fan with RGB LED ring or CPU heatsink"),
    ("tv_stick", "a product photo of an HDMI TV stick streaming media dongle with remote"),
    ("smart_tv", "a product photo of a wide flat screen television or computer monitor"),
    ("security_camera", "a product photo of a home WiFi security surveillance camera"),
    ("charging_cable", "a product photo of a USB charging cable wire cord"),
    ("wall_charger", "a product photo of a USB wall charger power adapter plug"),
    ("plug_adapter", "a product photo of a multi-plug electrical wall socket adapter"),
    ("car_charger", "a product photo of a car cigarette lighter USB charger adapter"),
    ("wireless_charger", "a product photo of a magnetic wireless charging pad or stand"),
    ("power_bank", "a product photo of a portable power bank battery pack"),
    ("router", "a product photo of a wireless WiFi internet router access point or range extender with antennas or ports"),
    ("storage_drive", "a product photo of an external portable SSD drive, hard drive or flash drive"),
    ("water_heater", "a product photo of a domestic water heater mounted on the wall"),
    ("power_strip", "a product photo of an electrical power strip extension socket outlets"),
    ("usb_hub", "a product photo of a multi-port USB-C hub docking station adapter"),
    ("stand_holder", "a product photo of an empty desk phone stand or laptop holder mount"),
    ("stand_mixer", "a product photo of a kitchen stand mixer machine with mixing bowl"),
    ("blender", "a product photo of a kitchen blender jar or hand immersion blender"),
    ("food_chopper", "a product photo of a kitchen electric food chopper bowl with blades"),
    ("juicer", "a product photo of a citrus juicer fruit squeezer machine"),
    ("air_fryer", "a product photo of a digital air fryer kitchen appliance"),
    ("microwave", "a product photo of a microwave oven or electric toaster oven"),
    ("coffee_maker", "a product photo of an electric coffee maker or espresso machine"),
    ("milk_frother", "a product photo of a handheld electric milk frother wand"),
    ("steam_iron", "a product photo of a clothes steam iron or garment steamer"),
    ("ironing_board", "a product photo of a standing foldable ironing board"),
    ("drying_rack", "a product photo of a foldable metal clothes drying rack laundry airer"),
    ("steam_cleaner", "a product photo of a handheld pressurized steam cleaner machine"),
    ("vacuum", "a product photo of a vacuum cleaner appliance"),
    ("washing_machine", "a product photo of a front-load or top-load washing machine"),
    ("cookware", "a product photo of cooking pots frying pan cookware set"),
    ("earbuds", "a product photo of wireless in-ear earbuds with charging case"),
    ("wired_earphones", "a product photo of wired in-ear earphones with audio jack cord"),
    ("headphones", "a product photo of over-ear headphones or gaming headset with mic"),
    ("speaker", "a product photo of a portable bluetooth speaker"),
    ("soundbar", "a product photo of a long horizontal TV soundbar speaker"),
    ("smartphone", "a product photo of a smartphone mobile phone screen and camera"),
    ("protective_case", "a product photo of an empty protective phone or device silicone case cover"),
    ("smartwatch", "a product photo of a wristwatch or digital smartwatch on wrist"),
    ("watch_strap", "a product photo of a replacement watch band strap without watch"),
    ("laptop", "a product photo of an open laptop notebook computer with keyboard"),
    ("tablet", "a product photo of a tablet screen or Kindle e-reader"),
    ("mouse_pad", "a product photo of a flat rectangular computer desk mat mouse pad"),
    ("mouse", "a product photo of a computer mouse or gaming mouse"),
    ("keyboard", "a product photo of a computer keyboard"),
    ("shaver", "a product photo of an electric hair clipper trimmer or shaver"),
    ("scale", "a product photo of a flat digital bathroom or kitchen weighing scale"),
    ("lantern", "a product photo of an LED camping lantern or handheld flashlight"),
    ("shoes", "a product photo of sneakers running shoes or sandals"),
    ("bag_organizer", "a product photo of a backpack laptop bag or zipper organizer pouch"),
    ("storage_organizer", "a product photo of a plastic storage organizer box rack or laundry basket"),
    ("cushion_chair", "a product photo of a seat cushion pillow or back support pad"),
    ("baby_chair", "a product photo of a baby high chair or stroller"),
    ("tools", "a product photo of hand tools pliers wire cutter screwdriver wrench drill hardware tool"),
    ("stationery", "a product photo of ballpoint pens markers notebooks office stationery"),
    ("detergent", "a product photo of laundry detergent pods washing powder cleaning liquid bottle"),
    ("skin_care", "a product photo of skincare cream bottle serum lotion hand wash cosmetics"),
    ("perfume", "a product photo of a glass perfume cologne fragrance spray bottle"),
    ("diapers", "a product photo of a baby diapers jumbo pack"),
    ("tissues", "a product photo of facial tissue box or paper towel rolls"),
    ("clothing", "a product photo of clothing t-shirt pants jacket apparel"),
    ("grocery", "a product photo of food grocery jar coffee pack snack bottle"),
    ("_other_medical", "a product photo of a pill cutter medical box pharmacy accessory"),
    ("_other_hardware", "a product photo of industrial spare parts cutting blades spray can"),
    ("_other_general", "a product photo of a small household retail item accessory"),
]

# فئات ذات شكل بصري هندسي مميز جداً يمكن لـ CLIP حسْمها حتى لو كان النص العربي تالفاً أو عاماً
_HIGH_PRECISION_VISION_CATS = {
    "kettle", "water_heater", "storage_drive", "router", "stand_fan", "pc_cooler", "tv_stick", "smart_tv", "security_camera",
    "charging_cable", "wall_charger", "car_charger", "power_bank", "power_strip",
    "stand_mixer", "blender", "food_chopper", "air_fryer", "microwave", "coffee_maker",
    "steam_iron", "ironing_board", "drying_rack", "vacuum", "washing_machine",
    "cookware", "earbuds", "headphones", "speaker", "smartphone", "smartwatch",
    "laptop", "mouse", "keyboard", "shaver", "shoes",
}

_clip_lock = threading.Lock()
_clip_state = {"ready": False, "failed": False, "vis_sess": None, "txt_embeds": None}
_img_vision_cache = {}

def _init_clip_vision():
    with _clip_lock:
        if _clip_state["ready"] or _clip_state["failed"]:
            return _clip_state["ready"]
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
            from huggingface_hub import hf_hub_download

            repo = "Xenova/clip-vit-base-patch32"
            tok_path = hf_hub_download(repo, "tokenizer.json")
            vis_path = hf_hub_download(repo, "onnx/vision_model_quantized.onnx")
            txt_path = hf_hub_download(repo, "onnx/text_model_quantized.onnx")

            tokenizer = Tokenizer.from_file(tok_path)
            tokenizer.enable_padding(pad_id=49407, pad_token="<|endoftext|>", length=77)
            tokenizer.enable_truncation(max_length=77)

            vis_sess = ort.InferenceSession(vis_path, providers=["CPUExecutionProvider"])
            txt_sess = ort.InferenceSession(txt_path, providers=["CPUExecutionProvider"])

            prompts = [p[1] for p in VISION_PROMPTS]
            enc = tokenizer.encode_batch(prompts)
            input_ids = np.array([e.ids for e in enc], dtype=np.int64)
            txt_in = {"input_ids": input_ids}
            if any(i.name == "attention_mask" for i in txt_sess.get_inputs()):
                txt_in["attention_mask"] = np.array([e.attention_mask for e in enc], dtype=np.int64)
            txt_embeds = txt_sess.run(["text_embeds"], txt_in)[0]
            txt_embeds = txt_embeds / np.linalg.norm(txt_embeds, axis=-1, keepdims=True)

            _clip_state["vis_sess"] = vis_sess
            _clip_state["txt_embeds"] = txt_embeds
            _clip_state["ready"] = True
            return True
        except Exception as e:
            print(f"ℹ️ Vision CLIP fallback (text+context mode): {e}")
            _clip_state["failed"] = True
            return False

_ensure_vision_loaded = _init_clip_vision

def classify_product_image(image_source, timeout=6.0):
    """
    يحلل صورة المنتج بصرياً ويرجع قاموس الاحتمالات وأعلى فئة مرئية.
    يدعم رابط URL للصورة أو بايتات الصورة مباشرة.
    """
    if not image_source:
        return None
    cache_key = image_source if isinstance(image_source, str) else None
    if cache_key and cache_key in _img_vision_cache:
        return _img_vision_cache[cache_key]
    if isinstance(image_source, str) and not image_source.startswith("http"):
        return None
    if not _init_clip_vision():
        return None

    try:
        import numpy as np
        from PIL import Image

        if isinstance(image_source, str):
            r = requests.get(
                image_source,
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=timeout,
            )
            if not r.ok or len(r.content) < 500:
                return None
            raw_bytes = r.content
        else:
            raw_bytes = image_source

        img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        w, h = img.size
        if w < 30 or h < 30:
            return None
        scale = 224.0 / min(w, h)
        nw, nh = int(round(w * scale)), int(round(h * scale))
        img = img.resize((nw, nh), Image.BICUBIC)
        left, top = (nw - 224) // 2, (nh - 224) // 2
        img = img.crop((left, top, left + 224, top + 224))

        mean = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32).reshape(3, 1, 1)
        std = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32).reshape(3, 1, 1)
        arr = (np.transpose(np.asarray(img, dtype=np.float32) / 255.0, (2, 0, 1)) - mean) / std
        px = arr[None, ...]

        img_embeds = _clip_state["vis_sess"].run(["image_embeds"], {"pixel_values": px})[0]
        img_embeds = img_embeds / np.linalg.norm(img_embeds, axis=-1, keepdims=True)
        cos_sims = (img_embeds @ _clip_state["txt_embeds"].T)[0]
        max_cos = float(np.max(cos_sims))
        logits = 100.0 * cos_sims
        exps = np.exp(logits - np.max(logits))
        probs = exps / np.sum(exps)

        prob_map = {}
        for idx, (ckey, _) in enumerate(VISION_PROMPTS):
            val = float(probs[idx])
            if val > prob_map.get(ckey, 0.0):
                prob_map[ckey] = val

        ranked = sorted(prob_map.items(), key=lambda x: x[1], reverse=True)
        res = {
            "top_cat": ranked[0][0],
            "top_prob": ranked[0][1],
            "max_cos": max_cos,
            "second_cat": ranked[1][0] if len(ranked) > 1 else None,
            "second_prob": ranked[1][1] if len(ranked) > 1 else 0.0,
            "probs": prob_map,
        }
        if cache_key:
            if len(_img_vision_cache) > 2500:
                _img_vision_cache.clear()
            _img_vision_cache[cache_key] = res
        return res
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 3. تصنيف وفهم المنتج الشامل (العنوان الكامل + الوصف + المواصفات + مسار الفئة + الصورة)
# ---------------------------------------------------------------------------
# كل عنصر: (cat_key, regex_pattern, ar_label, en_label, fallback_ar_desc)
SMART_CATEGORIES = [
    ("capture_card", r'\b(?:كابتشر\s*كارد|كرت\s*تسجيل|بطاقة\s*التقاط|video\s*capture|capture\s*card)\b',
     "كابتشر كارد لتسجيل الفيديو", "Video Capture Card",
     "كارت تسجيل وبث فيديو احترافي ينقل ويسجل الصورة بدقة فائقة وسرعة عالية بدون تأخير، مثالي للبث المباشر وصناع المحتوى والألعاب."),

    ("tv_stick", r'(?:tv\s*stick|fire\s*tv|streaming\s*(?:stick|media|player|device)|android\s*(?:tv\s*)?box|tv\s*box|chromecast|مشغل\s*(?:وسائط|بث)|جهاز\s*بث|أجهزة\s*فك\s*التشفير|ريسيفر\s*ذكي)',
     "مشغل وسائط ذكي للتلفزيون", "Smart TV Streaming Media Player",
     "مشغل وسائط ذكي يحول التلفزيون العادي إلى شاشة سمارت متكاملة بدقة فائقة مع دعم تطبيقات المشاهدة والبث الصوتي والمرئي بسلاسة."),

    ("ereader", r'\b(?:كيندل|kindle|paperwhite|قارئ\s*كتب\s*إلكتروني)\b',
     "جهاز قراءة إلكتروني Kindle", "Kindle E-Reader",
     "قارئ كتب إلكتروني بشاشة مريحة للعين تشبه الورق الحقيقي بدون توهج، مع بطارية تدوم لأسابيع ومساحة واسعة لآلاف الكتب."),

    ("security_camera", r'(?:كاميرا\s*(?:أمان|امان|مراقبة|داخلية|خارجية|واي\s*فاي|ذكية|لاسلكية|امنية|أمنية)|كاميرات\s*مراقبة|security\s*camera|surveillance\s*camera|ip\s*camera|\btapo\s*c\d+|\bc\d{3}ws\b|\btc\d{2}\b)',
     "كاميرا مراقبة ذكية", "Smart Security Camera",
     "كاميرا مراقبة ذكية بدقة تصوير عالية ورؤية ليلية واضحة، مع كشف ذكي للحركة وتنبيهات فورية على الموبايل لحماية المنزل والمكتب."),

    ("router", r'(?:\b(?:راوتر|رواتر|مودم|ماي\s*فاي|أكسس\s*بوينت|اكسس\s*بوينت|سويتش\s*شبكة|موزع\s*(?:شبكة|واي\s*فاي|وايرلس)|مقوي\s*(?:شبكة|إشارة|واي\s*فاي)|موسع\s*نطاق)\b|'
               r'(?:wifi\s*|wireless\s*|portable\s*|travel\s*|4g\s*|5g\s*|lte\s*|mesh\s*|gigabit\s*)router\b|\brouters?\b|'
               r'\b(?:range\s*extender|wifi\s*extender|wifi\s*repeater|wifi\s*booster|access\s*point|mesh\s*wifi|mifi|vdsl\s*modem|network\s*switch)\b)',
     "راوتر وموزع واي فاي", "Wireless WiFi Router & Extender",
     "راوتر وموزع شبكة لاسلكي عالي السرعة بتغطية قوية وإشارة مستقرة لتوصيل جميع أجهزتك بالإنترنت بسلاسة وبدون تقطيع."),

    ("camera_photo", r'(?:كاميرا\s*(?:فورية|رقمية|تصوير|فوتوغرافية)|instax\s*mini|digital\s*camera|action\s*camera)',
     "كاميرا تصوير", "Instant & Digital Camera",
     "كاميرا تصوير عملية تلتقط صوراً ومقاطع عالية الوضوح بألوان غنية وتفاصيل دقيقة لتوثيق أجمل اللحظات بسهولة."),

    ("wireless_mic", r'(?:\bميكروفون\b|\bمايك\b|مايكروفون|\bmicrophone\b|lavalier\s*mic|\blark\s*m\d)',
     "ميكروفون احترافي", "Wireless & Studio Microphone",
     "ميكروفون عالي النقاء بعزل ذكي للضوضاء المحيطة، يمنحك تسجيلاً صوتياً واضحاً واحترافياً لتصوير الفيديوهات والبث والاجتماعات."),

    ("thermal_printer", r'(?:طابعة\s*(?:حرارية|ملصقات|محمولة|جيب|فورية|صغيرة)|mini\s*printer|thermal\s*printer|label\s*(?:maker|printer)|pocket\s*printer)',
     "طابعة حرارية محمولة", "Portable Thermal Label Printer",
     "طابعة حرارية ذكية تعمل بدون حبر عبر البلوتوث مع الموبايل مباشرة لطباعة الملصقات والملاحظات والصور بسرعة وسهولة."),

    ("office_printer", r'(?:\bطابعة\b|\bبرنتر\b|inkjet\s*printer|laser\s*printer|\bprinter\b)',
     "طابعة مكتبية", "Printer",
     "طابعة عملية عالية الدقة والسرعة لطباعة المستندات والملفات بجودة واضحة وتكلفة تشغيل اقتصادية للمنزل والمكتب."),

    ("gamepad", r'(?:ذراع\s*تحكم|يد\s*تحكم|وحدة\s*(?:تحكم|جهاز\s*التحكم)|جهاز\s*تحكم\s*(?:ألعاب|العاب|الألعاب|سلكي|لاسلكي)|لوحة\s*ألعاب|حامل\s*تبريد\s*ps[45]|محطة\s*شحن\s*وحدة\s*التحكم|\bgamepad\b|game\s*controller|(?:wired|wireless|bluetooth)\s*controller\b|ps[45]\s*cooling\s*stand|controller\s*charger\s*station)',
     "ذراع تحكم للألعاب", "Gaming Controller Gamepad",
     "ذراع تحكم احترافي للألعاب بأزرار سريعة الاستجابة وعصي تحكم عالية الدقة لتجربة لعب سلسة ومريحة."),

    ("keyboard_mouse_combo", r'(?:(?:كيبورد|لوحة\s*مفاتيح)\s*(?:و|مع)\s*(?:ماوس|فأرة)|(?:ماوس|فأرة)\s*(?:و|مع)\s*(?:كيبورد|لوحة\s*مفاتيح)|keyboard\s*(?:and|&|\+)\s*mouse|mouse\s*(?:and|&|\+)\s*keyboard|combo\s*keyboard)',
     "طقم كيبورد وماوس", "Keyboard & Mouse Combo",
     "طقم كيبورد وماوس عملي متكامل بتصميم مريح واستجابة سلسة وسريعة للعمل المكتبي والاستخدام اليومي."),

    ("mouse_pad", r'(?:ماوس\s*باد|ماوسباد|وساد[ةه]\s*(?:ماوس|فأرة|للفأرة|مكتب)|لوح[ةه]\s*ماوس|بساط\s*(?:ماوس|فأرة|للفأرة|مكتب)|مفرش\s*مكتب|حصير[ةه]\s*(?:مكتب|ماوس)|mouse\s*pad|mousepad|desk\s*(?:mat|pad))',
     "ماوس باد", "Gaming & Desk Mouse Pad",
     "ماوس باد بسطح ناعم عالي الدقة وقاعدة مطاطية ثابتة مضادة للانزلاق لتحكم سلس ومريح في الألعاب والعمل."),

    ("gaming_mouse", r'(?:ماوس\s*(?:ألعاب|العاب|جيمنج|للألعاب)|فأرة\s*(?:ألعاب|العاب)|gaming\s*mouse)',
     "ماوس ألعاب احترافي", "Gaming Mouse",
     "ماوس ألعاب احترافي بمستشعر فائق الدقة وسرعة استجابة فورية مع أزرار قابلة للبرمجة وتصميم مريح لليد لساعات اللعب الطويلة."),

    ("mouse", r'(?:\bماوس\b|\bفأرة\b|optical\s*mouse|wireless\s*mouse|\bmouse\b)',
     "ماوس كمبيوتر", "Wireless & Optical Mouse",
     "ماوس كمبيوتر عملي ومريح لليد باستجابة دقيقة وحركة انسيابية ناعمة لإنجاز المهام اليومية والعمل المكتبي بكفاءة."),

    ("gaming_keyboard", r'(?:كيبورد\s*(?:ألعاب|العاب|جيمنج|ميكانيك|ميكانيكي)|لوحة\s*مفاتيح\s*(?:ألعاب|العاب|ميكانيكية)|gaming\s*keyboard|mechanical\s*keyboard)',
     "كيبورد ألعاب ميكانيكي", "Mechanical Gaming Keyboard",
     "كيبورد ألعاب ميكانيكي بمفاتيح سريعة الاستجابة وإضاءة جذابة وهيكل متين يمنحك أفضل أداء في الألعاب والكتابة السريعة."),

    ("keyboard", r'(?:\bكيبورد\b|لوحة\s*مفاتيح|\bkeyboard\b)',
     "لوحة مفاتيح (كيبورد)", "Computer Keyboard",
     "لوحة مفاتيح مريحة وهادئة بأزرار متينة سريعة الاستجابة لتجربة كتابة سلسة ومريحة طوال اليوم."),

    ("usb_hub", r'(?:موزع\s*(?:منافذ|usb|يو\s*اس\s*بي|تايب\s*سي|type-?c|بيانات|شحن|كمبيوتر|لابتوب)|محول\s*متعدد\s*المنافذ|محور\s*usb|محول\s*usb\s*متعدد|usb(?:-?c)?\s*hub|type-?c\s*hub|\d+\s*-?\s*port\s*hub|\bhub\s*(?:lite|pro|\d)|docking\s*station|multi-?port\s*(?:hub|adapter))',
     "موزع منافذ USB-C متعدد", "Multi-Port USB-C Hub",
     "موزع منافذ متعدد عالي السرعة يوسّع مداخل اللابتوب والموبايل لتوصيل الشاشات والفلاشات والشحن السريع في وقت واحد."),

    ("usb_adapter", r'(?:محول\s*(?:من\s*النوع\s*c|تايب\s*سي|usb|otg)|وصلة\s*تحويل\s*(?:usb|تايب\s*سي|type-?c)|(?:usb-?c?|type-?c)\s*to\s*(?:usb|type-?c|lightning|hdmi|3\.5)\s*.*?\b(?:adapter|converter)\b|\botg\s*adapter\b)',
     "محول وتوصيل USB/Type-C", "USB-C & OTG Adapter",
     "محول توصيل ذكي فائق السرعة لتوصيل الفلاشات والكابلات والأجهزة ونقل البيانات بكفاءة عالية."),

    ("jump_starter", r'(?:مشغل\s*بطارية\s*(?:ال)?سيارة|شاحن\s*بطارية\s*(?:ال)?سيارة|بوستر\s*بطارية|jump\s*starter)',
     "مشغل وشاحن بطارية سيارة محمول", "Car Battery Jump Starter Power Bank",
     "جهاز طوارئ محمول لتشغيل بطارية السيارة وشحن الأجهزة الإلكترونية بأمان وقوة عالية."),

    ("phone_cooler", r'(?:مبرد\s*(?:موبايل|هاتف|جوال|مغناطيسي)|مروحة\s*تبريد\s*(?:للموبايل|للهاتف|موبايل)|mobile\s*(?:phone\s*)?cooler|phone\s*cooler|magnetic\s*cooler)',
     "مبرد موبايل للألعاب", "Magnetic Mobile Phone Cooler",
     "مبرد موبايل مغناطيسي قوي بتبريد فوري سريع يحافظ على برودة الهاتف وثبات الفريمات أثناء الألعاب الثقيلة."),

    ("laptop_cooler", r'(?:قاعدة\s*تبريد|مبرد\s*لابتوب|مروحة\s*تبريد\s*لابتوب|cooling\s*pad|laptop\s*cooler)',
     "قاعدة تبريد لابتوب", "Laptop Cooling Pad",
     "قاعدة تبريد للابتوب بمراوح قوية وهادئة تحافظ على حرارة الجهاز منخفضة أثناء الألعاب والعمل الثقيل مع زوايا ارتفاع مريحة."),

    ("laptop_bag", r'(?:شنطة\s*(?:ظهر\s*)?لابتوب|حقيبة\s*(?:ظهر\s*)?لابتوب|جراب\s*لابتوب|laptop\s*(?:bag|backpack|sleeve))',
     "حقيبة لابتوب", "Laptop Backpack & Bag",
     "حقيبة لابتوب مبطنة ومتينة مقاومة للصدمات والمياه، بجيوب منظمة لحمل اللابتوب والشاحن والملحقات بأمان وأناقة."),

    ("bag_organizer", r'(?:شنطة\s*(?:تنظيم|سفر|ظهر|يد|كتف|خصر|رياضية)|حقيبة\s*(?:تنظيم|تخزين|سفر|ظهر|يد|كتف|إلكترونيات)|organizer\s*(?:bag|pouch)|travel\s*(?:pouch|bag)|\bbackpack\b)',
     "حقيبة وشنطة تنظيم", "Organizer & Travel Bag",
     "حقيبة عملية مقسمة بذكاء من خامات متينة مقاومة للمياه لتنظيم وحفظ مقتنياتك وإلكترونياتك بترتيب وسهولة في السفر والتنقل."),

    ("protective_case", r'(?:\bجراب\b|\bكفر\b|غطاء\s*(?:حماية|سيليكون|سماع(?:ة|ات)|إيربودز|ايربودز|موبايل|هاتف|تابلت|ساعة|خلفي|شفاف)|حافظة\s*(?:حماية|سيليكون|سماع(?:ة|ات)|إيربودز|ايربودز|موبايل|هاتف|تابلت|جلد|شفافة|مقاومة)|جراب\s*حماية|protective\s*(?:case|cover)|phone\s*case|silicone\s*(?:case|cover)|shockproof\s*(?:case|cover)|magsafe\s*case|(?:earbuds?|airpods?|headphones?|buds|tablet|ipad|iphone|galaxy|smartwatch|watch|controller)\s*(?:protective\s*|silicone\s*|leather\s*|clear\s*|hard\s*|soft\s*|tpu\s*|carrying\s*|charging\s*|shockproof\s*)*(?:case|cover|skin|pouch|sleeve)|(?:case|cover|skin|pouch|sleeve)\s*(?:for|compatible\s*with)\b|(?:clear|hard|soft|tpu|leather|rugged|armor|liquid\s*silicone|hybrid|wallet|flip|magnetic|cartoon|3d)\s*(?:case|cover))',
     "جراب وحافظة حماية", "Protective Case Cover",
     "جراب حماية متين مقاوم للصدمات والخدوش بحواف مرتفعة لحماية الجهاز والكاميرا مع ملمس مريح وتصميم أنيق."),

    ("screen_protector", r'(?:لاصقة?\s*حماية|شاش[ةه]\s*حماية|سكرين(?:\s*بروتكتور|\s*حماية|\s*زجاجي|\s*موبايل|\s*تابلت|\s*ساعة)?|واقي\s*(?:شاشة|عدسة|كاميرا)|حامي\s*(?:شاشة|كاميرا)|زجاج\s*(?:مقوى|حماية)|screen\s*protector|tempered\s*glass|camera\s*lens\s*protector|hydrogel\s*film)',
     "لاصقة حماية شاشة زجاجية", "Tempered Glass Screen Protector",
     "لاصقة حماية زجاجية مقواة عالية الشفافية تحمي الشاشة من الخدوش والصدمات مع الحفاظ الكامل على حساسية اللمس."),

    ("watch_strap", r'(?:\bسوار\b|\bأستيك\b|\bاستيك\b|(?:حزام|رباط)\s*(?:ساعة|معصم|يد|رياضي)|watch\s*(?:band|strap)|replacement\s*(?:band|strap)|(?:silicone|leather|metal|nylon|milanese)\s*(?:band|strap)\s*for\b)',
     "سوار ساعة ذكية", "Smartwatch Band Strap",
     "سوار معصم مريح ومتين بخامات لطيفة على الجلد ومقاومة للتعرق، سهل التركيب وتعديل المقاس للاستخدام الرياضي واليومي."),

    ("power_strip", r'(?:مشترك\s*كهربائ?ي?|توصيل[ةه]\s*(?:كهربائية|كهرباء)|مشترك\s*(?:مضيئ|مضيء|ذكي|سلك|توصيل|بمنافذ|حماية|اي\s*لوك|آي\s*لوك|أيلوك|ايلوك|ilock|لدنيو|ldnio)|مشترك\b[^\n،,]{0,35}?\b(?:منافذ|مخارج|فيش|3500|2500)|وصلة\s*مشترك|power\s*strip|extension\s*(?:socket|cord|lead)|multi[\s\-]*socket|surge\s*protector)',
     "مشترك كهربائي", "Power Strip Extension",
     "مشترك كهربائي آمن ومتين بمنافذ متعددة وخامات مقاومة للحرارة مع حماية متكاملة للأجهزة من تذبذب التيار والماس الكهربائي."),

    ("plug_adapter", r'(?:محول\s*(?:قابس|فيش[ةه]?|ثلاثي|ثنائي|كهرباء|سفر\s*عالمي)|فيش[ةه]?\s*(?:مشترك|ثلاثي[ةه]?|ثنائي[ةه]?|ذكي[ةه]?|كهرباء|حائط|أيلوك|ايلوك|اي\s*لوك|آي\s*لوك|ilock|ldnio)|قابس\s*(?:كهربائي|ذكي|ثلاثي|حائط|محول)|plug\s*adapter|travel\s*adapter|socket\s*adapter|wall\s*(?:socket|outlet)\s*adapter|universal\s*adapter)',
     "محول وقابس كهربائي", "Electrical Plug & Socket Adapter",
     "محول وقابس كهربائي آمن ومتين من خامات مقاومة للحرارة لتوصيل الأجهزة بثبات وحماية تامة من زيادة التيار."),

    ("power_bank", r'(?:باور\s*بانك|ب[ا]?نك\s*الطاقة|شاحن\s*متنقل|بطارية\s*(?:متنقلة|احتياطية|محمولة|خارجية)|شاحن\s*محمول|power\s*bank|portable\s*(?:charger|power))',
     "باور بانك (شاحن متنقل)", "Portable Power Bank",
     "باور بانك بسعة شحن عملية وتقنيات شحن سريع آمنة لشحن الموبايل والأجهزة بكفاءة أثناء السفر والتنقل."),

    ("car_charger", r'(?:شاحن\s*سيار[ةه]|car\s*charger)',
     "شاحن سيارة سريع", "Fast Car Charger",
     "شاحن سيارة سريع متعدد المنافذ بتصميم مدمج يثبت بإحكام ويشحن هواتفك وأجهزتك بأمان وكفاءة عالية أثناء القيادة."),

    ("wireless_charger", r'(?:شاحن\s*لاسلكي|شاحن\s*مغناطيسي\s*لاسلكي|wireless\s*charger|magsafe\s*charger)',
     "شاحن لاسلكي سريع", "Magnetic Wireless Charger",
     "شاحن لاسلكي ذكي بتثبيت مغناطيسي مريح وشحن مستقر وآمن للأجهزة المتوافقة مع حماية من السخونة الزائدة."),

    ("laptop_charger", r'(?:شاحن\s*لابتوب|laptop\s*(?:charger|adapter)|ac\s*power\s*adapter\s*\d+w)',
     "شاحن لابتوب", "Laptop Power Adapter Charger",
     "شاحن لابتوب عالي الكفاءة بقدرة كهربائية مستقرة وحماية متكاملة ضد زيادة الجهد والحرارة لشحن آمن وسريع."),

    ("wall_charger", r'(?:شاحن\s*(?:[^\n،,]{0,25}?\s+)?(?:حائط|جداري|سريع|عالي\s*السرعة|نانو|سفر|ذكي|موبايل|هاتف|منزلي|مكتبي|أصلي|اصلي|تايب\s*سي|usb-?c|pd|من\s+\w+|بمنفذ|بمنفذين|بقوة|بقدرة|gan|\d{2,3}\s*(?:وات|واط|w\b))|راس\s*شاحن|رأس\s*شاحن|شاحن\s*(?:r\d+|ch[\s\-]?\d+)|wall\s*charger|mains\s*charger|fast\s*charger|quick\s*charger|gan\s*(?:wall\s*)?charger|nano\s*charger|usb-?c\s*(?:wall\s*|fast\s*)?charger)',
     "شاحن سريع", "Fast Wall Charger",
     "شاحن حائط سريع يدعم تقنيات الشحن الذكي لتزويد هاتفك وأجهزتك بأعلى سرعة شحن آمنة مع حماية ضد السخونة."),

    ("ethernet_cable", r'(?:(?:كابل|كيبل|سلك|وصلة)\s*[^\n،,]{0,55}?(?:إيثرنت|ايثرنت|انترنت|إنترنت|شبكة|لان|(?:كات|cat)\s*[5678][ae]?\b|rj45)|(?:إيثرنت|ايثرنت|ethernet|lan|rj45|(?:كات|cat)\s*[5678][ae]?\b)\s*[^\n،,]{0,40}?(?:كابل|كيبل|سلك|cable)|ethernet\s*(?:network\s*|patch\s*)?cable|\bcat\s*[5678][ae]?\b.*?\bcable\b|\brj45\b.*?\bcable\b|lan\s*cable)',
     "كابل إنترنت وشبكة Ethernet", "High-Speed Ethernet LAN Cable",
     "كابل شبكة إيثرنت عالي السرعة لنقل الإنترنت والبيانات بثبات فائق واستجابة فورية بدون تقطيع للألعاب والراوتر والكمبيوتر."),

    ("audio_cable", r'(?:كابل\s*(?:صوت|aux|ستيريو)|وصلة\s*(?:صوت|aux)|سلك\s*aux|aux\s*cable|audio\s*cable|3\.5\s*mm\s*.*?\bcable\b)',
     "كابل صوت AUX", "AUX Stereo Audio Cable",
     "كابل صوت AUX مضفر عالي النقاء لنقل الصوت بوضوح تام بدون تشويش بين الموبايل والسيارة والسماعات."),

    ("hdmi_cable", r'(?:كابل\s*hdmi|وصلة\s*hdmi|سلك\s*hdmi|hdmi\s*(?:2\.\d\s*)?cable)',
     "كابل عرض HDMI", "High-Speed HDMI Cable",
     "كابل HDMI فائق السرعة لنقل الصورة والصوت بدقة عالية وثبات تام بين الشاشات والريسيفر والكمبيوتر وأجهزة الألعاب."),

    ("charging_cable", r'(?:كابل\s*(?:شحن|للشحن|شاحن|بيانات|تايب\s*سي|ماج|usb|type-?c|lightning|micro\s*usb|سريع|متعدد|مضفر|من\s+\w+|r\d+)|مجموعة\s*كابل|سلك\s*شحن|وصلة\s*شحن|(?:usb-?c?|type-?c|lightning|micro\s*usb|data(?:\s*transfer)?|charging)\s*(?:to\s*[\w\-]+\s*)?cable\b)',
     "كابل شحن ونقل بيانات", "Fast Charging & Data Cable",
     "كابل شحن ونقل بيانات متين ومضفر يدعم الشحن السريع ومقاوم للثني والقطع للاستخدام اليومي المكثف."),

    ("stand_holder", r'(?:حامل\s*(?:موبايل|هاتف|جوال|لابتوب|تابلت|شاشة|سيارة|مكتب|ثلاثي|ترايبود)|ستاند\s*(?:موبايل|هاتف|جوال|لابتوب|تابلت|مكتب|تصوير)|laptop\s*stand|phone\s*(?:stand|holder|mount)|car\s*(?:mount|holder)|tablet\s*stand|\btripod\b)',
     "حامل وستاند تثبيت", "Adjustable Stand Holder",
     "حامل تثبيت متين وقابل للتعديل بزوايا مريحة وثبات عالي لوضع الموبايل أو اللابتوب في مستوى النظر المريح."),

    ("storage_drive", r'(?:\bهارد\s*(?:ssd|خارجي|محمول|داخلي|ميكانيكي|صلب)?\b|\bssd\b|\bnvme\b|\bhdd\b|قرص\s*(?:صلب|تخزين)|وحدة\s*تخزين\s*(?:خارجية|محمولة|داخلية|ssd)|ذاكرة\s*فلاشية|\bفلاش[ةه]\b|فلاش\s*درايف|كارت\s*ميموري|بطاقة\s*ذاكرة|external\s*ssd|portable\s*ssd|internal\s*ssd|solid\s*state\s*drive|external\s*hard\s*drive|\bhard\s*drive\b|\bflash\s*drive\b|\bthumb\s*drive\b|\busb\s*drive\b|\bmemory\s*card\b|\bmicrosd\b|\bsd\s*card\b)',
     "هارد SSD محمول", "External Portable SSD Storage",
     "وحدة تخزين ونقل بيانات فائقة السرعة بتصميم مدمج وعملي لحفظ الملفات والنسخ الاحتياطي بأمان وكفاءة."),

    ("laptop", r'(?:\bلابتوب\b|لاب\s*توب|حاسوب\s*محمول|كمبيوتر\s*محمول|\blaptop\b|\bnotebook\b|\bvivobook\b|\bzenbook\b|\bideapad\b|\bthinkpad\b|\bthinkbook\b|\blegion\b|\bmacbook\b|\bloqs?\b|\btuf\s*gaming\b)',
     "لابتوب", "Laptop",
     "لابتوب قوي الأداء يجمع بين سرعة المعالجة والشاشة المريحة والبطارية الاعتمادية لإنجاز الدراسة والعمل والألعاب بكفاءة."),

    ("tablet", r'(?:\bتابلت\b|جهاز\s*لوحي|\bآيباد\b|\bايباد\b|\bipad\b|\btablet\b|galaxy\s*tab\b|redmi\s*pad\b|matepad\b|honor\s*pad\b)',
     "تابلت ذكي", "Smart Tablet",
     "تابلت ذكي بشاشة واسعة عالية الوضوح وأداء سلس للدراسة والترفيه وتصفح التطبيقات مع بطارية تدوم طوال اليوم."),

    ("smartwatch", r'(?:ساعة\s*[^\n،,]{0,25}?\b(?:ذكية|الذكية|سمارت)\b|ساعة\s*(?:ريدمي|شاومي|أبل|ابل|سامسونج|جالكسي|هواوي|هونر|أورايمو|اورايمو|هاينو|تتبع|رياضية)|سوار\s*ذكي|جهاز\s*قابل\s*للارتداء\s*لتتبع|متتبع\s*(?:اللياقة|الصحة|النشاط)|ووتش\s*\d|smart\s*watch|\bsmartwatch\b|fitness\s*tracker|smart\s*band|redmi\s*watch|apple\s*watch|galaxy\s*watch|huawei\s*(?:watch|band)|\bmi\s*band\s*\d+|\bt800\b.*?\b(?:ساعة|watch)\b)',
     "ساعة وسوار تتبع ذكي", "Smartwatch & Fitness Tracker",
     "ساعة ذكية أنيقة بشاشة واضحة لمتابعة الإشعارات والمكالمات والنشاط الرياضي ونبضات القلب مع بطارية طويلة العمر."),

    ("wristwatch", r'(?:ساعة\s*(?:يد|رجالي|رجالية|حريمي|نسائية|كوارتز|كلاسيك|أنالوج|انالوج|كاسيو|نافيفورس)|casio\s*.*?\bwatch\b|quartz\s*watch|analog\s*watch|chronograph\s*watch)',
     "ساعة يد أنيقة", "Wristwatch",
     "ساعة يد أنيقة بتصميم عصري وخامات متينة مقاومة للخدش تمنحك مظهراً راقياً ودقة عالية في التوقيت."),

    ("gaming_monitor", r'(?:شاشة\s*(?:ألعاب|العاب|كمبيوتر|منحنية|جيمنج)|شاشة\s*[^\n،,]{0,25}?\b(?:22|24|27|32|34)\s*(?:بوصة|انش|إنش|inch)|gaming\s*monitor|curved\s*monitor|\b\d{2}\s*(?:انش|بوصة|inch)\s*\d{2,3}\s*hz\b|\bmonitor\b)',
     "شاشة كمبيوتر وألعاب", "Gaming & PC Monitor",
     "شاشة عرض عالية الدقة بمعدل تحديث سريع وألوان غنية وزوايا رؤية واسعة لتجربة ألعاب وعمل احترافية مريحة للعين."),

    ("remote_control", r'(?:ريموت\s*كنترول|جهاز\s*تحكم\s*عن\s*بعد|remote\s*control)',
     "ريموت كنترول ذكي", "Smart Remote Control",
     "ريموت كنترول عملي وسريع الاستجابة بأزرار مريحة وإشارة قوية للتحكم السلس عن بعد."),

    ("smart_tv", r'(?:\bتلفزيون\b|\bتلفاز\b|شاشة\s*(?:تلفزيون|سمارت|ذكية\s*\d{2}|عرض\s*ذكية)|smart\s*(?:led\s*|4k\s*|uhd\s*|vidaa\s*|google\s*|android\s*)?tv|qled\s*tv|oled\s*tv|uhd\s*tv|google\s*tv|vidaa\s*tv|android\s*tv\s*\d{2})',
     "شاشة تلفزيون ذكية", "Smart TV",
     "شاشة تلفزيون ذكية بدقة فائقة وألوان نابضة بالحياة مع نظام ذكي مدمج لتشغيل تطبيقات المشاهدة وصوت نقي غامر."),

    ("smartphone", r'(?:\bموبايل\b|هاتف\s*(?:ذكي|محمول)|\bجوال\b|\bsmartphone\b|\b(?:iphone|آيفون|ايفون)\s*1\d\b|(?:جالكسي|جالاكسي|galaxy)\s*(?:s\d{1,2}|a\d{2}|m\d{2}|z\s*(?:fold|flip))\b|(?:redmi\s*note|ريدمي\s*نوت)\s*\d+\b|(?:ريدمي|redmi|بوكو|poco|انفينيكس|إنفينيكس|infinix|ريلمي|realme|أوبو|اوبو|oppo|هونر|honor|تكنو|tecno|إيتل|ايتل|itel)\s*[a-z0-9\u0600-\u06FF\s]{1,22}\b(?:4g|5g|رام|ram|ثنائي\s*الشريحة|dual\s*sim)\b|(?:ثنائي\s*الشريحة|dual\s*sim).*?\b(?:4g|5g|جيجابايت|\d+gb)\b|\b\d{1,2}\s*(?:جيجا(?:بايت)?|gb)\s*(?:رام|ram)\b.*?\b(?:64|128|256|512)\s*(?:جيجا(?:بايت)?|gb)\b|موبايل\s*(?:سامسونج|شاومي|أبل|ابل|ريلمي|أوبو|اوبو|إنفينيكس|انفينكس|هونر|فيفو))',
     "موبايل ذكي", "Smartphone",
     "هاتف ذكي متكامل بمعالج قوي وشاشة سريعة الوضوح وكاميرات عالية الدقة مع بطارية كبيرة تدعم الشحن السريع."),

    ("gaming_headset", r'(?:سماع(?:ة|ات)\s*(?:رأس\s*)?(?:ألعاب|العاب|الألعاب|للألعاب|جيمنج)|سماعة\s*رأس\s*.*?\bللألعاب\b|gaming\s*headset)',
     "سماعة رأس للألعاب", "Gaming Headset",
     "سماعة رأس احترافية للألعاب بصوت محيطي دقيق لتحديد الاتجاهات وميكروفون نقي للتواصل ووسائد أذن مريحة جداً."),

    ("headphones", r'(?:سماع(?:ة|ات)\s*(?:رأس|راس)|فوق\s*الأذن|على\s*الأذن|over-?ear\s*headphones|on-?ear\s*headphones|wireless\s*headphones|\bheadphones\b|\bheadset\b)',
     "سماعة رأس", "Over-Ear Headphones",
     "سماعة رأس مريحة بصوت غني وواضح وعزل ممتاز للضوضاء مع وسائد ناعمة للاستماع المريح لفترات طويلة."),

    ("wired_earphones", r'(?:سماع(?:ة|ات)\s*(?:أذن\s*|اذن\s*)?\bسلكية\b|wired\s*(?:in-?ear\s*)?(?:earphones|earbuds))',
     "سماعة أذن سلكية", "Wired In-Ear Earphones",
     "سماعة أذن سلكية بصوت نقي وباس متوازن وميكروفون مدمج للمكالمات الواضحة مع سلك متين وتصميم مريح للأذن."),

    ("earbuds", r'(?:سماع(?:ة|ات)\s*(?:أذن|اذن|بلوتوث|لاسلكية|ايربودز?|إيربودز?)|داخل\s*الأذن|ايربودز|إيربودز|جالاكسي\s*بادز|جالكسي\s*بادز|ريدمي\s*بادز|فري\s*بادز|فري\s*كليب|in-?ear\s*(?:earphones|earbuds|headphones|wireless)|earbuds|airpods|true\s*wireless|\btws\b|freeclips?|spacebuds|freebuds|\b(?:r50i|p20i|p30i|p40i|k20i|a20i|a30i|v20i|c30i|c40i)\b|liberty\s*(?:buds|\d)|wave\s*(?:beam|buds|flex))',
     "سماعة أذن لاسلكية", "True Wireless Earbuds",
     "سماعة أذن لاسلكية بصوت نقي غني بالباس وميكروفون واضح للمكالمات مع بطارية تدوم طويلاً وعلبة شحن مدمجة."),

    ("soundbar", r'(?:ساوند\s*بار|\bsoundbar\b|sound\s*bar)',
     "مكبر صوت ساوند بار", "Soundbar Speaker",
     "ساوند بار قوي يمنحك تجربة صوت سينمائي محيطي واضح وعميق للتلفزيون والأفلام والألعاب مع توصيل لاسلكي وسلكي سهل."),

    ("speaker", r'(?:مكبر\s*صوت|صب\s*بلوتوث|\bسبيكر\b|\baequr\s*v\d+\b|bluetooth\s*speaker|portable\s*speaker|wireless\s*speaker|party\s*speaker|\bspeaker\b)',
     "مكبر صوت بلوتوث", "Bluetooth Speaker",
     "مكبر صوت محمول بصوت قوي ونقي وباس عميق مع اتصال بلوتوث سريع وبطارية ممتازة للاستخدام في المنزل والرحلات."),

    ("pc_cooler", r'(?:مروحة\s*(?:كيسة|كمبيوتر|معالج|بروسيسور|تبريد\s*(?:كمبيوتر|معالج|كيسة|مائي))|مراوح\s*(?:كيسة|تبريد\s*كمبيوتر|argb|rgb)|تبريد\s*مائي\s*(?:للمعالج|للكمبيوتر)|cpu\s*(?:cooler|fan|liquid\s*cooler)|case\s*fan|pc\s*(?:cooling\s*)?fan|\bargb\b[^\n]{0,35}?\b(?:120\s*mm|140\s*mm|pwm|fan)\b|\bpwm\b[^\n]{0,25}?\bfan\b|aio\s*liquid\s*cooler)',
     "مروحة وتبريد كمبيوتر احترافي", "PC Case & CPU Cooling Fan",
     "مروحة وتبريد احترافي للكمبيوتر بتدفق هواء قوي وتشغيل هادئ مع إضاءة جذابة للحفاظ على برودة المعالج والكيسة تحت الضغط."),

    ("stand_fan", r'(?:مروحة\s*(?:ستاند|عمود|عمودية|أرضية)|stand\s*fan|pedestal\s*fan)',
     "مروحة ستاند عمودية", "Stand Pedestal Fan",
     "مروحة ستاند قوية بتدفق هواء منعش وسرعات متعددة مع توزيع تلقائي للهواء وتشغيل هادئ وموفر للطاقة."),

    ("fan", r'(?:مروحة\s*(?:سقف|حائط|مكتب|بوكس|صندوق|تبريد|يد|محمولة)|\bمروحة\b|ceiling\s*fan|wall\s*fan|desk\s*fan|\bfan\b)',
     "مروحة تهوية وتبريد", "Cooling Fan",
     "مروحة تهوية عملية بتدفق هواء قوي وهادئ وتصميم متين لتلطيف الأجواء بكفاءة عالية."),

    ("air_conditioner", r'(?:\bتكييف\b|مكيف\s*(?:هواء|سبليت|صحراوي)|air\s*conditioner|air\s*cooler)',
     "جهاز تكييف وتبريد", "Air Conditioner",
     "جهاز تكييف وتبريد عالي الكفاءة لتبريد سريع ومثالي للغرفة مع توزيع متوازن للهواء وتوفير في استهلاك الكهرباء."),

    ("appliance_stand", r'(?:قاعدة\s*(?:متحركة\s*|حمل\s*|تثبيت\s*)?(?:للغسالة|غسالة|ثلاجة|للثلاجة|بوتاجاز|أجهزة)|حامل\s*(?:غسالة|ثلاجة|بوتاجاز)|washing\s*machine\s*(?:stand|base)|appliance\s*(?:roller|stand|base))',
     "قاعدة تثبيت وحمل للأجهزة المنزلية", "Heavy-Duty Appliance Base Stand",
     "قاعدة معدنية متينة وقابلة للتعديل لحمل وتثبيت الغسالة والثلاجة وحمايتها من الرطوبة والاهتزاز وسهولة التحريك والتنظيف."),

    ("dishwasher", r'(?:غسال[ةه]\s*(?:أطباق|اطباق|صحون)|dishwasher)',
     "غسالة أطباق", "Dishwasher",
     "غسالة أطباق عالية الكفاءة ببرامج غسيل وتجفيف متعددة لتنظيف وتعقيم الأواني والأطباق بسهولة وتوفير المياه والكهرباء."),

    ("washing_machine", r'(?:\bغسالة\b|غساله\s*(?:ملابس|فوق|تحميل)|washing\s*machine)',
     "غسالة أوتوماتيك", "Washing Machine",
     "غسالة عالية الكفاءة ببرامج غسيل ذكية متعددة تنظف بعمق مع الحفاظ على الأقمشة وتوفير المياه والكهرباء."),

    ("deep_freezer", r'(?:ديب\s*فريزر|\bفريزر\b|deep\s*free?z+er|\bfree?z+er\b)',
     "ديب فريزر", "Deep Freezer",
     "ديب فريزر بتجميد سريع وتوزيع متساوٍ للبرودة مع سعة تخزين واسعة لحفظ الأطعمة طازجة لفترات طويلة."),

    ("refrigerator", r'(?:\bثلاجة\b|\brefrigerator\b|mini\s*bar)',
     "ثلاجة", "Refrigerator",
     "ثلاجة بتبريد سريع ومتوزع يحفظ الأطعمة طازجة لأطول فترة مع تقسيم داخلي واسع واستهلاك اقتصادي للكهرباء."),

    ("water_dispenser", r'(?:مبرد\s*(?:مياه|ماء|مياة)|كولدير\s*مياه|water\s*dispenser)',
     "مبرد مياه", "Water Dispenser",
     "مبرد مياه عملي بتبريد سريع وحنفيات مريحة وتصميم أنيق يناسب المنزل والمكتب بأداء موفر للطاقة."),

    ("microwave", r'(?:\bميكروويف\b|\bمايكروويف\b|فرن\s*كهربائي|\bmicrowave\b|electric\s*oven)',
     "فرن وميكروويف كهربائي", "Microwave & Electric Oven",
     "ميكروويف وفرن عملي للتسخين والطهي السريع المتساوي مع مستويات طاقة متعددة ولوحة تحكم سهلة الاستخدام."),

    ("air_fryer", r'(?:قلاية\s*(?:هوائية|بدون\s*زيت|كهربائية)|مقلاة\s*(?:ب)?زيت\s*أقل|السهل\s*فراي|اير\s*فراير|إير\s*فراير|air\s*fryer|easy\s*fry)',
     "قلاية هوائية بدون زيت", "Air Fryer",
     "قلاية هوائية صحية لتحضير الأطعمة المقرمشة اللذيذة بأقل نقطة زيت أو بدون زيت مع سلة غير لاصقة سهلة التنظيف."),

    ("stand_mixer", r'(?:\bعجان\b|ستاند\s*مكسر|عجانة|stand\s*mixer)',
     "عجان كهربائي", "Electric Stand Mixer",
     "عجان كهربائي قوي بوعاء واسع وسرعات متعددة لعجن المخبوزات وخفق الكريمة والحلويات بكفاءة وثبات عالي."),

    ("milk_frother", r'(?:رغوة\s*الحليب|خفق\s*(?:اللبن|الحليب)|صنع\s*الرغوة|milk\s*frother)',
     "جهاز خفق الحليب وصنع الرغوة", "Electric Milk Frother",
     "جهاز خفق حليب عملي وسريع يمنحك رغوة كريمية غنية لتحضير الكابتشينو واللاتيه والقهوة المثلجة في ثوانٍ."),

    ("hand_mixer", r'(?:مضرب\s*(?:بيض|يدوي\s*كهربائي)|hand\s*mixer)',
     "مضرب بيض كهربائي", "Electric Hand Mixer",
     "مضرب كهربائي خفيف وقوي بسرعات متعددة لخفق البيض والكريمة وخليط الكيك بسرعة وسهولة."),

    ("hand_blender", r'(?:هاند\s*بلندر|خلاط\s*يدوي|hand\s*blender|immersion\s*blender|stick\s*blender)',
     "هاند بلندر (خلاط يدوي)", "Hand Blender",
     "هاند بلندر يدوي قوي وسريع بملحقات عملية وشفرات ستانلس ستيل لهرس وخلط الشوربة والعصائر والصوصات في ثوانٍ."),

    ("blender", r'(?:\bخلاط\b|\bblender\b)',
     "خلاط كهربائي", "Electric Blender",
     "خلاط كهربائي بمحرك قوي وشفرات ستانلس ستيل حادة لخلط العصائر والسموذي والمكونات الصلبة بنعومة فائقة."),

    ("juicer", r'(?:\bعصارة\b|عصاره\s*(?:فواكه|حمضيات|برتقال)|citrus\s*juicer|\bjuicer\b)',
     "عصارة فواكه وحمضيات كهربائية", "Electric Citrus & Fruit Juicer",
     "عصارة كهربائية عملية تستخلص أقصى كمية من العصير الطازج بسرعة وسهولة مع أجزاء قابلة للفك والتنظيف السريع."),

    ("food_chopper", r'(?:\bمفرمة\b|\bكبة\b|محضر(?:ة)?\s*طعام|قطاعة\s*(?:خضروات|طعام)|\bchopper\b|food\s*processor|meat\s*grinder)',
     "كبة ومفرمة كهربائية", "Electric Food Chopper",
     "كبة ومفرمة قوية بشفرات حادة من الستانلس ستيل لفرم اللحوم وتقطيع الخضروات والمكسرات في ثوانٍ معدودة."),

    ("coffee_maker", r'(?:ماكينة\s*(?:تحضير\s*|صنع\s*)?(?:ال)?(?:قهوة|إسبريسو|اسبريسو|كابتشينو)|صانعة\s*(?:ال)?قهوة|كنكة\s*قهوة\s*كهربائية|coffee\s*(?:maker|machine)|espresso\s*machine|turkish\s*coffee\s*maker)',
     "ماكينة تحضير قهوة", "Coffee & Espresso Machine",
     "ماكينة تحضير قهوة سريعة وعملية تمنحك قهوة غنية المذاق برغوة مثالية وقوام مضبوط بضغطة زر واحدة."),

    ("kettle", r'(?:\bغلاية\b|\bكاتل\b|electric\s*kettle|water\s*kettle|\bkettle\b)',
     "غلاية مياه كهربائية", "Electric Water Kettle",
     "غلاية مياه كهربائية سريعة الغليان بعنصر تسخين ستانلس ستيل آمن وفصل تلقائي عند الغليان وجفاف المياه."),

    ("water_heater", r'(?:سخان\s*(?:مياه\s*)?(?:غاز|كهربائي|كهرباء|فوري|ديجيتال|مركزي|أتوماتيك|اتوماتيك|بدون\s*مدخنة|بمدخنة|تورنيدو|فريش|أوليمبيك|اوليمبيك|اريستون|أريستون|زانوسي)?|gas\s*water\s*heater|electric\s*water\s*heater|instant\s*water\s*heater|tankless\s*water\s*heater|water\s*heater)',
     "سخان مياه", "Water Heater",
     "سخان مياه عملي وآمن بتقنيات تسخين متطورة وموفرة للطاقة مع أنظمة حماية متكاملة لتدفئة فورية ومستقرة للمياه."),

    ("steam_cleaner", r'(?:منظف\s*[\u200b\s]*بخاري?|جهاز\s*تنظيف\s*بالبخار|ممسحة\s*بخار|steam\s*cleaner|steam\s*mop)',
     "جهاز تنظيف بالبخار", "Handheld Steam Cleaner",
     "جهاز تنظيف بالبخار المضغوط عالي الحرارة لإذابة الدهون العنيدة وتعقيم الأسطح والمطابخ والمفروشات بدون كيماويات."),

    ("drying_rack", r'(?:منشر\s*(?:غسيل|ملابس|داخلي|معدني|قابل\s*للطي)?|رف\s*تجفيف(?:\s*ملابس)?|حامل\s*تجفيف\s*(?:ملابس|غسيل)|مجفف\s*ملابس\s*قابل\s*للطي|clothes\s*(?:drying\s*rack|airer|horse)|drying\s*rack|laundry\s*(?:drying\s*)?rack)',
     "منشر وحامل تجفيف ملابس", "Foldable Clothes Drying Rack",
     "منشر وحامل تجفيف ملابس متين وقابل للطي بعدة مستويات يوفر مساحة واسعة لتجفيف الملابس في المنزل والبلكونة بسهولة."),

    ("ironing_board", r'(?:طاولة\s*(?:كي|مكواة|كوي)|ترابيزة\s*(?:مكواة|كي|كوي)|لوح\s*كي|ironing\s*board)',
     "طاولة كي ملابس قابلة للطي", "Foldable Ironing Board",
     "طاولة كي عملية ومبطنة بطبقة مقاومة للحرارة مع أرجل معدنية ثابتة وقابلة للطي لتوفير المساحة وسهولة الاستخدام."),

    ("steam_iron", r'(?:\bمكواة\b|\bكواية\b|مكواة\s*بخار|بخار\s*عمودية\s*للملابس|(?:steam|dry|travel|cordless|clothes|garment)\s*iron\b|garment\s*steamer)',
     "مكواة بخار للملابس", "Steam Iron & Garment Steamer",
     "مكواة بخار قوية تنزلق بسلاسة لإزالة التجاعيد الصعبة بسرعة وأمان على جميع أنواع الأقمشة."),

    ("vacuum", r'(?:\bمكنسة\b|مكنسه\s*كهربائية|vacuum\s*cleaner|robot\s*vacuum)',
     "مكنسة كهربائية", "Vacuum Cleaner",
     "مكنسة كهربائية بقوة شفط عالية لتنظيف السجاد والأرضيات والأركان بعمق مع فلاتر تنقية فعالة للغبار."),

    ("water_filter", r'(?:فلتر\s*مياه|شمعة\s*فلتر|شمعات\s*فلتر|water\s*(?:filter|purifier))',
     "فلتر تنقية مياه", "Water Filter & Cartridges",
     "فلتر مياه عالي الكفاءة لتنقية مياه الشرب من الشوائب والكلور والروائح والحصول على مياه نقية وصحية."),

    ("dinnerware", r'(?:طقم\s*(?:عشاء|أطباق|اطباق|سفرة|أدوات\s*مائدة|مائدة|أكواب|اكواب|كاسات|فناجين)|dinnerware\s*set|tableware\s*set|melamine\s*.*?\bset\b)',
     "طقم أطباق وأدوات مائدة", "Dinnerware & Tableware Set",
     "طقم أطباق وأدوات مائدة أنيق بخامات متينة وتصميم راقٍ يناسب التقديم اليومي والعزومات."),

    ("cookware", r'(?:طقم\s*(?:أواني|اواني|حلل|طهي|توزيع)|مقلاة|طاسة\s*قلي|حلة\s*(?:ضغط|طهي)|قدر\s*طهي|طباخ\s*ضغط|سلة\s*مقلاة|صينية\s*فرن|\bcookware\b|frying\s*pan|pressure\s*cooker|\bsaucepan\b)',
     "أواني ومقلاة طهي", "Cookware Pots & Pans",
     "أواني طهي متينة بتوزيع حراري متساوٍ وطبقة عالية الجودة مقاومة للالتصاق لطهي صحي وتنظيف سهل."),

    ("shaver_blade", r'(?:شفر(?:ة|ات)\s*(?:حلاقة|ون\s*بليد|بديلة)|ماكينة\s*حلاقة\s*(?:يدوية|فينوس|جيليت|دوركو)|oneblade|replacement\s*blade|razor\s*blades|\brazors?\b)',
     "شفرات وماكينة حلاقة", "Razor & Replacement Blades",
     "شفرات حلاقة حادة ولطيفة على البشرة تمنحك حلاقة ناعمة ودقيقة بدون تهيج مع عمر استخدام طويل."),

    ("shaver", r'(?:ماكينة\s*(?:حلاقة|تشذيب|إزالة\s*الشعر|قص\s*الشعر)|hair\s*(?:clipper|trimmer)|beard\s*trimmer|electric\s*shaver|\bshaver\b|\bclipper\b|\btrimmer\b)',
     "ماكينة حلاقة وتشذيب كهربائية", "Electric Hair Clipper & Shaver",
     "ماكينة حلاقة وتشذيب دقيقة بشفرات حادة آمنة على البشرة وبطارية قابلة للشحن لتحديد وحلاقة سهلة في أي وقت."),

    ("hair_dryer", r'(?:مجفف\s*شعر|\bسشوار\b|\bاستشوار\b|hair\s*dryer|blow\s*dryer)',
     "مجفف شعر (سشوار)", "Hair Dryer",
     "مجفف شعر احترافي بقوة هواء عالية وإعدادات حرارة متعددة لتجفيف وتصفيف سريع مع حماية الشعر من الهيشان والتلف."),

    ("hair_styler", r'(?:مكواة\s*شعر|بيبي\s*ليس|فرشاة\s*(?:شعر\s*)?(?:حرارية|airwrapper|أير\s*رابر)|airwrapper|بخاخ\s*بخار\s*نانو.*?\bشعر\b|hair\s*(?:straightener|curler|styler))',
     "مكواة ومصفف شعر", "Hair Straightener & Styler",
     "جهاز تصفيف وفرد شعر احترافي بتوزيع حراري متوازن يمنح الشعر نعومة ولمعاناً طبيعياً مع حماية من التلف."),

    ("scale", r'(?:\bميزان\b|bathroom\s*scale|kitchen\s*scale|smart\s*scale|body\s*(?:fat\s*)?scale)',
     "ميزان رقمي", "Digital Smart Scale",
     "ميزان رقمي عالي الدقة بشاشة واضحة وحساسات قياس دقيقة وتصميم متين وأنيق للاستخدام اليومي."),

    ("blood_pressure", r'(?:قياس\s*ضغط\s*الدم|جهاز\s*(?:ضغط|قياس\s*السكر|نبض|استنشاق|نيبولايزر)|blood\s*pressure|glucometer|nebulizer|oximeter)',
     "جهاز طبي منزلي", "Home Medical Monitor",
     "جهاز قياس طبي دقيق وسهل الاستخدام في المنزل بشاشة رقمية واضحة لمتابعة المؤشرات الصحية باطمئنان."),

    ("lantern", r'(?:\bفانوس\b|\bكشاف\b|مصباح\s*(?:طوارئ|يدوي|تخييم|رحلات|قابل\s*لإعادة\s*الشحن)|\blantern\b|\bflashlight\b|camping\s*light)',
     "كشاف وفانوس إضاءة LED", "Rechargeable LED Lantern & Flashlight",
     "كشاف وفانوس إضاءة LED قوي ببطارية قابلة لإعادة الشحن وإضاءة ساطعة موفرة للطاقة للطوارئ والرحلات والمنزل."),

    ("tools", r'(?:طقم\s*(?:مفكات|عدد|أدوات|مفاتيح|دريل)|مفك\s*(?:كهربائي|براغي)|\bشنيور\b|\bمثقاب\b|\bدريل\b|\bحفر\b|\bصاروخ\b|\bكماش[ةه]\b|\bزرادية\b|\bبنز\b|قاطع\s*(?:أسلاك|اسلاك|كابلات)|قطاعة\s*(?:أسلاك|اسلاك)|تعرية\s*(?:الأسلاك|الاسلاك)|شفرات\s*قطع|مفتاح\s*(?:ربط|إنجليزي|فرنساوي)|منظف\s*(?:إلكترونيات|الكترونيات)|رافعة\s*هيدروليكي|خرطوم\s*تمدد|ماجيك\s*هوز|screwdriver|power\s*drill|drill\s*kit|impact\s*drill|tool\s*set|hydraulic\s*jack|\bpliers\b|wire\s*(?:cutter|stripper)|cutting\s*blades|\bwrench\b|contact\s*cleaner)',
     "عدد وأدوات صيانة", "Hardware Tools & Equipment",
     "أدوات ومعدات صيانة عالية الصلابة والاعتمادية مصممة لإنجاز أعمال التركيب والصيانة المنزلية والإلكترونية بسهولة."),

    ("safe_box", r'(?:\bخزنة\b|خزنه\s*(?:رقمية|حديدية|مصفحة)|safe\s*box|digital\s*safe|security\s*safe)',
     "خزنة رقمية مصفحة", "Digital Security Safe Box",
     "خزنة أمان فولاذية متينة بقفل رقمي ذكي ومفاتيح طوارئ لحفظ الأموال والمستندات والمقتنيات الثمينة بأمان تام."),

    ("calculator", r'(?:آلة\s*حاسبة|الة\s*حاسبة|scientific\s*calculator|\bcalculator\b)',
     "آلة حاسبة علمية", "Scientific Calculator",
     "آلة حاسبة علمية أصلية بشاشة واضحة ووظائف حسابية وهندسية متكاملة مثالية لطلاب المدارس والجامعات والمحاسبين."),

    ("stationery", r'(?:قلم\s*(?:حبر|جاف|رصاص|تحديد|ماركر|سبورة|ملون|جل)|أقلام\s*(?:حبر|جاف|رصاص|تلوين|تحديد|ماركر|جل)|علبة\s*أقلام|دفتر\s*(?:ملاحظات|سلك|محاضرات)|كشكول|كراسة|ورق\s*تصوير\s*a4|أدوات\s*مكتبية|دباسة\s*ورق|ballpoint\s*pens?|\bpens?\s*(?:pack|box|set)\b|gel\s*pens?|highlighters?|permanent\s*markers?|pencil\s*(?:case|set)|notebook\s*a[45]|a4\s*copy\s*paper|\bstationery\b)',
     "أقلام وأدوات مكتبية ومدرسية", "Pens & Office Stationery",
     "أقلام وأدوات مكتبية عالية الجودة بخط انسيابي واضح وتصميم مريح للكتابة اليومية في الدراسة والعمل."),

    ("books", r'(?:(?<!فيليب\s)\bكتاب\b(?!\s*فيليب)|\bرواية\b|مجموعة\s*قصصية|قصص\s*أطفال|موسوعة|\bpaperback\b|\bhardcover\b)',
     "كتاب وقراءة", "Book",
     "كتاب مميز بطباعة واضحة ومحتوى ثري ومفيد للقراءة والمعرفة."),

    ("storage_organizer", r'(?:منظم\s*(?:أدراج|ادراج|مكتب|مكياج|ملابس|أحذية|احذية|خزانة|دولاب|مطبخ|ثلاجة|حمام|سيارة|أسلاك|كابلات|متعدد)|اورجانيزر|أورجانيزر|صندوق\s*(?:تخزين|تنظيم)|سلة\s*(?:تخزين|غسيل|ملابس|مهملات|قمامة)|علاقة\s*(?:ملابس|مفاتيح|حائط)|شماعة\s*ملابس|حامل\s*(?:أحذية|مناديل|تنظيم|توابل|أطباق)|رف\s*(?:تخزين|تنظيم|حمام|مطبخ|أحذية)|storage\s*(?:box|basket|organizer|rack|bin)|drawer\s*organizer|desk\s*organizer|laundry\s*basket|shoe\s*rack|trash\s*(?:can|bin))',
     "منظم ووحدة تخزين وترتيب", "Home & Desk Storage Organizer",
     "وحدة تنظيم وتخزين عملية ومتينة تساعدك على ترتيب الأغراض واستغلال المساحات في المنزل والمكتب بشكل أنيق."),

    ("baby_chair", r'(?:كرسي\s*(?:مرتفع\s*|طعام\s*|سيارة\s*)?للأطفال|عربة\s*أطفال|مشاية\s*أطفال|سرير\s*أطفال|high\s*chair|baby\s*(?:stroller|walker|car\s*seat))',
     "كرسي ومستلزمات أطفال", "Baby High Chair & Gear",
     "كرسي أطفال مريح وآمن بخامات متينة سهلة التنظيف وأحزمة تثبيت لحماية الطفل وراحته أثناء الطعام والجلوس."),

    ("cushion_chair", r'(?:مسند\s*(?:ظهر|الظهر|طبي)|وسادة\s*(?:ظهر|مقعد|جلوس|طبية)|مخدة\s*طبية|back\s*support\s*cushion|seat\s*cushion|lumbar\s*support)',
     "وسادة ومسند ظهر طبي", "Orthopedic Back & Seat Cushion",
     "وسادة ومقعد دعم طبي مصمم لتخفيف الضغط عن أسفل الظهر والعمود الفقري، مثالي لكرسي المكتب والسيارة والمنزل."),

    ("bedding", r'(?:كيس\s*وساد[ةه]|ملاية\s*سرير|طقم\s*(?:ملايات|سرير)|لحاف|\bمفرش\b|\bبطانية\b|\bفوطة\b|\bبشكير\b|pillowcase|bed\s*sheet|comforter|blanket)',
     "مفروشات ومنسوجات منزلية", "Home Bedding & Pillowcase",
     "مفروشات منزلية بخامات ناعمة عالية الجودة ومريحة للبشرة تمنحك نوماً هادئاً ومظهراً أنيقاً لغرفة النوم."),

    ("weights_fitness", r'(?:طقم\s*أوزان|رفع\s*الأثقال|\bدامبل\b|\bدمبل\b|مشاية\s*(?:رياضية|كهربائية)|جهاز\s*مشي|حبل\s*قفز|أثقال|dumbbell|barbell|walking\s*pad|treadmill)',
     "أدوات اللياقة والأوزان الرياضية", "Fitness Weights & Gym Equipment",
     "معدات لياقة وتدريب منزلي متينة وقابلة للتعديل لبناء القوة البدنية وممارسة التمارين الرياضية اليومية بكفاءة."),

    ("shoes", r'(?:\bحذاء\b|\bأحذية\b|\bاحذية\b|\bكوتشي\b|\bصندل\b|\bصنادل\b|\bشبشب\b|\bsneakers\b|\bshoes\b|\bsandals\b|running\s*shoes)',
     "حذاء مريح", "Sneakers & Footwear",
     "حذاء أنيق ومريح بنعل مرن يمتص الصدمات وخامات خفيفة تسمح بتهوية القدم لراحة مثالية في المشي والاستخدام اليومي."),

    ("clothing", r'(?:\bتيشيرت\b|\bقميص\b|\bبنطلون\b|\bبوكسر\b|\bجاكيت\b|\bترنج\b|\bسوت\b|\bفستان\b|\bبيجام[ةه]\b|\bشورت\b|\bجوارب\b|\bشراب\b|\bبلوز[ةه]\b|\bسويت\s*شيرت\b|\bهودي\b|\bباديهات?\b|\bفانلة\b|\bحمالات\b|طقم\s*(?:قصة|بوكسر|داخلي)|(?<!تجفيف\s)(?<!منشر\s)(?<!سلة\s)(?<!منظم\s)(?<!علاقة\s)(?<!شماعة\s)طقم\s*ملابس|t-?shirt|tank\s*(?:base\s*layer\s*)?top|base\s*layer\s*top|round\s*neck.*?\btop\b|\bundershirt\b|\bsweatshirt\b|\bpullover\b|\bcardigan\b|\bshirt\b|\bblouse\b|\btrousers\b|\bpants\b|\bjeans\b|\bshorts\b|\bskirt\b|\bdress\b|\bleggings\b|\bunderwear\b|hoodie|jacket|boxer\s*briefs|pajama\s*set)',
     "ملابس وأزياء", "Apparel & Clothing",
     "ملابس بخامات قطنية ناعمة ومريحة وقصة عملية متقنة تحافظ على رونقها وألوانها مع الغسيل والاستخدام اليومي."),

    ("sanitary_pads", r'(?:فوط\s*(?:صحية|صحيه|نسائية|نسائيه|يومية|يوميه|ليلية|ليليه|قطنية)|فوطة\s*صحية|غسول\s*(?:نسائي|حميمي|للمنطقة\s*الحساسة)|مناديل\s*حميمية|أولويز|اولويز|كوتكس|سوفي\s*فوط|برايفت\s*فوط|كاري\s*فري|sanitary\s*(?:pads?|napkins?)|panty\s*liners?|feminine\s*(?:wash|wipes|care)|intimate\s*wash|\bkotex\b|\bcarefree\b)',
     "فوط صحية وعناية نسائية", "Sanitary Pads & Feminine Care",
     "حماية مريحة وناعمة على البشرة بقدرة امتصاص عالية وثبات ممتاز للراحة والثقة طوال اليوم."),

    ("body_splash", r'(?:(?:بودي|بادي|بادى)\s*(?:سبلاش|ميست|لوشن\s*معطر)|معطر\s*(?:جسم|للجسم|شعر|للشعر)|هير\s*ميست|مخمرية|body\s*(?:splash|mist)|hair\s*mist|fragrance\s*mist)',
     "بودي سبلاش ومعطر جسم", "Body Splash & Fragrance Mist",
     "بودي سبلاش منعش برائحة أنثوية جذابة تدوم طويلاً ويمنحك إحساساً بالانتعاش والنعومة طوال اليوم."),

    ("perfume", r'(?:(?<!ب)\bعطر\b|\bبرفان\b|\bبرفيوم\b|أو\s*دو\s*بارفان|او\s*دو\s*بارفان|بخاخ\s*(?:للجسم|بودي)|eau\s*de\s*(?:parfum|toilette)|\bperfume\b|\bparfum\b|body\s*spray)',
     "عطر وبخاخ للجسم", "Perfume & Body Fragrance",
     "عطر وبخاخ منعش برائحة جذابة وثبات مميز يمنحك انتعاشاً وثقة طوال اليوم."),

    ("oral_care", r'(?:معجون\s*أسنان|فرشاة\s*أسنان|غسول\s*فم|خيط\s*أسنان|toothpaste|toothbrush|mouthwash)',
     "عناية بالأسنان والفم", "Toothpaste & Oral Care",
     "منتج عناية يومية بالفم والأسنان لتنظيف فعال وحماية اللثة والأسنان مع نفس منعش يدوم طويلاً."),

    ("hair_care", r'(?:\bشامبو\b|\bبلسم\b|حمام\s*(?:كريم|زيت)|ماسك\s*(?:ال)?(?:شعر|للشعر)|زيت\s*(?:ال)?(?:شعر|للشعر)|سيروم\s*(?:ال)?(?:شعر|للشعر)|سيرم\s*(?:ال)?(?:شعر|للشعر)|كريم\s*(?:ال)?(?:شعر|للشعر|تصفيف)|ليف\s*(?:ان|إن)|فوليك\s*بوستر|(?:امبولات|أمبولات|تونيك|لوشن|بخاخ)\s*(?:ال)?(?:شعر|للشعر)|\bshampoo\b|\bconditioner\b|leave[\s\-]*in|follicle\s*booster|hair\s*(?:mask|serum|oil|cream|lotion|tonic|treatment|booster))',
     "شامبو وعناية بالشعر", "Hair Care Shampoo & Treatment",
     "تركيبة مغذية للعناية بالشعر وتنظيف فروة الرأس بلطف لتقوية الشعر ومنحه نعومة ولمعاناً صحياً."),

    ("skin_care", r'(?:غسول\s*(?:وجه|للوجه|بشرة|للبشرة|تفتيح|لليدين|يدين|يد|جسم|للجسم)|\bغسول\b(?!\s*(?:فم|نسائي|حميمي|أطباق|صحون|سيارات))|صابون\s*(?:لليدين|يدين|يد|سائل|استحمام|وجه|طبي|مرطب|تفتيح|أفريقي)|رغوة\s*(?:استحمام|للوجه|تنظيف)|جل\s*(?:هيدرو|مرطب|تفتيح|صبار|ألوفيرا|الوفيرا|للبشرة|للوجه)|لتنظيف\s*الوجه|(?<!حمام\s)\bكريم\b(?!\s*(?:شعر|للشعر|تصفيف|أساس|اساس|حلاقة|شانتيه|شانتية|كراميل|لباني|طبخ|طهي))|تحت\s*العين|حول\s*العين|للهالات|الهالات\s*السوداء|\bمرطب\b(?!\s*جو)|لوشن\s*(?:مرطب|للجسم|تفتيح)?|(?:بودي|بادي|بدي|بدى)\s*(?:ميلك|لوشن|بتر)|واقي\s*(?:ال)?شمس|صن\s*(?:بلوك|سكرين)|(?:\bسيروم\b|\bسيرم\b)(?!\s*(?:شعر|للشعر|رموش))|\bتونر\b|جل\s*استحمام|شاور\s*جل|ماء\s*ميسيلار|مرطب\s*شفاه|رول\s*(?:أون|اون)|ديودرانت|مزيل\s*(?:ال)?عرق|سبراي\s*مزيل|مقشر\s*(?:للوجه|للجسم|بشرة)|زبدة\s*(?:الشيا|شيا|الكاكاو|الجسم)|hand\s*wash|liquid\s*(?:hand\s*)?soap|shower\s*(?:gel|foam)|bath\s*foam|cleanser|face\s*wash|moisturizer|sunscreen|sun\s*block|body\s*(?:wash|milk|lotion|butter|scrub)|micellar\s*water|\bserum\b|\btoner\b|eye\s*(?:cream|gel|contour|patch)|under[\s\-]*eye|dark\s*circles|whitening|lightening|roll[\s\-]*on|\bdeodorant\b|shea\s*butter)',
     "عناية بالبشرة والجسم", "Skincare & Hand/Body Wash",
     "منتج عناية لطيف وفعال ينظف ويرطب البشرة بعمق ليمنحها نضارة ونعومة وحماية يومية متكاملة."),

    ("wet_wipes", r'(?:مناديل\s*مبللة(?:\s*للأطفال)?|\bوايبس\b|baby\s*wipes|wet\s*wipes)',
     "مناديل مبللة للعناية", "Baby & Skincare Wet Wipes",
     "مناديل مبللة ناعمة ولطيفة على البشرة بتركيبة مرطبة وآمنة لتنظيف وانتعاش فوري في أي وقت."),

    ("diapers", r'(?:\bحفاضات\b|\bحفاضة\b|بامبرز\s*أطفال|\bdiapers\b)',
     "حفاضات أطفال", "Baby Diapers Pack",
     "حفاضات أطفال فائقة الامتصاص بطبقة ناعمة لطيفة على بشرة الطفل وحواجز مانعة للتسرب لراحة وجفاف طوال اليوم."),

    ("tissues", r'(?:\bمناديل\b|\bمنديل\b|ورق\s*(?:تواليت|مطبخ|حمام)|بكرة\s*مناديل|رول\s*مطبخ|facial\s*tissues|toilet\s*paper|kitchen\s*(?:towel|rolls))',
     "مناديل ورقية", "Facial Tissues & Paper Rolls",
     "مناديل ورقية ناعمة وعالية الامتصاص بعدة طبقات متينة وموفرة للاستخدام اليومي في المنزل والمطبخ."),

    ("detergent", r'(?:مسحوق\s*(?:ال)?غسيل|منظف\s*(?:ال)?(?:غسيل|اوتوماتيك|أوتوماتيك|أطباق|صحون|أرضيات|حمامات|زجاج|مراحيض|متعدد\s*الأغراض|أسطح)|جل\s*(?:منظف|غسيل|الغسيل)|سائل\s*(?:تنظيف|غسيل|الغسيل|أطباق|الأطباق|صحون)|كبسولات\s*(?:ال)?غسيل|أقراص\s*غسالة|معقم\s*ومطهر|مطهر\s*(?:أرضيات|أسطح|ومنظف)|مبيض\s*ملابس|منعم\s*(?:ال)?أقمشة|مزيل\s*(?:ال)?بقع|معطر\s*جو|عبوة\s*إعادة\s*تعبئة|مبيد\s*حشرات|laundry\s*detergent|washing\s*powder|dishwashing|dishwasher\s*(?:tablets|pods|gel|salt)|all[\s\-]*purpose\s*cleaner|surface\s*cleaner|disinfectant|fabric\s*softener|air\s*freshener|stain\s*remover)',
     "منظفات وعناية منزلية", "Home Cleaning & Laundry Detergent",
     "تركيبة تنظيف قوية وفعالة تزيل البقع والدهون الصعبة بسهولة وتترك رائحة منعشة ونظافة فائقة."),

    ("supplements", r'(?:واي\s*بروتين|\bبروتين\b|مكمل\s*(?:غذائي|مركز)|أوميجا\s*3|اوميجا\s*3|زيت\s*السمك|\bفيتامين\b|فيتامينات|\bكولاجين\b|\bكرياتين\b|whey\s*protein|mass\s*gainer|omega[\s\-]*3|fish\s*oil|multivitamin)',
     "مكمل غذائي وفيتامينات", "Nutritional Supplement & Vitamins",
     "مكمل غذائي عالي الجودة بتركيبة مركزة لدعم الطاقة والنشاط البدني والاحتياجات الغذائية اليومية."),

    ("tea_drink", r'(?:\bشاي\b|أكياس\s*شاي|فتلة\s*شاي|ينسون|بابونج|نعناع\s*طبيعي|كركديه|أعشاب\s*طبيعية|black\s*tea|green\s*tea|tea\s*bags|herbal\s*(?:tea|infusion)|\btea\b\s*\d+\s*(?:g|gm|bags))',
     "شاي ومشروبات طبيعية", "Tea & Herbal Infusion",
     "شاي ومشروبات طبيعية مختارة بعناية بمذاق أصيل ونكهة غنية ومنعشة في كل كوب."),

    ("coffee_drink", r'(?:قهوة\s*(?:فورية|سريعة\s*التحضير|تركية|عربي|مطحونة|من\s+\w+|بحبيبات|اسبريسو\s*مطحونة)|برطمان\s*قهوة|كبسولات\s*(?:قهوة|نسبرسو)|مبيض\s*قهوة|كوفي[\s\-]*ميت|نسكافيه\s*(?:جولد|كلاسيك|3\s*في\s*1)|instant\s*coffee|ground\s*coffee|coffee\s*beans|coffee\s*capsules)',
     "قهوة ومشروبات", "Coffee & Beverages",
     "قهوة ومشروبات بمذاق غني ورائحة محمصة مميزة تمنحك كوباً متوازناً ومنعشاً في كل صباح."),

    ("grocery", r'(?:زيت\s*(?:دوار\s*الشمس|عباد\s*الشمس|ذرة|زيتون|طهي|قلي|مخلوط|جوز\s*الهند)|\bسمن\b|\bزبدة\b|كريمة\s*فول\s*سوداني|زبدة\s*فول\s*سوداني|دقيق\s*(?:أبيض|ابيض|فاخر|قمح|ذرة|شوفان|مخبوزات|كيك|الضحى|السنبلة|كيلو|\d+\s*كجم)|\bأرز\b|\bارز\b|\bمكرونة\b|\bمكرونه\b|\bعسل\b|\bمربى\b|\bشوكولاتة\b|\bشيكولاتة\b|\bبسكويت\b|\bكيك\b|\bكعك\b|\bبراوني\b|\bمولتو\b|\bكرواسون\b|\bباتيه\b|\bويفر\b|\bشيبسي\b|\bشيبس\b|مقرمشات|\bسناكس\b|\bتونة\b|\bصلصة\b|\bمكسرات\b|\bتوابل\b|\bبهارات\b|بذور\s*خردل|sunflower\s*oil|cooking\s*oil|olive\s*oil|peanut\s*butter|\bseasoning\b|\bspices\b|\bbrownie\b|\bcake\b|\bcroissant\b|\bwafer\b|\bbiscuit\b|\bcookies\b|\bchocolate\b|\bchips\b|\bsnacks\b)',
     "منتجات غذائية وسوبرماركت", "Grocery & Food Essentials",
     "منتج غذائي عالي الجودة بمكونات مختارة بعناية ومذاق رائع للاستخدام اليومي."),

    ("auto_care", r'(?:ماء\s*مساحات|زيت\s*محرك|ملمع\s*(?:تابلوه|إطارات)|منفاخ\s*إطارات|مساحات\s*زجاج|شامبو\s*سيارات|motor\s*oil|windshield\s*washer)',
     "عناية ومستلزمات سيارات", "Car Care & Automotive",
     "منتج عملي للعناية بالسيارة والحفاظ على كفاءة التشغيل والنظافة بأداء موثوق."),

    ("sandwich_maker", r'(?:صانعة?\s*(?:ساندوتش(?:ات)?|ساندويتش(?:ات)?|وافل)|محضرة\s*الوجبات\s*الخفيفة.*?ساندو[ي]?تش|\bتوستر\b|محمصة\s*خبز|شواية\s*كهربائية|جريل\s*كهربائي|sandwich\s*(?:maker|grill)|waffle\s*maker|\btoaster\b|contact\s*grill|health\s*grill)',
     "صانعة ساندوتشات وشواية كهربائية", "Sandwich Maker & Electric Grill",
     "صانعة ساندوتشات وشواية كهربائية بألواح غير لاصقة سهلة التنظيف وتسخين سريع متساوٍ لتحضير أشهى الساندوتشات والمشويات."),

    ("electric_stove", r'(?:طبق\s*تسخين|مسطح\s*(?:كهربائي|بلت|غاز|سيراميك)|\bبوتاجاز\b|شعلة\s*كهربائية|عين\s*كهربائية|ceramic\s*heating\s*plate|hot\s*plate|electric\s*(?:cooktop|stove|burner))',
     "مسطح وسخان طهي كهربائي", "Electric Hot Plate & Cooktop",
     "مسطح وسخان طهي عملي بتسخين سريع وتحكم مريح في درجات الحرارة لطهي وتسخين الطعام بكفاءة وأمان."),

    ("scooter_hoverboard", r'(?:هوفر\s*بورد|سكوتر\s*(?:كهربائي|ذكي|توازن|ركلة|أطفال)|\bhoverboard\b|self[\s\-]*balancing\s*scooter|electric\s*scooter|kick\s*scooter)',
     "سكوتر وهوفر بورد ذكي", "Smart Hoverboard & Scooter",
     "سكوتر وهوفر بورد عصري بتوازن ذكي وحركة سلسة وهيكل متين يمنح تجربة قيادة ممتعة وآمنة."),

    ("batteries", r'(?:بطاري[ةه]\s*(?:ليثيوم|قلوية|قلم|ألكالاين|الكالاين|عملة)|\bبطاريات\s*(?:قلم|ليثيوم|قلوية|ألكالاين|قابلة\s*للشحن)\b|\bcr20(?:32|25|16)\b|\b(?:aa|aaa)\s*batter|lithium\s*(?:coin\s*)?battery|alkaline\s*batter)',
     "بطاريات طاقة", "Alkaline & Lithium Batteries",
     "بطاريات طاقة أصلية طويلة العمر بتفريغ مستقر وآمن لتشغيل الريموت والساعات والأجهزة الإلكترونية بكفاءة."),

    ("home_decor", r'(?:لوح[ةه]\s*(?:فنية|حائط|جدارية|كانفاس|مطبوعة)|لوحات\s*(?:فنية|حائط|جدارية)|تابلوه|بوهو\s*مرسومة|ديكور\s*(?:منزلي|حائط)|wall\s*art|printed\s*canvas|home\s*gallery\s*set)',
     "لوحات وديكور منزلي", "Wall Art & Home Decor",
     "لوحات وديكور جداري أنيق بطباعة عالية الوضوح وألوان جذابة تضيف لمسة فنية راقية لغرف المعيشة والمكاتب."),

    ("makeup", r'(?:\bروج\b|أحمر\s*(?:شفاه|خدود)|احمر\s*(?:شفاه|خدود)|ملمع\s*شفاه|ليب\s*(?:جلوس|بالم|ستيك|لاينر|أويل|اويل)|تنت\s*(?:شفاه|خدود|للبشرة)?|\bتنت\b|ماسكارا|ماسكرا|مسكرة|كريم\s*أساس|فاونديشن|كونسيلر|آيلاينر|ايلاينر|بلاشر|برونزر|هايلايتر|كونتور|بودرة\s*(?:وجه|تثبيت|مضغوطة)|لوس\s*باودر|كومباكت\s*باودر|برايمر|آيشادو|ايشادو|ظلال\s*عيون|باليت\s*(?:مكياج|آيشادو|ايشادو|عيون|كونتور|بلاشر)|مثبت\s*مكياج|سيتنج\s*سبراي|قلم\s*(?:حواجب|كحل|تحديد\s*شفاه)|محدد\s*(?:شفاه|عيون|حواجب)|جل\s*حواجب|رموش\s*صناعية|سيروم\s*رموش|للرموش|مكياج|ميكب|طلاء\s*أظافر|مانيكير|فرش\s*مكياج|بيوتي\s*بلندر|إسفنجة\s*مكياج|lipstick|lip\s*(?:gloss|balm|tint|oil|liner|stick)|cheek\s*tint|mascara|foundation|concealer|eyeliner|blush(?:er)?|bronzer|highlighter|contour|eyeshadow|palette|setting\s*(?:powder|spray)|primer|brow\s*(?:gel|pencil)|lash\s*serum|nail\s*polish|makeup\s*(?:brush|sponge)|\bmakeup\b)',
     "مستحضرات تجميل ومكياج", "Makeup & Cosmetics",
     "مستحضر تجميل بتركيبة ناعمة وثبات مميز يمنحك إطلالة جذابة وطبيعية طوال اليوم."),

    ("women_accessories", r'(?:حقيب[ةه]\s*(?:يد|كتف|كروس|حريمي|نسائي|سهرة|مكياج)|شنط[ةه]\s*(?:يد|كتف|كروس|حريمي|نسائي|بناتي|مكياج)|محفظ[ةه]\s*(?:نسائية|حريمي|بناتي)|أقراط|حلق\s*(?:أذن|حريمي|نسائي|بناتي|ذهب|فضة|ستانلس)|سلسل[ةه]\s*(?:رقبة|حريمي|نسائي|بناتي|ستانلس|فضة)|انسيال|أسور[ةه]\s*(?:حريمي|نسائي|بناتي|يد)|سوار\s*(?:حريمي|نسائي|بناتي|يد)|خاتم\s*(?:حريمي|نسائي|بناتي|فضة)|توك\s*شعر|مشابك\s*شعر|بندانا|سكارف|طرح[ةه]|إيشارب|ايشارب|نظارة\s*شمس\s*(?:حريمي|نسائي|بناتي)|ساعة\s*(?:يد\s*)?(?:حريمي|نسائي|بناتي)|handbag|tote\s*bag|crossbody\s*bag|shoulder\s*bag|makeup\s*bag|women(?:\'?s)?\s*(?:bag|wallet|watch|sunglasses|jewelry)|earrings|necklace|bracelet|anklet|hair\s*(?:clips?|claw|accessories|scrunchies?))',
     "إكسسوارات وشنط حريمي", "Women's Bags & Accessories",
     "قطعة إكسسوار حريمي أنيقة بتصميم عصري وخامات عالية الجودة تكمل إطلالتك اليومية بكل شياكة."),

    ("mop_cleaning_tool", r'(?:طقم\s*(?:دلو\s*و)?ممسحة|ممسحة\s*(?:دوارة|أرضيات|مايكروفايبر)|جردل\s*وممسحة|مساحة\s*أرضيات|floor\s*mop|spin\s*mop|mop\s*bucket)',
     "طقم ممسحة وتنظيف أرضيات", "Spin Floor Mop & Bucket Set",
     "طقم ممسحة أرضيات عملي برأس مايكروفايبر فائق الامتصاص وعصر مريح لتنظيف جميع الأسطح بسهولة وسرعة."),
]

CATEGORY_BY_KEY = {row[0]: row for row in SMART_CATEGORIES}

# ---------------------------------------------------------------------------
# سجل الفئات الذكية المكتشفة ديناميكياً (Autonomous Open-World Dynamic Categories)
# يتعلم البوت تلقائياً أي منتج جديد في المتجر ويحفظه ذاتياً في dynamic_categories.json
# ---------------------------------------------------------------------------
_DYNAMIC_CATEGORIES_FILE = os.path.join(os.path.dirname(__file__), "dynamic_categories.json")
_DYNAMIC_CATEGORIES = {}
_dynamic_lock = threading.Lock()

def _load_dynamic_categories():
    global _DYNAMIC_CATEGORIES
    if os.path.exists(_DYNAMIC_CATEGORIES_FILE):
        try:
            with open(_DYNAMIC_CATEGORIES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    for k, row in data.items():
                        _DYNAMIC_CATEGORIES[k] = row
                        if k not in CATEGORY_BY_KEY:
                            pat = row.get("regex") or rf'\b{re.escape(row.get("cat_ar", ""))}\b'
                            CATEGORY_BY_KEY[k] = (
                                k,
                                pat,
                                row.get("cat_ar", ""),
                                row.get("cat_en", ""),
                                row.get("desc", ""),
                            )
        except Exception as e:
            print(f"ℹ️ Could not load dynamic categories: {e}")

_load_dynamic_categories()

def register_dynamic_category(cat_key, cat_ar, cat_en, desc=None, regex=None):
    """يسجل فئة ذكية جديدة تم اكتشافها تلقائياً ويحفظها في dynamic_categories.json."""
    with _dynamic_lock:
        if not cat_key or not cat_ar:
            return
        pat = regex or rf'\b(?:{re.escape(cat_ar)}|{re.escape(cat_en)})\b'
        row = {
            "cat_key": cat_key,
            "regex": pat,
            "cat_ar": cat_ar,
            "cat_en": cat_en,
            "desc": desc or f"{cat_ar} عالي الجودة والعملية بتصميم متين وأداء موثوق ومواصفات متميزة.",
            "learned_at": time.time(),
        }
        _DYNAMIC_CATEGORIES[cat_key] = row
        CATEGORY_BY_KEY[cat_key] = (cat_key, pat, cat_ar, cat_en, row["desc"])
        try:
            with open(_DYNAMIC_CATEGORIES_FILE, "w", encoding="utf-8") as f:
                json.dump(_DYNAMIC_CATEGORIES, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

_VISION_SUPPORT_KEYWORDS = {
    "kettle": r'غلاية|كوليكشن|kettle|boiler',
    "stand_fan": r'مروحة|fan\b|cooling',
    "pc_cooler": r'مروحة\s*تبريد|كولر|تبريد\s*مائي|cooler|heatsink',
    "tv_stick": r'ستيك|تي\s*في|بث|stick|streaming|media\s*player',
    "smart_tv": r'تلفزيون|شاشة|تلفاز|tv\b|smart\s*tv|television',
    "security_camera": r'كاميرا\s*(?:أمان|مراقبة|واي\s*فاي)|security\s*camera|surveillance|ip\s*camera',
    "charging_cable": r'كابل|سلك|وصلة|cable\b|cord\b',
    "wall_charger": r'شاحن\s*(?:حائط|سريع|جداري)|رأس\s*شاحن|wall\s*charger|mains\s*charger|power\s*adapter',
    "power_bank": r'باور\s*بانك|شاحن\s*متنقل|بطارية\s*(?:خارجية|محمولة)|power\s*bank|battery\s*pack|portable\s*battery|mah\b',
    "storage_drive": r'هارد|ssd|hdd|فلاشة|ميموري|solid\s*state|hard\s*drive|flash\s*drive|storage',
    "water_heater": r'سخان|heater\b|geyser\b',
    "power_strip": r'مشترك|توصيلة|power\s*strip|extension\s*cord',
    "usb_hub": r'هاب|يو\s*اس\s*بي\s*هاب|محطة\s*إرساء|usb\s*hub|docking',
    "stand_holder": r'حامل|ستاند|قاعدة\s*تثبيت|holder|stand|mount',
    "stand_mixer": r'عجان|ستاند\s*مكسر|stand\s*mixer',
    "blender": r'خلاط|بلندر|blender',
    "food_chopper": r'كبة|مفرمة|chopper|food\s*processor',
    "air_fryer": r'قلاية|اير\s*فراير|air\s*fryer',
    "microwave": r'مايكروويف|ميكروويف|فرن|microwave|toaster\s*oven',
    "coffee_maker": r'قهوة|اسبريسو|coffee\s*maker|espresso',
    "steam_iron": r'مكواة|مكواه|كواية|steam\s*iron|garment\s*steamer',
    "vacuum": r'مكنسة|فراغية|vacuum',
    "washing_machine": r'غسالة|washing\s*machine',
    "earbuds": r'سماعة\s*(?:أذن|لاسلكية)|ايربودز|بودز|earbuds|in-ear',
    "headphones": r'سماعة\s*(?:رأس|محيطية)|headphones|headset',
    "speaker": r'سماعة\s*(?:بلوتوث|مكبر)|سبيكر|speaker',
    "soundbar": r'ساوند\s*بار|soundbar',
    "smartphone": r'موبايل|هاتف|جوال|smartphone|mobile\s*phone',
    "tablet": r'تابلت|جهاز\s*لوحي|آيباد|ايباد|tablet|ipad',
    "laptop": r'لابتوب|كمبيوتر\s*محمول|نوت\s*بوك|laptop|notebook',
    "smartwatch": r'ساعة\s*(?:ذكية|سمارت)|سمارت\s*ووتش|smartwatch|smart\s*watch',
    "router": r'راوتر|رواتر|مودم|ماي\s*فاي|أكسس\s*بوينت|موزع\s*واي\s*فاي|router|access\s*point|extender|modem',
}

def _vision_is_semantically_supported(v_cat, title_str="", breadcrumbs_str=""):
    """يتحقق مما إذا كان العنوان أو المسار يحتوي على أي دليل دلالي يؤيد فئة الرؤية الحاسوبية لمنع الهلوسة."""
    if not v_cat:
        return False
    pat = _VISION_SUPPORT_KEYWORDS.get(v_cat)
    if not pat:
        return True
    combined_text = f"{title_str or ''} {breadcrumbs_str or ''}"
    return bool(re.search(pat, combined_text, re.IGNORECASE))

_OPEN_WORLD_GENERIC_CRUMBS = {
    "electronics", "home & kitchen", "kitchen & dining", "tools & home improvement",
    "sports & outdoors", "health & household", "beauty & personal care", "automotive",
    "baby products", "office products", "toys & games", "musical instruments",
    "industrial & scientific", "cell phones & accessories", "computers & accessories",
    "all products", "categories", "featured deals", "general", "accessories",
    "الإلكترونيات", "المنزل والمطبخ", "المطبخ", "العدد والأدوات", "الرياضة والأنشطة الخارجية",
    "الصحة والمنزل", "الجمال والعناية الشخصية", "السيارات", "منتجات الأطفال", "مستلزمات المكتب",
    "ألعاب وأدوات ترفيهية", "أدوات موسيقية", "الصناعة والعلوم", "الجوالات والموبايلات ومستلزماتها",
    "الكمبيوتر ومكوناته", "كل المنتجات", "الأقسام", "عروض مميزة", "عام", "ملحقات", "إكسسوارات", "اكسسوارات"
}

_OPEN_WORLD_DANGLING_AR = {
    "من", "مع", "في", "على", "إلى", "الى", "عن", "بـ", "لـ", "او", "أو", "و",
    "ماركة", "براند", "نوع", "طراز", "موديل", "سلسلة", "أصلي", "اصلي", "جديد", "بخصم", "عرض",
    "الحق", "نار", "جبار", "لقطة", "مميز", "افضل", "أفضل"
}

def _extract_ar_head_noun(title, brand_en=""):
    t = re.sub(r'[\(\[\{].*?[\)\]\}]', ' ', title or '')
    t = re.sub(r'[,،؛|–—:\.]+', ' ', t)
    t = re.sub(r'^(?:الحق العرض|عرض نار|خصم جبار|سعر لقطة|عرض لقطة|ببلاش|فرصة|عاجل|تنبيه|وصل حديثاً|وصل من جديد|عرض خاص|بأفضل سعر|تخفيضات?|لقطة)\s*', '', t).strip()
    t = re.split(r'\b(?:\d+|سعة|مقاس|حجم|بقوة|بقدرة|بسرعة|بدقة|لون|موديل|طراز|إصدار|اصدار|الجيل|سلسلة|بشاشة|بكاميرا|مع|مزود|تعمل|يعمل|متوافق|مناسب)\b', t, flags=re.I)[0]
    words = [
        w for w in t.split()
        if w.lower() not in _OPEN_WORLD_DANGLING_AR
        and len(w) > 1
        and re.search(r'[\u0600-\u06FF]', w)
    ]
    if brand_en:
        words = [w for w in words if w.lower() != brand_en.lower()]
    res = " ".join(words[:3]).strip()
    return res if len(res) >= 3 else ""

def _extract_en_head_noun(en_title, brand_en=""):
    s = re.sub(r'[\u0600-\u06FF]+', ' ', str(en_title or ''))
    s = re.sub(r'[\(\[\{].*?[\)\]\}]', ' ', s)
    s = re.sub(r'[,،؛|–—:\.]+', ' ', s)
    s = re.split(r'\b(?:\d+|with|for|featuring|includes?|comes with|color|black|white|grey|gray)\b', s, flags=re.I)[0]
    words = [w for w in s.split() if w.lower() not in ("the", "a", "an", "and", "or", "new", "pro", "max", "mini", "official", "original", "selected") and len(w) > 1]
    if brand_en:
        words = [w for w in words if w.lower() != brand_en.lower()]
    res = " ".join(words[:3]).strip()
    return res if len(res) >= 3 else ""

def discover_open_world_category(title, en_title="", breadcrumbs=None, en_breadcrumbs=None, brand_en="", features_text="", price=None):
    """
    محرك الذكاء المفتوح (Open-World Dynamic Category Discovery):
    يتعرف تلقائياً على أي منتج جديد تماماً في العالم غير مسجل مسبقاً،
    يستخرج اسمه وتصنيفه الدقيق من مسار القسم الرسمي بالمتجر أو رأس العنوان،
    وينشئ له فئة ذكية جديدة متكاملة ومحفوظة ذاتياً للمستقبل.
    """
    leaf_en = None
    if en_breadcrumbs:
        for c in reversed(en_breadcrumbs):
            c_clean = str(c).strip()
            if c_clean.lower() not in _OPEN_WORLD_GENERIC_CRUMBS and len(c_clean) >= 3:
                leaf_en = c_clean
                break

    leaf_ar = None
    if breadcrumbs:
        crumbs_list = breadcrumbs if isinstance(breadcrumbs, (list, tuple)) else str(breadcrumbs).split(">")
        for c in reversed(crumbs_list):
            c_clean = str(c).strip()
            if c_clean.lower() not in _OPEN_WORLD_GENERIC_CRUMBS and len(c_clean) >= 3 and re.search(r'[\u0600-\u06FF]', c_clean):
                leaf_ar = c_clean
                break

    ar_noun = _extract_ar_head_noun(title, brand_en=brand_en)
    en_noun = _extract_en_head_noun(en_title, brand_en=brand_en)

    cat_ar = ar_noun or leaf_ar
    cat_en = leaf_en or en_noun

    if not cat_ar and not cat_en:
        return None

    if not cat_en and cat_ar:
        tr_en = translate_ar_to_en_fast(cat_ar, timeout=2.5)
        cat_en = tr_en if tr_en and len(tr_en) >= 3 else (f"{brand_en} Product" if brand_en else "Selected Deal")

    if not cat_ar and cat_en:
        try:
            r_ar = requests.get(
                "https://translate.googleapis.com/translate_a/single",
                params={"client": "gtx", "sl": "en", "tl": "ar", "dt": "t", "q": cat_en[:60]},
                timeout=2.5,
            )
            if r_ar.ok:
                cand_ar = "".join(seg[0] for seg in (r_ar.json()[0] or []) if seg and seg[0]).strip()
                if re.search(r'[\u0600-\u06FF]', cand_ar):
                    cat_ar = cand_ar
        except Exception:
            pass
        if not cat_ar:
            return None

    if cat_en.endswith("s") and not cat_en.endswith("ss") and len(cat_en.split()) == 1 and len(cat_en) > 4:
        cat_en = cat_en[:-1]

    slug = re.sub(r'[^a-zA-Z0-9]+', '_', cat_en).strip('_').lower()
    cat_key = f"dyn_{slug[:25]}" if slug else f"dyn_{re.sub(r'[^0-9a-zA-Z]+', '', transliterate_ar_to_en(cat_ar))[:20]}"

    desc = f"{cat_ar} عالي الجودة والعملية بتصميم متين وأداء موثوق ومواصفات ممتازة ({brand_en})." if brand_en else f"{cat_ar} عالي الجودة والعملية بتصميم متين وأداء موثوق."

    kws = [re.escape(k) for k in filter(None, [cat_ar, leaf_ar, ar_noun, cat_en, leaf_en, en_noun])]
    reg = rf'\b(?:{"|".join(set(kws))})\b'

    register_dynamic_category(cat_key, cat_ar, cat_en, desc=desc, regex=reg)

    return {
        "cat_key": cat_key,
        "cat_ar": cat_ar,
        "cat_en": cat_en,
        "desc": desc,
    }

# الفئات المعرضة للالتباس النصي أو للترجمات العربية الآلية الخاطئة (تراجعها النسخة الإنجليزية والرؤية الحاسوبية بقوة)
_AMBIGUOUS_TEXT_CATS = {
    "charging_cable", "wall_charger", "stand_holder", "smart_tv",
    "smartphone", "tablet", "laptop", "power_bank", "food_chopper",
    "cushion_chair", "clothing", "perfume", "fan", "steam_iron",
}

# قاموس تصنيف مسار الفئة الإنجليزي الرسمي للمتجر (Leaf Breadcrumb Taxonomy)
# يعطي دليلاً قاطعاً من كتالوج أمازون/نون الرسمي (مثل Mains Chargers -> wall_charger)
_EN_BREADCRUMB_CAT_MAP = [
    (r'\bmains\s*chargers?\b|\bwall\s*chargers?\b', "wall_charger"),
    (r'\bcar\s*chargers?\b', "car_charger"),
    (r'\bwireless\s*chargers?\b', "wireless_charger"),
    (r'\bportable\s*power\s*banks?\b|\bpower\s*banks?\b', "power_bank"),
    (r'\brouters?\b|\bwireless\s*routers?\b|\bnetworking\s*devices?\b', "router"),
    (r'\baccess\s*points?\b|\brange\s*extenders?\b|\brepeaters?\b', "router"),
    (r'\bmodems?\b|\bnetwork\s*switches?\b', "router"),
    (r'\bexternal\s*hard\s*drives?\b|\bexternal\s*solid\s*state\s*drives?\b|\bdata\s*storage\b|\bsolid\s*state\s*drives?\b|\binternal\s*solid\s*state\s*drives?\b|\busb\s*flash\s*drives?\b|\bflash\s*drives?\b|\bmemory\s*cards?\b|\bmicro\s*sd\s*cards?\b', "storage_drive"),
    (r'\bwater\s*heaters?(?:\s*&\s*parts)?\b|\bgas\s*water\s*heaters?\b|\belectric\s*water\s*heaters?\b', "water_heater"),
    (r'\bpower\s*strips?\b|\bsurge\s*protectors?\b|\bextension\s*cords?\b', "power_strip"),
    (r'\btravel\s*adapters?\b|\bsocket\s*adapters?\b|\bpower\s*converters?\b', "plug_adapter"),
    (r'\bethernet\s*cables?\b|\bcat\s*[5678]\s*cables?\b', "ethernet_cable"),
    (r'\bhdmi\s*cables?\b', "hdmi_cable"),
    (r'\busb\s*cables?\b|\blightning\s*cables?\b', "charging_cable"),
    (r'\busb\s*hubs?\b|\bdocking\s*stations?\b', "usb_hub"),
    (r'\bbasic\s*cases?\b|\bphone\s*cases?\b|\bwallet\s*cases?\b|\bsleeves?\b', "protective_case"),
    (r'\bscreen\s*protectors?\b', "screen_protector"),
    (r'\bsmartwatch\s*bands?\b|\bwatch\s*bands?\b', "watch_strap"),
    (r'\bsmartwatches\b|\bactivity\s*&\s*fitness\s*trackers?\b|\bfitness\s*trackers?\b', "smartwatch"),
    (r'\bin-ear\s*headphones\b|\bearbud\s*headphones\b', "earbuds"),
    (r'\bover-ear\s*headphones\b|\bon-ear\s*headphones\b', "headphones"),
    (r'\bpc\s*gaming\s*headsets?\b|\bgaming\s*headsets?\b', "gaming_headset"),
    (r'\bportable\s*bluetooth\s*speakers?\b|\bbluetooth\s*speakers?\b', "speaker"),
    (r'\bsoundbars?\b', "soundbar"),
    (r'\bstreaming\s*media\s*players?\b', "tv_stick"),
    (r'\bsmart\s*tvs?\b|\bled\s*&\s*lcd\s*tvs?\b|\btelevisions\b', "smart_tv"),
    (r'\bmonitors\b', "gaming_monitor"),
    (r'\btraditional\s*laptops?\b|\b2\s*in\s*1\s*laptops?\b', "laptop"),
    (r'\bgaming\s*keyboards?\b', "gaming_keyboard"),
    (r'\bgaming\s*mice\b', "gaming_mouse"),
    (r'\bmouse\s*pads?\b', "mouse_pad"),
    (r'\bcpu\s*cooling\s*fans?\b|\bwater\s*cooling\s*systems?\b|\bcase\s*fans?\b', "pc_cooler"),
    (r'\blaptop\s*cooling\s*pads?\b', "laptop_cooler"),
    (r'\bclothes\s*drying\s*racks?\b|\bdrying\s*racks?\b', "drying_rack"),
    (r'\bironing\s*boards?\b', "ironing_board"),
    (r'\bgarment\s*steamers?\b|\bsteam\s*irons?\b|\birons\b', "steam_iron"),
    (r'\bhand\s*wash\b|\bbody\s*wash\b|\bfacial\s*cleansers?\b|\bface\s*moisturizers?\b|\bsunscreens?\b', "skin_care"),
    (r'\bshampoos?\b|\bhair\s*conditioners?\b|\bhair\s*oils?\b|\bhair\s*masks?\b', "hair_care"),
    (r'\beau\s*de\s*(?:parfum|toilette)\b|\bbody\s*sprays?\b|\bdeodorants?\b', "perfume"),
    (r'\blaundry\s*detergent\b|\bliquid\s*detergent\b|\bpowder\s*detergent\b|\bdishwashing\b|\bhousehold\s*cleaners?\b', "detergent"),
    (r'\belectric\s*kettles?\b', "kettle"),
    (r'\bair\s*fryers?\b', "air_fryer"),
    (r'\bstand\s*mixers?\b', "stand_mixer"),
    (r'\bcountertop\s*blenders?\b|\bhand\s*blenders?\b|\bblenders?\b', "blender"),
    (r'\bfood\s*processors?\b|\bmini\s*choppers?\b|\bchoppers?\b', "food_chopper"),
    (r'\bespresso\s*machines?\b|\bcoffee\s*machines?\b|\bdrip\s*coffee\b', "coffee_maker"),
    (r'\bvacuum\s*cleaners?\b|\brobot\s*vacuums?\b', "vacuum"),
    (r'\bpedestal\s*fans?\b', "stand_fan"),
    (r'\bballpoint\s*pens?\b|\bgel\s*ink\s*pens?\b|\bhighlighters?\b', "stationery"),
]

_AR_BREADCRUMB_CAT_MAP = [
    (r'شواحن\s*رئيسية|شواحن\s*حائط|شواحن\s*جدارية|شواحن\s*(?:سريعة|منزلية|مكتبية)', "wall_charger"),
    (r'شواحن\s*سيارات?|شواحن\s*عربيات?', "car_charger"),
    (r'شواحن\s*لاسلكية', "wireless_charger"),
    (r'بنوك\s*طاقة|باور\s*بانك|شواحن\s*متنقلة|بطاريات\s*احتياطية', "power_bank"),
    (r'راوترات?|أجهزة\s*(?:الراوتر|التوجيه)|نقاط\s*الوصول|مقويات\s*الشبكة|أجهزة\s*الشبكات', "router"),
    (r'محركات\s*أقراص\s*صلبة\s*خارجية|محركات\s*أقراص\s*(?:ssd|الصلبة)|وسائط\s*تخزين|فلاش\s*درايف|بطاقات\s*ذاكرة|كروت\s*ميموري', "storage_drive"),
    (r'سخانات\s*(?:المياه|الماء|الغاز|الكهرباء)', "water_heater"),
    (r'مشتركات\s*كهربائية|توصيلات\s*كهربائية|مشترك\s*كهرباء', "power_strip"),
    (r'محولات\s*القابس|فيش\s*كهربائية|قوابس\s*كهربائية', "plug_adapter"),
    (r'كابلات\s*(?:إيثرنت|شبكة|انترنت|نت)|أسلاك\s*الشبكة', "ethernet_cable"),
    (r'كابلات\s*hdmi|أسلاك\s*hdmi', "hdmi_cable"),
    (r'كابلات\s*(?:شحن|usb|بيانات|تايب\s*سي|لايتنينج)', "charging_cable"),
    (r'موزعات\s*usb|محطات\s*توصيل\s*usb|usb\s*hubs?', "usb_hub"),
    (r'جرابات\s*الحماية|أغطية\s*(?:الهواتف|الحماية)|كفرات|حافظات\s*الهواتف', "protective_case"),
    (r'لاصقات\s*حماية\s*الشاشة|واقيات\s*الشاشة|سكرين\s*بروتكتور', "screen_protector"),
    (r'أحزمة\s*الساعات|أساور\s*الساعات\s*الذكية|ستراب\s*الساعة', "watch_strap"),
    (r'ساعات\s*ذكية|أجهزة\s*تتبع\s*اللياقة', "smartwatch"),
    (r'سماعات\s*داخل\s*الأذن|سماعات\s*أذن\s*لاسلكية|ايربودز', "earbuds"),
    (r'سماعات\s*رأس|سماعات\s*فوق\s*الأذن|هيدفون', "headphones"),
    (r'سماعات\s*(?:ألعاب|قيمنق)', "gaming_headset"),
    (r'مكبرات\s*صوت\s*بلوتوث|سماعات\s*سبيكر\s*محمولة', "speaker"),
    (r'ساوند\s*بار|مكبرات\s*صوت\s*للتلفزيون', "soundbar"),
    (r'شاشات\s*تلفزيون|تلفزيونات\s*ذكية', "smart_tv"),
    (r'شاشات\s*(?:كمبيوتر|ألعاب|مونيتور)', "gaming_monitor"),
    (r'أجهزة\s*لابتوب|كمبيوتر\s*محمول', "laptop"),
    (r'لوحات\s*مفاتيح|كيبوردات', "keyboard"),
    (r'ماوسات|فأرات\s*كمبيوتر', "mouse"),
    (r'غلايات\s*(?:مياه|كهربائية)|كاتل', "kettle"),
    (r'قلايات\s*هوائية|اير\s*فراير', "air_fryer"),
    (r'خلاطات\s*كهربائية|هاند\s*بلندر', "blender"),
    (r'كبات\s*(?:لحوم|طعام)|مفارم\s*طعام', "food_chopper"),
    (r'ماكينات\s*قهوة|صانعات\s*القهوة', "coffee_maker"),
    (r'مكانس\s*(?:كهربائية|روبوت)', "vacuum"),
    (r'مراوح\s*(?:عمودية|ستاند|منزلية)', "stand_fan"),
    (r'أقلام|أدوات\s*مكتبية|قرطاسية', "stationery"),
]

# إزالة تراكيب النفي (مثل: بدون سلك، بدون زيت، بدون أسلاك، بدون حبر، بدون سكر) قبل فحص الفئات!
_NEGATED_NOUN_RE = re.compile(
    r'(?:بدون\s+(?:سلك|أسلاك|اسلاك|كابل|زيت|حبر|سكر|كحول|عطر|امونيا|أمونيا|سلوفان)|'
    r'بلا\s+(?:سلك|أسلاك|زيت|حبر)|'
    r'without\s+(?:cord|wire|wires|cable|oil|ink|sugar)|cordless|oil[\s\-]*free)',
    re.IGNORECASE,
)

# فصل الجملة الرأسية (المنتج الفعلي) عن الجملة الوصفية اللاحقة (مع كابل / مزود بـ / بشاشة...)
_MODIFIER_SPLIT_RE = re.compile(
    r'\b(?:مزود(?:ة)?\s*بـ?|شامل(?:ة)?|يشمل|يتضمن|يأتي\s*مع|تأتي\s*مع|مع\s+(?:كابل|سلك|شاحن|حامل|قاعدة|شنطة|جراب|محول|شاشة)|'
    r'بشاشة\s+عرض|مع\s+جهاز\s+تحكم|featuring|including|includes|comes\s+with|\bwith\s+(?:a\s+|usb|cable|charger|adapter|stand|case))\b',
    re.IGNORECASE,
)

# إزالة عبارات التوافق ومصادر الطاقة المشروطة (متوافق مع تابلت / يعمل بـ باور بانك / designed for / compatible with...)
# حتى لا تُصنف السلعة الأساسية خطأً باسم الملحق أو الجهاز المتوافق معه!
_COMPATIBILITY_CLAUSE_RE = re.compile(
    r'(?:'
    r'\b(?:compatible\s+with|compatibility|designed\s+for|works\s+with|suitable\s+for|operates\s+via|powered\s+by|supported\s+by)\b[^\n,;،|()]*|'
    r'(?:متوافق\s*(?:مع)?|مناسب\s*(?:لـ|مع)?|مخصص\s*(?:لـ)?|يعمل\s*(?:بـ|مع|بواسطة|عبر)?|يمكن\s*تشغيل[هة]\s*(?:بـ|عبر|بواسطة)?|مزود\s*بخاصية\s*التشغيل\s*عبر|خاص\s*بـ|معد\s*لـ)[^\n,;،|()]*'
    r')',
    re.IGNORECASE,
)


def _clean_for_cat_match(text):
    if not text:
        return ""
    s = _NEGATED_NOUN_RE.sub(" ", str(text))
    s = _COMPATIBILITY_CLAUSE_RE.sub(" ", s)
    s = re.sub(r'[\u200b-\u200f\xa0]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def _has_accessory_breadcrumb(breadcrumbs_str):
    """يتحقق مما إذا كان مسار الفئة يشير فعلاً لقسم إكسسوارات فرعي (مع استثناء اسم القسم العام للكمبيوتر في أمازون!)."""
    if not breadcrumbs_str:
        return False
    cleaned_bc = re.sub(
        r'computers,?\s*components\s*(?:&|and)\s*accessories|الكمبيوتر\s*ومكوناته\s*وملحقاته',
        ' ',
        str(breadcrumbs_str),
        flags=re.I,
    )
    # لو الفئة النهائية في المسار هي جهاز رئيسي صريح (Laptops / Smartphones / Tablets / TVs)، فليست إكسسواراً أبداً
    parts = [p.strip() for p in re.split(r'[>/›»]', str(breadcrumbs_str)) if p.strip()]
    if parts and re.search(r'^(?:traditional\s*laptops|2\s*in\s*1\s*laptops|laptops|notebooks|smartphones|mobile\s*phones|tablets|smart\s*tvs|tvs|أجهزة\s*اللابتوب|الهواتف\s*الذكية|التلفزيونات)$', parts[-1], re.I):
        return False
    return bool(re.search(r'\b(?:accessories|ملحقات|اكسسوارات|إكسسوارات)\b', cleaned_bc, re.I))


_DEVICE_CATS_FOR_ACCESSORY_GUARD = {
    "earbuds", "headphones", "smartphone", "tablet", "smartwatch",
    "laptop", "gaming_console", "gamepad", "speaker", "power_bank",
}

_PRIMARY_DEVICE_LEAD_RE = re.compile(
    r'^\s*(?:'
    r'سماعة|سماعات|موبايل|هاتف|جوال|تابلت|لابتوب|ساعة\s*ذكية|راوتر|رواتر|باور\s*بانك|شاحن\b|'
    r'wireless\s*earbuds|true\s*wireless|tws\s*earbuds|bluetooth\s*(?:earbuds|headphones|speaker)|'
    r'smart\s*watch|smartwatch|smartphone'
    r')\b',
    re.IGNORECASE,
)

_LEAD_PROTECTIVE_CASE_AR_RE = re.compile(
    r'^\s*(?:[\w\u0600-\u06FF]+\s+)?(?:'
    r'جراب|كفر|حافظة|علبة\s*(?:حفظ|حماية)|'
    r'غطاء\s*(?:حماية|سيليكون|جلد|شفاف|خلفي|مقاوم|مرن|صلب|سماع(?:ة|ات)|إيربودز|ايربودز|موبايل|هاتف|تابلت|آيباد|ايباد|ساعة)'
    r')\b',
    re.IGNORECASE,
)

_LEAD_PROTECTIVE_CASE_EN_RE = re.compile(
    r'(?:'
    r'^\s*(?:[\w\-]+\s+){0,2}(?:case|cover|skin|pouch|sleeve)\s+(?:for|compatible\s+with)\b|'
    r'\b(?:protective|silicone|leather|clear|hard|soft|tpu|shockproof|rugged|armor|magsafe|magnetic|hybrid|wallet|flip|liquid\s*silicone|'
    r'earbuds?|airpods?|headphones?|buds|phone|iphone|ipad|tablet|galaxy|watch|smartwatch|controller)\s+'
    r'(?:[\w\-]+\s+){0,3}(?:case|cover|skin|pouch|sleeve)\b'
    r')',
    re.IGNORECASE,
)

_LEAD_SCREEN_PROT_AR_RE = re.compile(
    r'^\s*(?:[\w\u0600-\u06FF]+\s+)?(?:'
    r'لاصقة?\s*(?:حماية|شاشة|زجاجية)|'
    r'واقي\s*(?:شاشة|كاميرا|عدسة)|حامي\s*(?:شاشة|كاميرا)|'
    r'سكرين(?:\s*بروتكتور|\s*حماية|\s*زجاجي|\s*موبايل|\s*تابلت|\s*ساعة)?|'
    r'زجاج\s*(?:مقوى|حماية)'
    r')\b',
    re.IGNORECASE,
)

_LEAD_SCREEN_PROT_EN_RE = re.compile(
    r'\b(?:screen\s*protector|tempered\s*glass|camera\s*lens\s*protector|hydrogel\s*film)\b',
    re.IGNORECASE,
)

_LEAD_WATCH_STRAP_AR_RE = re.compile(
    r'^\s*(?:[\w\u0600-\u06FF]+\s+)?(?:سوار|أستيك|استيك|(?:حزام|رباط)\s*(?:ساعة|معصم|يد|رياضي))\b',
    re.IGNORECASE,
)

_LEAD_WATCH_STRAP_EN_RE = re.compile(
    r'\b(?:watch\s*(?:band|strap)|replacement\s*(?:band|strap)|(?:silicone|leather|nylon|metal|milanese)\s*(?:strap|band)\s*for)\b',
    re.IGNORECASE,
)


def _detect_leading_accessory(text):
    """يكتشف ما إذا كان العنوان يبدأ صراحةً بإكسسوار (جراب/واقي شاشة/سوار) لا بالجهاز نفسه."""
    if not text:
        return None
    s = re.sub(r'\s+', ' ', str(text)).strip()
    if not s:
        return None
    if _PRIMARY_DEVICE_LEAD_RE.match(s):
        return None

    # عزل رأس المنتج قبل أدوات العطف والملحقات ("مع علبة شحن" / "with Charging Case")
    head_seg = re.split(r'[,،|()\[\]]', s, maxsplit=1)[0].strip()
    head_core = re.split(
        r'\b(?:with|without|including|includes|comes\s+with|featuring)\b|(?:مع|شامل[ة]?|يتضمن|تتضمن|مزود[ة]?|يأتي\s+مع|بدون)',
        head_seg,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip()
    head_win = head_core[:72]
    if not head_win or _PRIMARY_DEVICE_LEAD_RE.match(head_win):
        return None

    if _LEAD_PROTECTIVE_CASE_AR_RE.match(head_win) or _LEAD_PROTECTIVE_CASE_EN_RE.search(head_win):
        return "protective_case"
    if _LEAD_SCREEN_PROT_AR_RE.match(head_win) or _LEAD_SCREEN_PROT_EN_RE.search(head_win):
        return "screen_protector"
    if _LEAD_WATCH_STRAP_AR_RE.match(head_win) or _LEAD_WATCH_STRAP_EN_RE.search(head_win):
        return "watch_strap"
    return None


def _normalize_ar_en_model_suffix(suffix):
    """يحول لاحقات الموديلات العربية للإنجليزية بشكل موحد."""
    if not suffix:
        return ""
    m = re.sub(r'\s+', ' ', suffix.strip())
    repls = [
        (r'برو\s*ماكس', 'Pro Max'),
        (r'بلاس|بلس', 'Plus'),
        (r'ميني', 'Mini'),
        (r'الترا|ألترا', 'Ultra'),
        (r'برو', 'Pro'),
        (r'لايت', 'Lite'),
        (r'لايف', 'Live'),
        (r'بلاي', 'Play'),
        (r'ماكس', 'Max'),
        (r'كلاسيك', 'Classic'),
        (r'الجيل\s*الثالث', '3'),
        (r'الجيل\s*الثاني', '2'),
        (r'اف\s*اي', 'FE'),
        (r'\bpro\s*max\b', 'Pro Max'),
        (r'\bpro\b', 'Pro'),
        (r'\bmax\b', 'Max'),
        (r'\bplus\b', 'Plus'),
        (r'\bmini\b', 'Mini'),
        (r'\bultra\b', 'Ultra'),
        (r'\blite\b', 'Lite'),
        (r'\blive\b', 'Live'),
        (r'\bplay\b', 'Play'),
        (r'\bclassic\b', 'Classic'),
        (r'\bfe\b', 'FE'),
        (r'\b2nd(?:\s*gen)?\b', '2'),
        (r'\b3rd(?:\s*gen)?\b', '3'),
        (r'\bii\b', '2'),
    ]
    for pat, sub in repls:
        m = re.sub(pat, sub, m, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', m).strip()


def _extract_accessory_target(text):
    """يستخرج الجهاز المستهدف لإكسسوار الحماية: (target_kind_ar, target_model_en, target_maker_en)."""
    if not text:
        return None
    t = re.sub(r'\s+', ' ', str(text)).strip()

    # 1. AirPods variants
    m = re.search(
        r'(?:airpods?|إيربودز|ايربودز)\s*(?:(pro\s*(?:2(?:nd)?(?:\s*gen)?|II)?|برو\s*(?:2|II|الجيل\s*الثاني)?|max|ماكس|4|3(?:rd)?|الجيل\s*الثالث|2(?:nd)?|الجيل\s*الثاني))?',
        t, re.I,
    )
    if m:
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        model = f"AirPods {suf}".strip()
        return ("سماعة", model, "Apple")

    # 2. Redmi Buds (Xiaomi)
    m = re.search(
        r'(?:redmi|xiaomi|ريدمي|شاومي)\s*(?:buds|بادز)\s*((?:6\s*(?:play|lite|بلاي|لايت)?|5\s*(?:pro|برو)?|4\s*(?:pro|lite|برو|لايت)?|3\s*(?:pro|lite|برو|لايت)?))?',
        t, re.I,
    )
    if m:
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        model = f"Redmi Buds {suf}".strip()
        return ("سماعة", model, "Xiaomi")

    # 3. Huawei FreeBuds
    m = re.search(
        r'(?:freebuds|فري\s*بادز)\s*((?:pro\s*\d+|برو\s*\d+|se\s*\d+|5i|4i|\d+i?))?',
        t, re.I,
    )
    if m:
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        model = f"Huawei FreeBuds {suf}".strip()
        return ("سماعة", model, "Huawei")

    # 4. Realme Buds
    m = re.search(r'(?:realme\s*buds|ريلمي\s*بادز)\s*(t\d+|air\s*\d+|q\d+)?', t, re.I)
    if m:
        suf = (m.group(1) or "").upper()
        model = f"Realme Buds {suf}".strip()
        return ("سماعة", model, "Realme")

    # 5. Anker Soundcore
    m = re.search(
        r'(?:soundcore|ساوند\s*كور)\s*(r50i|p20i|p40i|k20i|a20i|r100|liberty\s*4(?:\s*nc)?|space\s*a40|life\s*p\d+)?',
        t, re.I,
    )
    if m:
        suf = re.sub(r'\s+', ' ', (m.group(1) or "").strip())
        if suf:
            suf = suf.upper() if re.match(r'^[rpka]\d+i?$', suf, re.I) else suf.title()
        model = f"Soundcore {suf}".strip()
        return ("سماعة", model, "Anker")

    # 6. Samsung Galaxy Buds
    m = re.search(
        r'(?:galaxy|samsung|جالاكسي|جالكسي|سامسونج)\s*(?:buds|بادز)\s*((?:3\s*(?:pro|برو)|2\s*(?:pro|برو)|fe|اف\s*اي|pro|برو|live|لايف|3|2))?',
        t, re.I,
    )
    if m:
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        suf = re.sub(r'^([23])\b', lambda g: g.group(1), suf)
        model = f"Galaxy Buds{suf}".strip() if re.match(r'^[23](?:\s|$)', suf) else f"Galaxy Buds {suf}".strip()
        return ("سماعة", model, "Samsung")

    # 7. iPad
    m = re.search(r'(?:ipad|آيباد|ايباد)\s*((?:pro|air|mini|برو|إير|اير|ميني)(?:\s*\d{1,2}(?:\.\d)?)?|\d{1,2})?', t, re.I)
    if m:
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        suf = re.sub(r'إير|اير', 'Air', suf)
        model = f"iPad {suf}".strip()
        return ("تابلت", model, "Apple")

    # 8. Galaxy Tab
    m = re.search(r'(?:galaxy\s*tab|جالاكسي\s*تاب|جالكسي\s*تاب)\s*([as]\d{1,2}[a-z\+]*)?', t, re.I)
    if m:
        suf = (m.group(1) or "").upper()
        model = f"Galaxy Tab {suf}".strip()
        return ("تابلت", model, "Samsung")

    # 9. Apple Watch
    m = re.search(
        r'(?:apple\s*watch|ساعة\s*(?:ابل|أبل|آبل))\s*((?:ultra\s*2?|الترا\s*2?|ألترا\s*2?|series\s*\d+|se))?',
        t, re.I,
    )
    if m:
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        model = f"Apple Watch {suf}".strip()
        return ("ساعة", model, "Apple")

    # 10. Galaxy Watch
    m = re.search(
        r'(?:galaxy\s*watch|ساعة\s*(?:سامسونج|جالاكسي|جالكسي))\s*(\d+(?:\s*(?:classic|pro|ultra|كلاسيك|برو|الترا))?)?',
        t, re.I,
    )
    if m:
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        model = f"Galaxy Watch {suf}".strip()
        return ("ساعة", model, "Samsung")

    # 11. Huawei Watch / Band
    m = re.search(r'(?:huawei\s*(?:watch|band)|ساعة\s*هواوي)\s*((?:gt\s*\d+|fit\s*\d+|band\s*\d+|\d+))?', t, re.I)
    if m:
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        suf = re.sub(r'\b(gt|fit)\b', lambda g: g.group(1).upper() if g.group(1).lower() == "gt" else "Fit", suf, flags=re.I)
        model = f"Huawei Watch {suf}".strip()
        return ("ساعة", model, "Huawei")

    # 12. Xiaomi Mi Band / Smart Band
    m = re.search(r'(?:(?:mi|xiaomi\s*smart)\s*band|مي\s*باند|شاومي\s*باند)\s*(\d+)?', t, re.I)
    if m:
        suf = (m.group(1) or "").strip()
        model = f"Xiaomi Smart Band {suf}".strip()
        return ("ساعة", model, "Xiaomi")

    # 13. iPhone
    m = re.search(
        r'(?:iphone|آيفون|ايفون)\s*(1[1-6](?:\s*(?:pro\s*max|برو\s*ماكس|pro|برو|plus|بلس|بلاس|mini|ميني))?|xr|xs|x|se)?',
        t, re.I,
    )
    if m:
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        if suf.lower() in ("xr", "xs", "x", "se"):
            suf = suf.upper()
        model = f"iPhone {suf}".strip()
        return ("موبايل", model, "Apple")

    # 14. Samsung Galaxy Phone
    m = re.search(
        r'(?:galaxy|جالاكسي|جالكسي)\s*(s2[1-5](?:\s*(?:ultra|الترا|ألترا|plus|بلس|\+|fe))?|a[0-7]\d(?:\s*5g)?|m\d{2})',
        t, re.I,
    )
    if m:
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        suf = re.sub(r'^(s\d+|a\d+|m\d+)', lambda g: g.group(1).upper(), suf, flags=re.I)
        model = f"Samsung Galaxy {suf}".strip()
        return ("موبايل", model, "Samsung")

    # 15. Redmi Phone
    m = re.search(
        r'(?:redmi|ريدمي)\s*((?:note|نوت)?\s*\d{1,2}[a-z]?(?:\s*(?:pro\s*(?:plus|\+)?|برو(?:\s*بلس)?))?)',
        t, re.I,
    )
    if m and not re.search(r'buds|بادز', m.group(0), re.I):
        suf = _normalize_ar_en_model_suffix(m.group(1) or "")
        suf = re.sub(r'نوت', 'Note', suf)
        suf = re.sub(r'\bnote\b', 'Note', suf, flags=re.I)
        model = f"Redmi {suf}".strip()
        return ("موبايل", model, "Xiaomi")

    # 16. Gamepad / Console controller
    if re.search(r'ps5|playstation\s*5|dualsense|بلايستيشن\s*5', t, re.I):
        return ("ذراع تحكم", "PS5 Controller", "Sony")
    if re.search(r'xbox|إكس\s*بوكس|اكس\s*بوكس', t, re.I):
        return ("ذراع تحكم", "Xbox Controller", "Microsoft")

    # 17. Generic fallback
    if re.search(r'سماعة|سماعات|earbuds?|headphones?|earphones?', t, re.I):
        return ("سماعة أذن", "Earbuds", "")
    if re.search(r'تابلت|tablet', t, re.I):
        return ("تابلت", "Tablet", "")
    if re.search(r'ساعة|smartwatch|watch', t, re.I):
        return ("ساعة ذكية", "Smartwatch", "")
    if re.search(r'موبايل|هاتف|جوال|smartphone|phone', t, re.I):
        return ("موبايل", "Smartphone", "")
    return None


def _is_cat_forbidden(cat_key, brand_en="", price=None, breadcrumbs_str="", title_str=""):
    """يتحقق مما إذا كانت الفئة مستحيلة منطقياً للماركة أو السعر أو مسار قسم الإكسسوارات."""
    t_low = f"{title_str or ''} {breadcrumbs_str or ''}".lower()

    # منع تصنيف جرابات وحافظات وواقيات الشاشة وأساور الساعات كأجهزة فعلية أبداً
    if cat_key in _DEVICE_CATS_FOR_ACCESSORY_GUARD and _detect_leading_accessory(title_str):
        return True
    if cat_key in ("earbuds", "headphones", "smartwatch") and price is not None and 0 < price < 350 and brand_en in ("Apple", "Samsung", "Sony", "Bose", "Huawei", "JBL", "Sennheiser"):
        return True

    # حماية سخانات المياه والأجهزة الكبيرة وأجهزة الشبكات من التصنيف الخاطئ كباور بانك أو كابل أو حامل
    if cat_key == "power_bank":
        if re.search(r'سخان|heater|غلاية|kettle|بوتاجاز|stove|فرن|oven|غسالة|washing|ثلاجة|fridge|refrigerator|مروحة|pedestal\s*fan|راوتر|رواتر|router|مودم|modem|أكسس\s*بوينت|اكسس\s*بوينت|موزع\s*واي\s*فاي|موسع\s*نطاق|extender', t_low):
            return True
        if price is not None and price >= 3500:
            return True

    # حماية وسائط التخزين والهاردات والشبكات من التصنيف الخاطئ كأجهزة تابلت
    if cat_key == "tablet":
        if re.search(r'\bssd\b|\bhdd\b|\bnvme\b|هارد|ذاكرة\s*فلاشية|solid\s*state|hard\s*drive|flash\s*drive|flash\s*disk|راوتر|رواتر|router|مودم|modem', t_low):
            return True

    # حماية الموبايلات والتابلت من التصنيف الخاطئ كهارد SSD بسبب ذكر "بطاقة ذاكرة" في المواصفات
    if cat_key == "storage_drive":
        if re.search(r'ثنائي\s*الشريحة|dual\s*sim|\b(?:4|6|8|12|16)\s*(?:جيجا(?:بايت)?|gb)\s*(?:رام|ram)|(?:رام|ram)\s*بسعة|\b(?:4g|5g)\b.*?\b(?:رام|ram|روم|rom)\b', t_low, re.I):
            return True

    # حماية السبيكرات المحمولة (مثل Baseus Aequr V2) من التصنيف كسماعة أذن بسبب دعم خاصية TWS stereo
    if cat_key == "earbuds":
        if re.search(r'مكبر\s*صوت|\bسبيكر\b|\bspeaker\b|\bsoundbar\b|صب\s*ووفر|\baequr\b|boombox', t_low, re.I):
            return True

    # حماية موزع USB-C من التصنيف الخاطئ لزجاجات الغراء والصابون والمياه بسبب كلمة "موزع"
    if cat_key == "usb_hub":
        if re.search(r'غراء|صمغ|لاصق|خشب|صابون|شامبو|لوشن|زيت|مطبخ|glue|adhesive|wood\s*glue|soap|dispenser|lotion|kores', t_low, re.I):
            return True

    # حماية الكابلات والحوامل من التصنيف الخاطئ للأجهزة المنزلية أو الشواحن الجدارية
    if cat_key in ("charging_cable", "stand_holder", "audio_cable"):
        if re.search(r'غلاية|kettle|مروحة|fan\b|سخان|heater|بوتاجاز|stove|فرن|oven|غسالة|ثلاجة', t_low):
            return True
        if cat_key == "charging_cable" and re.search(r'شواحن(?:\s*رئيسية|\s*حائط|\s*جدارية)?|mains\s*chargers?|wall\s*chargers?|\bchargers\b', breadcrumbs_str, re.I):
            return True
        if price is not None and price >= 1500:
            return True

    # حماية فئة البطاريات من التصنيف الخاطئ للسماعات والماكينات والأجهزة التي يذكر في وصفها "بطارية ليثيوم أيون"
    if cat_key == "batteries":
        if not re.search(r'بطاري|batter|cr20|alkaline|ألكالاين|الكالاين', title_str or '', re.I):
            return True
        if re.match(r'^\s*(?:سماع|ماكين|مكبر|كيبورد|ماوس|شاحن|لابتوب|موبايل|تابلت|ساع|كشاف|مروح|مكنس|فرشا)', title_str or ''):
            return True

    if brand_en in _NO_MAJOR_DEVICE_BRANDS and cat_key in ("smartphone", "tablet", "laptop", "smart_tv", "refrigerator", "washing_machine", "air_conditioner"):
        return True
    if _has_accessory_breadcrumb(breadcrumbs_str):
        if cat_key in ("smartphone", "tablet", "laptop", "smart_tv", "refrigerator", "washing_machine", "air_conditioner"):
            return True
    if price is not None and price > 0:
        if price < 1400 and cat_key in ("smartphone", "tablet"):
            return True
        if price < 4500 and cat_key == "laptop":
            return True
        if price < 2500 and cat_key in ("smart_tv", "refrigerator", "washing_machine", "air_conditioner"):
            return True
        if price >= 2500 and cat_key in ("protective_case", "screen_protector", "charging_cable", "audio_cable", "hdmi_cable", "ethernet_cable", "watch_strap", "stand_holder", "phone_cooler", "plug_adapter"):
            return True
    return False


def _score_store_breadcrumbs(breadcrumbs):
    """يستخرج الفئة الدقيقة من مسار القسم الرسمي للمتجر (سواء بالعربي أو الإنجليزي) - الأقرب لنهاية المسار هو الأدق."""
    if not breadcrumbs:
        return {}
    crumbs_list = list(breadcrumbs) if isinstance(breadcrumbs, (list, tuple)) else [s.strip() for s in str(breadcrumbs).split(">") if s.strip()]
    if not crumbs_list:
        return {}
    full_bc = " > ".join(crumbs_list)
    has_acc = _has_accessory_breadcrumb(full_bc)
    bc_scores = {}
    combined_map = _EN_BREADCRUMB_CAT_MAP + _AR_BREADCRUMB_CAT_MAP
    # نعطي وزناً أعلى للمستويات الفرعية الأخيرة (Leaf category)
    for depth_idx, item in enumerate(crumbs_list):
        weight = 55.0 if depth_idx == len(crumbs_list) - 1 else (36.0 if depth_idx == len(crumbs_list) - 2 else 20.0)
        for pat, ckey in combined_map:
            if re.search(pat, item, re.I):
                if has_acc and ckey in ("smartphone", "tablet", "laptop", "smart_tv"):
                    continue
                bc_scores[ckey] = max(bc_scores.get(ckey, 0.0), weight)
        # حالات خاصة للقسم النهائي فقط عندما لا يكون قسم إكسسوارات
        if not has_acc and depth_idx == len(crumbs_list) - 1:
            if re.fullmatch(r'smartphones?|mobile\s*phones?|الهواتف\s*الذكية|الجوالات\s*والموبايلات', item.strip(), re.I):
                bc_scores["smartphone"] = max(bc_scores.get("smartphone", 0.0), 55.0)
            elif re.fullmatch(r'tablets?|الأجهزة\s*اللوحية|تابلت', item.strip(), re.I):
                bc_scores["tablet"] = max(bc_scores.get("tablet", 0.0), 55.0)
            elif re.fullmatch(r'laptops?|notebooks?|أجهزة\s*اللابتوب|كمبيوتر\s*محمول', item.strip(), re.I):
                bc_scores["laptop"] = max(bc_scores.get("laptop", 0.0), 55.0)
            elif re.fullmatch(r'keyboards?|لوحات\s*المفاتيح', item.strip(), re.I) and not re.search(r'musical|piano', full_bc, re.I):
                bc_scores["keyboard"] = max(bc_scores.get("keyboard", 0.0), 48.0)
            elif re.fullmatch(r'mice|ماوسات', item.strip(), re.I):
                bc_scores["mouse"] = max(bc_scores.get("mouse", 0.0), 48.0)
    return bc_scores

def _score_en_breadcrumbs(en_breadcrumbs):
    return _score_store_breadcrumbs(en_breadcrumbs)


def _score_text_categories(title, en_slug="", breadcrumbs="", features_text="", brand_en="", price=None):
    """
    يحسب نقاط كل فئة بذكاء سياقي كامل:
    - بداية العنوان قبل (متوافق مع / مع / بدون): وزن 38 نقطة + مكافأة الكلمات الأولى (+28)
    - الاسم الإنجليزي المساعد (en_slug): وزن 30 نقطة للبداية + مكافأة (+20)
    - مسار الفئة في المتجر (Breadcrumbs): وزن مساعد 22 نقطة
    - باقي العنوان قبل (متوافق مع): وزن 14 نقطة
    - الوصف الكامل والمواصفات (Features / Overview / Specs): وزن 15 نقطة
    """
    scores = {}
    head_matched_cats = set()

    t_no_compat = COMPAT_SPLIT_RE.split(title or "", maxsplit=1)[0]
    t_head = _MODIFIER_SPLIT_RE.split(t_no_compat, maxsplit=1)[0]

    en_clean = re.sub(r'[-_/]+', ' ', en_slug or "")
    en_no_compat = COMPAT_SPLIT_RE.split(en_clean, maxsplit=1)[0]
    en_head = _MODIFIER_SPLIT_RE.split(en_no_compat, maxsplit=1)[0]

    c_crumbs = _clean_for_cat_match(breadcrumbs)
    c_head = _clean_for_cat_match(t_head)
    c_body = _clean_for_cat_match(t_no_compat)
    c_en_head = _clean_for_cat_match(en_head)
    c_en_body = _clean_for_cat_match(en_no_compat)
    c_feats = _clean_for_cat_match(features_text)

    for cat_key, pat, _, _, _ in SMART_CATEGORIES:
        sc = 0.0
        if c_crumbs and re.search(pat, c_crumbs, re.IGNORECASE):
            sc += 22.0

        if c_head:
            m = re.search(pat, c_head, re.IGNORECASE)
            if m:
                pos_bonus = 28.0 if m.start() <= 35 else (14.0 if m.start() <= 65 else 4.0)
                sc += 38.0 + pos_bonus
                if m.start() <= 45:
                    head_matched_cats.add(cat_key)

        if c_en_head:
            m_en = re.search(pat, c_en_head, re.IGNORECASE)
            if m_en:
                pos_bonus_en = 20.0 if m_en.start() <= 40 else 8.0
                sc += 30.0 + pos_bonus_en
                if m_en.start() <= 45:
                    head_matched_cats.add(cat_key)

        if not sc and c_body and re.search(pat, c_body, re.IGNORECASE):
            sc += 14.0
        if not sc and c_en_body and re.search(pat, c_en_body, re.IGNORECASE):
            sc += 12.0

        if c_feats and re.search(pat, c_feats, re.IGNORECASE):
            sc += 15.0

        if sc > 0:
            scores[cat_key] = sc

    # قواعد حسم التضارب المنطقي السياقي (حارس الأسماء المركّبة والإكسسوارات):
    # 0) قواعد منطق الماركة والسعر وقسم الإكسسوارات
    for k_chk in list(scores.keys()):
        if _is_cat_forbidden(k_chk, brand_en=brand_en, price=price, breadcrumbs_str=c_crumbs, title_str=title):
            scores.pop(k_chk, None)
            head_matched_cats.discard(k_chk)

    full_head_txt = f"{title or ''} {en_clean}"
    # 0-ب) حارس الأسماء المركبة الشامل: الملحق/المستهلك يلغي الجهاز الأساسي فوراً (ماوس باد ≠ ماوس، ورق قلاية ≠ قلاية، فلتر قهوة ≠ ماكينة قهوة...)
    if "mouse_pad" in scores or re.search(r'ماوس\s*باد|ماوسباد|وساد[ةه]\s*(?:ماوس|فأرة|مكتب)|لوح[ةه]\s*ماوس|بساط\s*(?:ماوس|فأرة|مكتب)|مفرش\s*مكتب|حصير[ةه]\s*(?:مكتب|ماوس)|mouse\s*pad|mousepad|desk\s*(?:mat|pad)', full_head_txt, re.I):
        scores["mouse_pad"] = max(scores.get("mouse_pad", 0.0), 75.0)
        head_matched_cats.add("mouse_pad")
        scores.pop("mouse", None)
        scores.pop("gaming_mouse", None)
        head_matched_cats.discard("mouse")
        head_matched_cats.discard("gaming_mouse")
    if "ethernet_cable" in scores or re.search(r'إيثرنت|ايثرنت|\bethernet\b|\brj45\b|(?:كات|cat)\s*[5678][ae]?\b', full_head_txt, re.I):
        if "ethernet_cable" in scores or re.search(r'كابل|كيبل|سلك|cable', full_head_txt, re.I):
            scores["ethernet_cable"] = max(scores.get("ethernet_cable", 0.0), 75.0)
            head_matched_cats.add("ethernet_cable")
            scores.pop("charging_cable", None)
            head_matched_cats.discard("charging_cable")
    if "speaker" in scores and re.search(r'سبيكر|مكبر\s*صوت|\bspeaker\b|\baequr\b', full_head_txt, re.I):
        scores["speaker"] += 30.0
        scores.pop("earbuds", None)
        scores.pop("headphones", None)
    if "keyboard_mouse_combo" in scores:
        scores["keyboard_mouse_combo"] += 30.0
        for k_rm in ("mouse", "gaming_mouse", "keyboard", "gaming_keyboard"):
            scores.pop(k_rm, None)
    if "screen_protector" in scores or re.search(r'شاش[ةه]\s*حماية|واقي\s*(?:ال)?شاش[ةه]|لاصق[ةه]\s*حماية|screen\s*protector|tempered\s*glass', full_head_txt, re.I):
        for k_rm in ("gaming_monitor", "smart_tv", "smartphone", "tablet", "smartwatch"):
            scores.pop(k_rm, None)
    if re.search(r'حامل\s*(?:إضاءة|اضاءة|كاميرا|ثلاثي)|ترايبود|\btripod\b|light\s*stand', full_head_txt, re.I):
        scores.pop("camera_photo", None)
    if re.search(r'ورق\s*(?:قلاية|زبدة|خبز)|بطان[ةه]\s*(?:قلاية|سيليكون)|air\s*fryer\s*(?:liner|paper|tray|parchment)', full_head_txt, re.I):
        scores.pop("air_fryer", None)
    if re.search(r'فلتر\s*(?:قهوة|مكنسة)|أكياس\s*مكنسة|كيس\s*مكنسة|coffee\s*filter|vacuum\s*(?:bag|filter)', full_head_txt, re.I):
        scores.pop("coffee_maker", None)
        scores.pop("vacuum", None)
    if re.search(r'غطاء\s*(?:غسالة|ثلاجة|تكييف|ميكروويف)|(?:washing\s*machine|fridge|refrigerator|ac)\s*cover', full_head_txt, re.I):
        for k_rm in ("washing_machine", "refrigerator", "air_conditioner", "microwave"):
            scores.pop(k_rm, None)
    if re.search(r'ذراع\s*شاشة|حامل\s*(?:شاشة|تلفزيون)|monitor\s*(?:arm|mount|stand)|tv\s*(?:wall\s*)?mount', full_head_txt, re.I):
        scores.pop("gaming_monitor", None)
        scores.pop("smart_tv", None)
    if re.search(r'وساد[ةه]\s*(?:معصم|يد)|wrist\s*rest|\bkeycaps?\b|أغطية\s*مفاتيح', full_head_txt, re.I):
        scores.pop("keyboard", None)
        scores.pop("gaming_keyboard", None)

    # قدرة كهربائية >= 1000W أو مشترك iLock بمنافذ متعددة مستحيل يكون شاحن موبايل حائط -> مشترك كهربائي!
    if "wall_charger" in scores:
        combined_title_slug = f"{title or ''} {en_clean}"
        if re.search(r'\b[1-4]\d{3}\s*(?:وات|واط|w\b|watt)', combined_title_slug, re.I) or (
            brand_en == "iLock" and re.search(r'منافذ|مخارج|ports?|outlets?|3500|2500', combined_title_slug, re.I)
            and "plug_adapter" not in head_matched_cats
        ):
            scores.pop("wall_charger", None)
            scores["power_strip"] = max(scores.get("power_strip", 0.0), 75.0)

    # 1) التمييز الدقيق بين مشغل الوسائط TV Stick وشاشة التلفزيون الفعلية ذات المقاس الكبير (32-85 بوصة)
    has_tv_inch = bool(re.search(r'\b(?:32|40|43|50|55|58|65|70|75|85)\s*(?:بوصة|انش|إنش|inch|\")\b', f"{c_head} {c_en_head}", re.I))
    if "tv_stick" in scores and ("tv_stick" in head_matched_cats or ("smart_tv" not in head_matched_cats and not has_tv_inch)):
        scores["tv_stick"] += 40.0
        scores.pop("smart_tv", None)
    elif "smart_tv" in head_matched_cats and has_tv_inch:
        scores["smart_tv"] += 30.0
        scores.pop("tv_stick", None)

    # 2) مراوح الكمبيوتر والتبريد الاحترافي تلغي مروحة المنزل العادية
    if any(k in head_matched_cats for k in ("pc_cooler", "laptop_cooler", "phone_cooler")):
        scores.pop("fan", None)
        scores.pop("stand_fan", None)
    elif "pc_cooler" in scores and "fan" not in head_matched_cats and "stand_fan" not in head_matched_cats:
        scores.pop("fan", None)

    # 3) منشر الملابس وطاولة الكي ووحدات التخزين والغسالات يلغون تصنيف الملابس الخاطئ!
    if any(k in head_matched_cats for k in ("drying_rack", "ironing_board", "storage_organizer", "washing_machine", "detergent", "steam_iron", "appliance_stand")):
        scores.pop("clothing", None)
    elif any(k in scores for k in ("drying_rack", "ironing_board")) and "clothing" not in head_matched_cats:
        scores.pop("clothing", None)

    if "ironing_board" in head_matched_cats:
        scores["ironing_board"] += 35.0
        scores.pop("steam_iron", None)
    if "appliance_stand" in head_matched_cats:
        scores["appliance_stand"] += 35.0
        scores.pop("washing_machine", None)
        scores.pop("refrigerator", None)
        scores.pop("stand_holder", None)

    # 4) الصابون وغسول اليدين والشامبو والمنظفات في بداية العنوان يلغون تصنيف العطر (بسبب عبارات مثل: بعطر الفراولة)
    if any(k in head_matched_cats for k in ("skin_care", "hair_care", "detergent", "oral_care", "tissues", "wet_wipes", "diapers")) and "perfume" not in head_matched_cats:
        scores.pop("perfume", None)
    # 4-ب) مستحضرات البشرة والشعر والمكياج التي تحتوي على "فيتامين سي / كولاجين / بروتين" ليست مكملات غذائية فموية!
    if "supplements" in scores and any(k in scores for k in ("skin_care", "hair_care", "makeup", "body_splash")):
        if not re.search(r'كبسول|أقراص|اقراص|\bقرص\b|مكمل\s*غذائي|واي\s*بروتين|أوميجا|اوميجا|tablets?|capsules?|softgels?|gummies|whey\s*protein|dietary\s*supplement', full_head_txt, re.I):
            scores.pop("supplements", None)
            head_matched_cats.discard("supplements")
    if "wet_wipes" in head_matched_cats or "tissues" in head_matched_cats:
        scores.pop("diapers", None)

    # 5) مروحة ستاند أو عجان ستاند أو مكواة ستاند تلغي حامل الموبايل Stand Holder تماماً
    if any(k in scores for k in ("stand_fan", "fan", "stand_mixer", "steam_iron", "baby_chair", "drying_rack", "ironing_board")):
        scores.pop("stand_holder", None)

    # 6) الساعة الذكية وسوار الساعة يلغيان الموبايل والشاشة الذكية
    if "watch_strap" in scores and "watch_strap" in head_matched_cats:
        scores["watch_strap"] += 35.0
        scores.pop("smartwatch", None)
        scores.pop("smartphone", None)
    elif "smartwatch" in scores and "smartwatch" in head_matched_cats:
        scores["smartwatch"] += 30.0
        scores.pop("smartphone", None)
        scores.pop("smart_tv", None)
        scores.pop("gaming_monitor", None)

    # 7) جراب الحماية ولاصقة الشاشة والمبرد والملحقات في بداية العنوان يلغون الجهاز المتوافق معه
    for acc_k in (
        "protective_case", "screen_protector", "watch_strap", "laptop_bag", "laptop_cooler", "phone_cooler",
        "laptop_charger", "ethernet_cable", "hdmi_cable", "audio_cable", "charging_cable",
        "wall_charger", "plug_adapter", "car_charger", "wireless_charger", "stand_holder",
    ):
        if acc_k in scores and acc_k in head_matched_cats:
            scores[acc_k] += 30.0
            for dev_k in ("smartphone", "tablet", "power_bank", "laptop", "earbuds", "headphones", "smartwatch", "gaming_console", "gamepad"):
                if dev_k not in head_matched_cats:
                    scores.pop(dev_k, None)

    leading_acc = _detect_leading_accessory(title) or _detect_leading_accessory(en_slug)
    if leading_acc:
        scores[leading_acc] = scores.get(leading_acc, 0.0) + 65.0
        head_matched_cats.add(leading_acc)
        for dev_k in _DEVICE_CATS_FOR_ACCESSORY_GUARD:
            scores.pop(dev_k, None)
            head_matched_cats.discard(dev_k)

    if "ethernet_cable" in head_matched_cats:
        scores["ethernet_cable"] += 30.0
        scores.pop("charging_cable", None)
    if "plug_adapter" in head_matched_cats and "wall_charger" not in head_matched_cats:
        scores["plug_adapter"] += 25.0
        scores.pop("wall_charger", None)

    if "phone_cooler" in scores:
        scores["phone_cooler"] += 35.0
        for k_rm in ("lantern", "smartphone", "protective_case"):
            if k_rm not in head_matched_cats:
                scores.pop(k_rm, None)
    if "scooter_hoverboard" in scores:
        scores["scooter_hoverboard"] += 40.0
        for k_rm in ("earbuds", "speaker", "lantern"):
            scores.pop(k_rm, None)
    if "batteries" in scores and "batteries" in head_matched_cats:
        scores["batteries"] += 35.0
        scores.pop("power_bank", None)
        scores.pop("smartwatch", None)
    if any(k in head_matched_cats for k in ("food_chopper", "blender", "stand_mixer")):
        scores.pop("milk_frother", None)

    # 8) التمييز الدقيق بين شاحن الحائط وكابل الشحن (مسار قسم الشواحن يلغي الكابل فوراً)
    has_charger_bc = bool(re.search(r'شواحن(?:\s*رئيسية|\s*حائط|\s*جدارية)?|mains\s*chargers?|wall\s*chargers?|\bchargers\b', c_crumbs, re.I))
    if has_charger_bc and "wall_charger" in scores:
        scores["wall_charger"] = scores.get("wall_charger", 0.0) + 40.0
        scores.pop("charging_cable", None)
    elif "charging_cable" in head_matched_cats and "wall_charger" in scores:
        if not re.search(r'^\s*(?:[\w\u0600-\u06FF]+\s+)?(?:شاحن|مجموعة\s*شاحن|راس\s*شاحن|wall\s*charger|mains\s*charger|gan\s*wall)', f"{c_head} {c_en_head}", re.I):
            scores.pop("wall_charger", None)

    # 9) أجهزة الراوتر وسخانات المياه والهاردات تلغي الباور بانك والتابلت العشوائي
    if "router" in scores:
        scores.pop("power_bank", None)
    if "storage_drive" in scores:
        scores.pop("tablet", None)
        scores.pop("power_bank", None)
    if "water_heater" in scores:
        scores.pop("power_bank", None)

    # 10) التمييز الدقيق بين سماعة الأذن اللاسلكية (Earbuds) وسماعة الرأس (Over-Ear Headphones)
    if "earbuds" in scores and "earbuds" in head_matched_cats and not re.search(r'فوق\s*الأذن|على\s*الأذن|over-?ear|on-?ear|gaming\s*headset|سماعة\s*رأس\s*للألعاب', f"{c_head} {c_en_head}", re.I):
        scores["earbuds"] += 25.0
        scores.pop("headphones", None)
    elif any(k in head_matched_cats for k in ("gaming_headset", "headphones", "wired_earphones")):
        scores.pop("earbuds", None)

    # 11) القهوة سريعة التحضير/الحبيبات بدون كلمة "ماكينة/صانعة" تلغي ماكينة القهوة
    if "coffee_drink" in scores and "coffee_maker" not in head_matched_cats:
        scores.pop("coffee_maker", None)
    if "gaming_monitor" in scores and "smart_tv" in head_matched_cats:
        scores.pop("gaming_monitor", None)
    if "remote_control" in head_matched_cats:
        scores["remote_control"] = scores.get("remote_control", 0.0) + 35.0
        scores.pop("smart_tv", None)
        scores.pop("air_conditioner", None)

    return scores, head_matched_cats


# ---------------------------------------------------------------------------
# 4. استخراج المواصفات الدقيقة وبناء الاسم العربي والإنجليزي والوصف الذكي
# ---------------------------------------------------------------------------
def _extract_rich_specs(title, en_slug="", specs_text="", cat_key="", brand_en="", en_title=""):
    """يستخرج الموديل والأرقام الجوهرية المناسبة لنوع المنتج بدقة بدون حشو عشوائي."""
    en_ref = f"{en_title or ''} {re.sub(r'[-_]+', ' ', en_slug or '')}".strip()
    combined = f"{title or ''} {en_ref} {specs_text or ''}"
    primary = COMPAT_SPLIT_RE.split(title or "", maxsplit=1)[0]
    en_primary = COMPAT_SPLIT_RE.split(en_title or "", maxsplit=1)[0]
    primary_both = f"{primary} {en_primary}".strip()
    spec_ar, spec_en = [], []

    # 1. الهواتف والتابلت: الموديل + المساحة + الرام + 5G
    if cat_key in ("smartphone", "tablet"):
        model_str = None
        m_ap = re.search(r'\b(?:iPhone|iPad|آيفون|ايفون|آيباد|ايباد)\s*(Air|mini|Pro|1[1-9]e?|1[1-9]|X[SR]?|SE|\d{1,2})\s*(Pro\s*Max|Pro|Plus|mini|برو\s*ماكس|برو|بلس|ميني)?\b', combined, re.I)
        if m_ap:
            pref = "iPad" if any(x in m_ap.group(0).lower() for x in ("ipad", "آيباد", "ايباد")) else "iPhone"
            p1 = m_ap.group(1)
            p1 = p1.upper() if p1.upper() in ("SE", "XR", "XS") else p1.capitalize()
            t_raw = (m_ap.group(2) or "").lower()
            t_en = "Pro Max" if ("pro max" in t_raw or "برو ماكس" in t_raw) else ("Pro" if ("pro" in t_raw or "برو" in t_raw) else ("Plus" if ("plus" in t_raw or "بلس" in t_raw) else ("mini" if ("mini" in t_raw or "ميني" in t_raw) else "")))
            model_str = f"{pref} {p1} {t_en}".strip()

        if not model_str:
            m_sam = re.search(r'(?:Galaxy|جالكسي|جالاكسي)?\s*(?:اس\s+|إس\s+|ايه\s+|إيه\s+|ام\s+|تاب\s+)?\b(S2\d|S1\d|Z\s*(?:Fold|Flip)\s*\d*|A\d{2}s?|M\d{2}s?|Tab\s*[SA]\d+(?:\s*Lite)?)\s*(Ultra|Plus|\+|FE|الترا|ألترا|بلس)?\b', combined, re.I)
            if m_sam:
                m_core = re.sub(r'\s+', ' ', m_sam.group(1)).strip()
                if not m_core.lower().startswith("tab"):
                    m_core = m_core.upper().replace(" ", "")
                t_raw = (m_sam.group(2) or "").lower()
                t_en = "Ultra" if any(w in t_raw for w in ("ultra", "الترا", "ألترا")) else ("Plus" if any(w in t_raw for w in ("plus", "بلس", "+")) else ("FE" if "fe" in t_raw else ""))
                model_str = f"Galaxy {m_core} {t_en}".strip()

        if not model_str:
            m_xm = re.search(r'(?:Redmi\s*Note|ريدمي\s*نوت)\s*(\d{1,2}[A-Za-z]?)\s*(Pro\s*\+|Pro|Plus|برو\s*\+|برو)?', combined, re.I)
            if m_xm:
                t_raw = (m_xm.group(2) or "").lower()
                t_en = "Pro+" if ("+" in t_raw) else ("Pro" if ("pro" in t_raw or "برو" in t_raw) else "")
                model_str = f"Redmi Note {m_xm.group(1)} {t_en}".strip()

        if not model_str:
            m_other_ph = re.search(
                r'(?:(?:Redmi|ريدمي)\s*(?:Pad\s*(?:SE|Pro)?|[A-Za-z]?\d{1,2}[A-Za-z]?(?:\s*(?:Pro|Plus|Lite))?)|'
                r'(?:POCO|بوكو)\s*[XFM C]\d{1,2}\s*(?:Pro|GT)?|'
                r'(?:Reno|رينو)\s*\d{1,2}\s*(?:Pro\+?|Pro|F)?|'
                r'(?:Realme|ريلمي)\s*(?:C\d{2}[A-Za-z]?|\d{1,2}\s*(?:Pro\+?|Pro)?|Note\s*\d{1,2})|'
                r'\b(?:1[3-7]T)\s*(?:Pro)?\b|'
                r'\b(?:Hot|Note|Smart|Spark|Camon|Magic|Nova|Honor)\s*\d{1,3}\s*(?:Pro\+?|Pro|Plus|Lite)?\b)',
                combined, re.I
            )
            if m_other_ph:
                raw_m = m_other_ph.group(0)
                raw_m = re.sub(r'ريدمي', 'Redmi', raw_m)
                raw_m = re.sub(r'بوكو', 'POCO', raw_m)
                raw_m = re.sub(r'رينو', 'Reno', raw_m)
                raw_m = re.sub(r'ريلمي', 'Realme', raw_m)
                raw_m = re.sub(r'برو', 'Pro', raw_m)
                model_str = re.sub(r'\s+', ' ', raw_m).strip()

        if model_str:
            spec_ar.append(model_str)
            spec_en.append(model_str)

        if re.search(r'\b5G\b|الجيل\s*الخامس', combined, re.I):
            if "5G" not in " ".join(spec_en):
                spec_ar.append("5G")
                spec_en.append("5G")

        m_tb = re.search(r'\b([12])\s*(?:تيرا(?:بايت)?|TB)\b', combined, re.I)
        if m_tb:
            spec_ar.append(f"سعة {m_tb.group(1)}TB")
            spec_en.append(f"{m_tb.group(1)}TB")
        else:
            m_rom = re.search(r'\b(64|128|256|512)\s*(?:جيجا(?:بايت)?|GB)\b', combined, re.I)
            if m_rom:
                spec_ar.append(f"سعة {m_rom.group(1)} جيجا")
                spec_en.append(f"{m_rom.group(1)}GB")

        m_ram = re.search(r'\b(4|6|8|12|16|24)\s*(?:جيجا(?:بايت)?\s*رام|رام|GB\s*RAM)\b|(?:رام|RAM)\s*(4|6|8|12|16|24)\s*(?:جيجا|GB)?', combined, re.I)
        if m_ram:
            rv = m_ram.group(1) or m_ram.group(2)
            spec_ar.append(f"({rv} جيجا رام)")
            spec_en.append(f"({rv}GB RAM)")
        return spec_ar, spec_en

    # 2. اللابتوب (السلسلة الكاملة + المعالج + الرام + الـ SSD — يدعم العربي والإنجليزي بالكامل!)
    if cat_key == "laptop":
        m_lap = re.search(
            r'\b(IdeaPad\s*(?:Slim\s*\d*|Gaming\s*\d*|Pro\s*\d*|Flex\s*\d*|\d+)|'
            r'Vivobook\s*(?:Go\s*\d*|Pro\s*\d*|S\s*\d*|\d*)|Zenbook\s*\w*|'
            r'ThinkPad\s*[A-Z]?\d*|ThinkBook\s*\d*|LOQ\s*\d*|Legion\s*(?:Pro\s*\d*|Slim\s*\d*|\d*)|'
            r'Lenovo\s*V1[45]\b|V1[45]\s*G\d|'
            r'Inspiron\s*\d*|Vostro\s*\d*|Latitude\s*\d*|Victus\s*\d*|Pavilion\s*\w*|ProBook\s*\w*|EliteBook\s*\w*|OmniBook\s*\w*|'
            r'TUF\s*Gaming\s*[AF]?\d*|ROG\s*(?:Strix|Zephyrus)?\s*\w*|'
            r'MacBook\s*(?:Air|Pro)|Aspire\s*\d*|Nitro\s*[V5]?\s*\d*|MateBook\s*[DX]?\d*)\b|'
            r'((?:ايديا|أيديا|إيديا)\s*باد\s*(?:سليم\s*\d*|جيمنج\s*\d*|برو\s*\d*|فليكس\s*\d*|\d+)|'
            r'فيفو\s*بوك\s*\d*|زين\s*بوك\s*\d*|ثينك\s*باد\s*\w*|ثينك\s*بوك\s*\d*|انسبايرون\s*\d*|فيكتوس\s*\d*|ماك\s*بوك\s*(?:اير|برو)?)',
            combined, re.I
        )
        if m_lap:
            v = re.sub(r'\s+', ' ', (m_lap.group(1) or m_lap.group(2))).strip()
            for ar_p, en_p in (
                (r'(?:ايديا|أيديا|إيديا)\s*باد', 'IdeaPad'), (r'سليم', 'Slim'), (r'جيمنج', 'Gaming'),
                (r'برو', 'Pro'), (r'فليكس', 'Flex'), (r'فيفو\s*بوك', 'Vivobook'), (r'زين\s*بوك', 'Zenbook'),
                (r'ثينك\s*باد', 'ThinkPad'), (r'ثينك\s*بوك', 'ThinkBook'), (r'انسبايرون', 'Inspiron'),
                (r'فيكتوس', 'Victus'), (r'ماك\s*بوك', 'MacBook'), (r'اير', 'Air'),
            ):
                v = re.sub(ar_p, en_p, v)
            v = re.sub(r'\s+', ' ', v).strip()
            spec_ar.append(v)
            spec_en.append(v)
        m_cpu = re.search(
            r'\b(Core\s*Ultra\s*[579]|Core\s*i[3579](?:[\s\-]*\d{4,5}[A-Z]{0,2})?|Core\s*[357]\s*\d{3}[A-Z]?|'
            r'Ryzen\s*[3579](?:[\s\-]*\d{4}[A-Z]{0,2})?|Apple\s*M[1-5](?:\s*Pro|\s*Max)?|Celeron\s*N\d+|Intel\s*N\d{2,3})\b|'
            r'(?:كور\s*(?:ألترا|الترا)\s*([579])|كور\s*(?:آي|اي)?\s*i?([3579])(?:[\s\-]*(\d{4,5}[A-Za-z]{0,2}))?|رايزن\s*([3579])(?:[\s\-]*(\d{4}[A-Za-z]{0,2}))?)',
            combined, re.I
        )
        if m_cpu:
            if m_cpu.group(1):
                c = re.sub(r'\s+', ' ', m_cpu.group(1)).strip()
                c = re.sub(r'^(Core\s*i[3579])\s+(\d{4,5}[A-Za-z]{0,2})$', r'\1-\2', c, flags=re.I)
            elif m_cpu.group(2):
                c = f"Core Ultra {m_cpu.group(2)}"
            elif m_cpu.group(3):
                c = f"Core i{m_cpu.group(3)}" + (f"-{m_cpu.group(4).upper()}" if m_cpu.group(4) else "")
            elif m_cpu.group(5):
                c = f"Ryzen {m_cpu.group(5)}" + (f" {m_cpu.group(6).upper()}" if m_cpu.group(6) else "")
            else:
                c = ""
            if c:
                spec_ar.append(c)
                spec_en.append(c)
        m_ram = re.search(r'\b(8|12|16|24|32|64)\s*(?:GB\s*(?:DDR\d[A-Z]?\s*)?(?:RAM|Memory)|GB\s*DDR\d|جيجا(?:بايت)?\s*(?:رام|DDR\d))\b', combined, re.I)
        if m_ram:
            spec_ar.append(f"{m_ram.group(1)} جيجا رام")
            spec_en.append(f"{m_ram.group(1)}GB RAM")
        m_ssd = re.search(r'\b(256|512)\s*(?:GB\s*(?:NVMe\s*|M\.2\s*)?SSD|جيجا(?:بايت)?\s*SSD)\b|\b(1|2)\s*TB\s*SSD\b', combined, re.I)
        if m_ssd:
            if m_ssd.group(1):
                spec_ar.append(f"{m_ssd.group(1)}GB SSD")
                spec_en.append(f"{m_ssd.group(1)}GB SSD")
            else:
                spec_ar.append(f"{m_ssd.group(2)}TB SSD")
                spec_en.append(f"{m_ssd.group(2)}TB SSD")
        return spec_ar, spec_en

    # 3. مشغل الوسائط TV Stick
    if cat_key == "tv_stick":
        if re.search(r'tv\s*stick|تي\s*في\s*ستيك', combined, re.I):
            spec_ar.append("TV Stick")
        if re.search(r'\b4K\b', combined, re.I):
            spec_ar.append("4K")
            spec_en.append("4K")
        if re.search(r'2nd\s*gen|الجيل\s*الثاني', combined, re.I):
            spec_ar.append("(الجيل الثاني)")
            spec_en.append("(2nd Gen)")
        return spec_ar, spec_en

    # 4. الساعات الذكية وأساور التتبع
    if cat_key == "smartwatch":
        m_sw = re.search(r'(?:Redmi\s*Watch\s*\d+\s*(?:Lite|Active)?|Watch\s*\d+\s*(?:Active|Lite|Pro|Ultra)?|ووتش\s*\d+\s*(?:اكتيف|لايت|برو)?|ريدمي\s*(?:ووتش\s*)?\d+\s*(?:لايت|اكتيف)?|Smart\s*Band\s*\d+\s*(?:Pro|Active)?|Band\s*\d+\s*(?:Pro|Active)?|\bT800\s*(?:Ultra)?\b)', combined, re.I)
        if m_sw:
            s_val = m_sw.group(0)
            s_val = re.sub(r'ريدمي\s*(?:ووتش)?\s*', 'Redmi Watch ', s_val)
            s_val = re.sub(r'ووتش\s*', 'Watch ', s_val)
            s_val = re.sub(r'اكتيف', 'Active', s_val)
            s_val = re.sub(r'لايت', 'Lite', s_val)
            s_val = re.sub(r'برو', 'Pro', s_val)
            s_val = re.sub(r'\bt800\b', 'T800', s_val, flags=re.I)
            s_val = re.sub(r'\bultra\b', 'Ultra', s_val, flags=re.I)
            s_val = re.sub(r'\bwatch\b', 'Watch', s_val, flags=re.I)
            s_val = re.sub(r'\bband\b', 'Band', s_val, flags=re.I)
            s_val = re.sub(r'\blite\b', 'Lite', s_val, flags=re.I)
            s_val = re.sub(r'\bactive\b', 'Active', s_val, flags=re.I)
            s_val = re.sub(r'\bpro\b', 'Pro', s_val, flags=re.I)
            s_val = re.sub(r'\s+', ' ', s_val).strip()
            spec_ar.append(s_val)
            spec_en.append(s_val)
        return spec_ar, spec_en

    # 5. الشاشات والتلفزيونات
    if cat_key in ("smart_tv", "gaming_monitor"):
        m_sz = re.search(r'\b(22|24|27|32|34|40|43|50|55|58|65|70|75|85)\s*(?:بوصة|انش|إنش|inch|\")\b', combined, re.I)
        if m_sz:
            spec_ar.append(f"{m_sz.group(1)} بوصة")
            spec_en.append(f"{m_sz.group(1)}-inch")
        for res_tok in ("4K", "QLED", "OLED", "FHD"):
            if re.search(rf'\b{res_tok}\b', combined, re.I) and len(spec_en) < 3:
                spec_ar.append(res_tok)
                spec_en.append(res_tok)
        m_hz = re.search(r'\b(100|120|144|165|180|240)\s*Hz\b', combined, re.I)
        if m_hz:
            spec_ar.append(f"{m_hz.group(1)}Hz")
            spec_en.append(f"{m_hz.group(1)}Hz")
        m_tv_mod = re.search(r'\b(\d{2}[A-Z]{1,3}\d{2,4}[A-Z]{0,3})\b', combined)
        if m_tv_mod and len(spec_en) < 4:
            spec_ar.append(m_tv_mod.group(1))
            spec_en.append(m_tv_mod.group(1))
        return spec_ar, spec_en

    # 6. استخراج رقم/اسم الموديل العام (يشمل موديلات الشواحن مثل X516/Nano/Nexode والكيبوردات مثل WIN68 HE والمراوح والصوتيات)
    m_named = re.search(
        r'\b(Tapo\s*[A-Z]?\d{2,4}[A-Z]*|OneBlade|FreeClips?|FreeBuds(?:\s*SE\s*\d?)?|SpaceBuds(?:\s*Neo)?|'
        r'Galaxy\s*Buds\s*(?:\d+\s*)?(?:Pro|FE|Live|Plus)?|Redmi\s*Buds\s*\d+\s*(?:Pro|Lite|Active)?|'
        r'AirPods(?:\s*(?:Pro|Max))?(?:\s*\d)?|OpenFit(?:\s*Air)?|OpenRun(?:\s*Pro)?|NeoBuds(?:\s*Pro)?|Zeus\s*(?:H\d+)?|'
        r'Go\s*[34]|Flip\s*[56]|Charge\s*5|Select\s*\d\s*(?:Go)?|Motion\s*[A-Z]?\d{3}|Space\s*One|'
        r'Wave\s*(?:Beam|Buds|Flex|\d{3}TWS)|Tune\s*\d{3}(?:BT|NC)?|T\d{3}BT|Life\s*[APQ]\d\w*|Liberty\s*(?:Buds|\d\w*)|'
        r'R50i(?:\s*NC)?|P20i|P30i|P40i|K20i|A20i|A30i|V20i|C30i|C40i|Q20i|H30i|'
        r'WIN\s*6[08]\s*(?:HE)?|F75|F87|F99|K552|K617|K631(?:\s*Pro)?|K673(?:\s*(?:UCAL|Pro|Max))*|G102|G213|G304|G502|M711|M908|'
        r'MR120(?:\s*ARGB)?|X5\d{2}|CD\d{3}|CH-\d{3}|Nexode(?:\s*Pro)?|Zolo|Nano\s*(?:II|\d)?|Super\s*Si(?:\s*Pro)?|'
        r'OEP[\s\-]?\d{3}|OTW[\s\-]?\d{3}|OCF[\s\-]?\d{3}[A-Z]?|RMF-[A-Z0-9\-]+|Aequr\s*V\d+|'
        r'[Ff][Xx][\s\-]?\d{2,4}[A-Za-z]+|HD\d{4}(?:/\d{2})?|MG\d{4}(?:/\d{2})?|QP\d{4}(?:/\d{2})?|KM\d{4,5}[A-Z]?|'
        r'CR20(?:32|25|16)|UC\d{2}|CX\d{2}|XS[\s\-]?655|'
        r'C\d{3}[A-Z]{1,3}|TC\d{2,3}|GS\d{3}|H\d{3}|M\d{3}|VC\d{3})\b',
        f"{primary_both} {en_ref}",
        re.I,
    )
    if m_named:
        mv = re.sub(r'\s+', ' ', m_named.group(1)).strip()
        if re.match(r'^fx', mv, re.I):
            mv = "fx-" + re.sub(r'^[Ff][Xx][\s\-]*', '', mv).upper()
        elif re.match(r'^(?:R50i|P20i|P30i|P40i|K20i|A20i|A30i|V20i|C30i|C40i|Q20i|H30i)(?:\s*NC)?$', mv, re.I):
            parts_m = mv.split()
            base_m = parts_m[0][0].upper() + parts_m[0][1:-1] + "i"
            mv = f"{base_m} NC" if len(parts_m) > 1 else base_m
        elif re.match(r'^(?:OEP|OTW|OCF|HD|MG|QP|KM|TC|GS|VC|CR20|UC|CX|K552|K617|F75|F87|F99|G\d{3}|M\d{3}|MR120|X5\d{2}|CD\d{3}|CH-\d{3}|RMF-|T\d{3}BT|XS|C\d|WIN)', mv, re.I):
            mv = mv.upper()
        else:
            _casing_map = {
                "freeclip": "FreeClip", "freeclips": "FreeClips", "freebuds": "FreeBuds", "se": "SE",
                "spacebuds": "SpaceBuds", "oneblade": "OneBlade", "airpods": "AirPods",
                "galaxy": "Galaxy", "redmi": "Redmi", "openfit": "OpenFit", "openrun": "OpenRun",
                "neobuds": "NeoBuds", "fe": "FE", "lite": "Lite", "live": "Live", "active": "Active",
                "plus": "Plus", "air": "Air",
                "tapo": "Tapo", "zeus": "Zeus", "neo": "Neo", "liberty": "Liberty",
                "wave": "Wave", "beam": "Beam", "buds": "Buds", "flex": "Flex", "tune": "Tune",
                "life": "Life", "charge": "Charge", "flip": "Flip", "go": "Go", "select": "Select",
                "motion": "Motion", "space": "Space", "one": "One", "nexode": "Nexode", "zolo": "Zolo", "nano": "Nano",
                "super": "Super", "si": "Si", "pro": "Pro", "max": "Max", "ucal": "UCAL", "aequr": "Aequr",
            }
            mv = " ".join(_casing_map.get(tok.lower(), tok.upper() if re.match(r'^[A-Za-z]\d+[A-Za-z]*$', tok) else tok) for tok in mv.split())
        if mv.lower() != (brand_en or "").lower():
            spec_ar.append(mv)
            spec_en.append(mv)

    # تقنية GaN للشواحن الحديثة
    if cat_key in ("wall_charger", "laptop_charger", "power_strip") and re.search(r'\bGaN\b|نيتريد\s*الغاليوم', combined, re.I):
        if "gan" not in " ".join(spec_en).lower():
            spec_ar.append("GaN")
            spec_en.append("GaN")

    # مراوح الكمبيوتر (المقاس وعدد المراوح)
    if cat_key == "pc_cooler":
        m_mm = re.search(r'\b(120|140|240|360)\s*mm\b', combined, re.I)
        if m_mm:
            spec_ar.append(f"{m_mm.group(1)}mm")
            spec_en.append(f"{m_mm.group(1)}mm")
        if re.search(r'\btriple\s*pack\b|\b3[\s\-]*pack\b|3\s*قطع|3\s*مراوح', combined, re.I):
            spec_ar.append("(3 مراوح)")
            spec_en.append("(3-Pack)")

    # الكيبوردات (مقاس 60% / 65% / 75% / TKL)
    if cat_key in ("gaming_keyboard", "keyboard"):
        m_kb_sz = re.search(r'(?<![\d.])(60%|65%|75%|80%|\bTKL\b)', combined, re.I)
        if m_kb_sz:
            kv = m_kb_sz.group(1).upper()
            spec_ar.append(kv)
            spec_en.append(kv)

    # دقة الكاميرات الأمنية
    if cat_key == "security_camera":
        for cam_q in ("4K", "3K", "2K", "5MP", "4MP", "3MP", "1080P"):
            if re.search(rf'\b{cam_q}\b', combined, re.I) and len(spec_en) < 3:
                spec_ar.append(cam_q)
                spec_en.append(cam_q)

    # سعة اللتر / المل / الجرام / الكجم / المقاس / عدد القطع حسب الفئة
    if cat_key in ("kettle", "air_fryer", "stand_mixer", "blender", "hand_blender", "microwave", "coffee_maker", "food_chopper", "cookware", "detergent", "grocery"):
        m_lit = re.search(r'(?<![\d.])(\d{1,2}(?:\.\d)?)\s*(?:لتر|لترات|L\b|Liter)', f"{primary_both} {en_ref}", re.I)
        if m_lit and 0.2 <= float(m_lit.group(1)) <= 60:
            spec_ar.append(f"سعة {m_lit.group(1)} لتر" if cat_key not in ("detergent", "grocery") else f"{m_lit.group(1)} لتر")
            spec_en.append(f"{m_lit.group(1)}L")
        elif cat_key in ("food_chopper", "blender", "hand_blender"):
            m_ml_ch = re.search(r'\b(\d{3,4})\s*(?:مل(?:لي(?:لتر)?)?|ml\b)', f"{primary_both} {en_ref}", re.I)
            if m_ml_ch and 200 <= int(m_ml_ch.group(1)) <= 2000:
                spec_ar.append(f"سعة {m_ml_ch.group(1)} مل")
                spec_en.append(f"{m_ml_ch.group(1)}ml")

    if cat_key == "water_dispenser":
        m_taps = re.search(r'\b([23])\s*(?:حنفي[ةه]|حنفيات|صنبور|taps?|faucets?)\b', f"{primary_both} {en_ref}", re.I)
        if m_taps:
            spec_ar.append(f"{m_taps.group(1)} حنفية")
            spec_en.append(f"{m_taps.group(1)} Taps")

    if cat_key in ("washing_machine", "dishwasher", "grocery", "detergent", "supplements", "weights_fitness"):
        m_kg = re.search(r'(?<![\d.])(\d{1,3}(?:\.\d)?)\s*(?:كجم|كيلو(?:\s*جرام)?|kg\b)', primary_both, re.I)
        if m_kg:
            spec_ar.append(f"{m_kg.group(1)} كجم")
            spec_en.append(f"{m_kg.group(1)}kg")

    if cat_key in ("hair_care", "skin_care", "perfume", "body_splash", "oral_care", "grocery", "coffee_drink", "tea_drink", "supplements"):
        m_ml = re.search(r'\b(\d{2,4})\s*(?:مل(?:لي(?:لتر)?)?|ml\b)', primary_both, re.I)
        if m_ml:
            spec_ar.append(f"{m_ml.group(1)} مل")
            spec_en.append(f"{m_ml.group(1)}ml")
        else:
            m_gm = re.search(r'\b(\d{2,4})\s*(?:جم|جرام|g\b|gm\b)', primary_both, re.I)
            if m_gm:
                spec_ar.append(f"{m_gm.group(1)} جم")
                spec_en.append(f"{m_gm.group(1)}g")

    if cat_key in ("grocery", "supplements", "personal_care", "sanitary_pads", "detergent", "dinnerware", "cookware", "coffee_drink", "tea_drink"):
        m_pack = re.search(
            r'\b(\d{1,3})\s*(?:قطعة|قطعه|قطع|فوطة|فوطه|فوط|كيس|أكياس|اكياس|عبوة|عبوات|باكيت|علبة|زجاجة|قارورة|كبسولة|كبسولات|pcs\b|pieces?\b|pads?\b|liners?\b|pack\b|bars?\b|bags?\b|capsules?\b)|'
            r'(?:pack\s*of|box\s*of|set\s*of|عبوة\s*من|مجموعة\s*من)\s*(\d{1,3})\b',
            f"{primary_both} {en_ref}", re.I,
        )
        if m_pack:
            p_num = int(m_pack.group(1) or m_pack.group(2))
            if 2 <= p_num <= 200:
                u_ar = "فوطة" if cat_key == "sanitary_pads" else "قطعة"
                u_en = "Pads" if cat_key == "sanitary_pads" else "Pack"
                spec_ar.append(f"({p_num} {u_ar})")
                spec_en.append(f"({p_num} {u_en})")

    if cat_key == "diapers":
        m_dsz = re.search(r'(?:مقاس\s*(?:حفاضة\s*)?|حجم\s*\w+\s*|حديثي\s*الولادة\s*|حديثى\s*الولاده\s*|size\s*)([1-7])\b|\b([1-7])\s*-\s*\d{2}\b', primary_both, re.I)
        if m_dsz:
            sz = m_dsz.group(1) or m_dsz.group(2)
            spec_ar.append(f"مقاس {sz}")
            spec_en.append(f"Size {sz}")
        m_dcnt = re.search(r'\b(\d{2,3})\s*(?:حفاضة|حفاضه|قطعة|قطعه|diapers?|count)\b|\b[1-7]\s*-\s*(\d{2,3})\b', primary_both, re.I)
        if m_dcnt:
            cnt = m_dcnt.group(1) or m_dcnt.group(2)
            spec_ar.append(f"({cnt} حفاضة)")
            spec_en.append(f"({cnt} Count)")

    if cat_key == "tissues":
        m_tcnt = re.search(r'\b(\d{1,4})\s*(?:منديل|بكرة|لفة|رول|قطعة|sheets?|rolls?)\b', primary_both, re.I)
        if m_tcnt:
            val = m_tcnt.group(1)
            unit_ar = "بكرة" if any(u in m_tcnt.group(0).lower() for u in ("بكرة", "لفة", "رول", "roll")) else "منديل"
            unit_en = "Rolls" if unit_ar == "بكرة" else "Sheets"
            spec_ar.append(f"({val} {unit_ar})")
            spec_en.append(f"({val} {unit_en})")

    if cat_key == "drying_rack":
        m_tiers = re.search(r'\b([234])\s*(?:أدوار|ادوار|طوابق|مستويات|tier|level)', primary_both, re.I)
        if m_tiers:
            spec_ar.append(f"{m_tiers.group(1)} أدوار")
            spec_en.append(f"{m_tiers.group(1)}-Tier")

    if cat_key in ("stand_fan", "fan"):
        m_fsz = re.search(r'\b(14|16|18|20|26|30)\s*(?:بوصة|انش|inch)\b|\b(40|45|50)\s*(?:سم|cm)\b', primary_both, re.I)
        if m_fsz:
            if m_fsz.group(1):
                spec_ar.append(f"مقاس {m_fsz.group(1)} بوصة")
                spec_en.append(f"{m_fsz.group(1)}-inch")
            else:
                spec_ar.append(f"مقاس {m_fsz.group(2)} سم")
                spec_en.append(f"{m_fsz.group(2)}cm")

    # القدرة بالوات للأجهزة الكهربائية والشواحن والكابلات فقط
    if cat_key in (
        "power_bank", "wall_charger", "car_charger", "wireless_charger", "laptop_charger",
        "charging_cable", "power_strip", "kettle", "air_fryer", "stand_mixer", "blender", "hand_blender",
        "food_chopper", "microwave", "coffee_maker", "steam_iron", "steam_cleaner", "vacuum",
        "hair_styler", "hair_dryer", "speaker", "soundbar", "sandwich_maker", "electric_stove", "phone_cooler", "tools",
    ):
        m_w = re.search(r'(?<![A-Za-z0-9])(\d{1,4})\s*(?:وات|واط|W\b|Watt)', f"{primary_both} {en_ref}", re.I)
        if m_w and 5 <= int(m_w.group(1)) <= 3500:
            w_val = int(m_w.group(1))
            if not (cat_key == "power_bank" and w_val < 15):
                spec_ar.append(f"{w_val}W")
                spec_en.append(f"{w_val}W")

    if cat_key == "power_bank":
        m_mah = re.search(r'(\d{4,6})\s*(?:مللي\s*أمبير|مللي\s*امبير|mAh\b)', combined.replace(",", ""), re.I)
        if m_mah:
            spec_ar.append(f"سعة {m_mah.group(1)}mAh")
            spec_en.append(f"{m_mah.group(1)}mAh")

    if cat_key in ("power_strip", "usb_hub", "wall_charger", "car_charger", "plug_adapter"):
        m_ports = re.search(r'\b(\d{1,2})\s*(?:منافذ|مخارج|مخرج|مداخل|ports?|outlets?|way)\b', primary_both, re.I)
        if m_ports and 2 <= int(m_ports.group(1)) <= 16:
            p_cnt = m_ports.group(1)
            spec_ar.append(f"{p_cnt} منافذ")
            spec_en.append(f"{p_cnt}-Port")
        else:
            # اكتشاف صيغة (1x USB-A 1x USB-C) في لغة واحدة فقط لمنع مضاعفة العدد عند وجود عنوانين!
            usb_x_counts = [int(x) for x in re.findall(r'\b(\d)\s*x\s*USB(?:\s*-\s*[AC])?\b', en_primary, re.I)]
            if not usb_x_counts:
                usb_x_counts = [int(x) for x in re.findall(r'\b(\d)\s*x\s*USB(?:\s*-\s*[AC])?\b', primary, re.I)]
            if len(usb_x_counts) >= 2 and 2 <= sum(usb_x_counts) <= 8:
                tot_p = sum(usb_x_counts)
                spec_ar.append(f"{tot_p} منافذ")
                spec_en.append(f"{tot_p}-Port")
            elif re.search(r'\bdual[\s\-]*port\b|منفذين|مخرجين|ثنائي\s*المنفذ', primary_both, re.I):
                spec_ar.append("2 منافذ")
                spec_en.append("2-Port")

    if cat_key == "ethernet_cable":
        m_cat = re.search(r'\b(Cat\s*[5678][ae]?)\b', combined, re.I)
        if m_cat:
            cv = re.sub(r'\s+', '', m_cat.group(1)).capitalize()
            spec_ar.append(cv)
            spec_en.append(cv)

    if cat_key in ("charging_cable", "audio_cable", "hdmi_cable", "ethernet_cable", "power_strip"):
        max_len_m = 5.0 if cat_key in ("charging_cable", "audio_cable") else (15.0 if cat_key in ("hdmi_cable", "power_strip") else 30.0)
        m_len = re.search(r'(?<![\d.])(\d{1,2}(?:\.\d)?)\s*(?:متر|م(?:\s|$)|m(?:\s|$)|meter)', primary_both, re.I)
        if m_len and 0.2 <= float(m_len.group(1)) <= max_len_m:
            spec_ar.append(f"طول {m_len.group(1)}م")
            spec_en.append(f"{m_len.group(1)}m")
        if cat_key == "charging_cable" and re.search(r'usb-?c|type-?c|تايب\s*سي|نوع\s*سي', primary_both, re.I):
            if "USB-C" not in " ".join(spec_en):
                spec_ar.append("USB-C")
                spec_en.append("USB-C")

    # وحدات التخزين والهاردات والفلاشات (SSD / HDD / Flash Drive / MicroSD)
    if cat_key == "storage_drive":
        m_mod = re.search(r'\b(T300S|T5|T7\s*(?:Shield)?|T9|Extreme\s*(?:Pro)?|E61|E81|Crucial\s*X\d+|ArmorATD|Canvio|My\s*Passport|Elements|Plus\s*Slim|Bar\s*Plus|Ultra\s*Dual|DataTraveler|EVO\s*Plus|Ultra\s*Plus|SN\d{3,4})\b', combined, re.I)
        if m_mod:
            spec_ar.append(m_mod.group(0).strip())
            spec_en.append(m_mod.group(0).strip())
        m_tb = re.search(r'\b([1-8])\s*(?:تيرا(?:بايت)?|TB)\b', combined, re.I)
        if m_tb:
            spec_ar.append(f"سعة {m_tb.group(1)}TB")
            spec_en.append(f"{m_tb.group(1)}TB")
        else:
            m_gb = re.search(r'\b(32|64|128|256|512|960)\s*(?:جيجا(?:بايت)?|GB)\b', combined, re.I)
            if m_gb:
                spec_ar.append(f"سعة {m_gb.group(1)} جيجا")
                spec_en.append(f"{m_gb.group(1)}GB")
        m_spd = re.search(r'\b(\d{3,4})\s*(?:MB/s|ميجابايت/ثانية|ميجابايت)\b', combined, re.I)
        if m_spd:
            spec_ar.append(f"بسرعة {m_spd.group(1)}MB/s")
            spec_en.append(f"up to {m_spd.group(1)}MB/s")

    # سخانات المياه المنزلية (غاز / كهرباء / فوري)
    if cat_key == "water_heater":
        if re.search(r'غاز|gas', combined, re.I):
            spec_ar.append("غاز")
            spec_en.append("Gas")
        elif re.search(r'كهربائ?ي?|electric', combined, re.I):
            spec_ar.append("كهربائي")
            spec_en.append("Electric")
        elif re.search(r'فوري|instant|tankless', combined, re.I):
            spec_ar.append("فوري")
            spec_en.append("Instant Tankless")

        m_liters = re.search(r'\b(5|6|10|15|20|30|40|50|60|80|100)\s*(?:لتر|L(?:iter)?)\b', combined, re.I)
        if m_liters:
            spec_ar.append(f"سعة {m_liters.group(1)} لتر")
            spec_en.append(f"{m_liters.group(1)} Liter")

        if re.search(r'بدون\s*مدخنة|without\s*chimney', combined, re.I):
            spec_ar.append("بدون مدخنة")
            spec_en.append("without Chimney")
        elif re.search(r'بمدخنة|with\s*chimney', combined, re.I):
            spec_ar.append("بمدخنة")
            spec_en.append("with Chimney")
        elif re.search(r'ديجيتال|digital', combined, re.I):
            spec_ar.append("ديجيتال")
            spec_en.append("Digital")

    # أجهزة الراوتر والشبكات وموزعات الواي فاي والمقويات
    if cat_key == "router":
        m_rmodel = re.search(r'\b(TL-MR\d+|TL-WR\d+|Archer\s*[A-Z]?\d+|Deco\s*[A-Z]?\d+|MW\d+|RE\d+|Halo\s*[HS]\d+)\b', combined, re.I)
        if m_rmodel:
            rmod = m_rmodel.group(1).upper()
            spec_ar.append(rmod)
            spec_en.append(rmod)

        if re.search(r'متنقل|محمول|portable|travel|pocket|mifi', combined, re.I):
            spec_ar.append("متنقل")
            spec_en.append("Portable")

        if re.search(r'\b5G\b', combined, re.I):
            spec_ar.append("5G")
            spec_en.append("5G")
        elif re.search(r'\b4G(?:\s*LTE)?\b|lte', combined, re.I):
            spec_ar.append("4G LTE")
            spec_en.append("4G LTE")

        if re.search(r'wifi\s*6|واي\s*فاي\s*6', combined, re.I):
            spec_ar.append("WiFi 6")
            spec_en.append("WiFi 6")
        elif re.search(r'dual\s*band|ثنائي\s*النطاق', combined, re.I):
            spec_ar.append("Dual Band")
            spec_en.append("Dual Band")

        m_mbps = re.search(r'\b(300|600|750|1200|1800|3000)\s*(?:Mbps|ميجابت|ميجابايت)\b', combined, re.I)
        if m_mbps:
            spec_ar.append(f"سرعة {m_mbps.group(1)}Mbps")
            spec_en.append(f"{m_mbps.group(1)}Mbps")

    # إضافة الهدف المتوافق معه باختصار أنيق للجرابات ولاصقات الشاشة والأساور فقط
    if cat_key in ("protective_case", "screen_protector", "watch_strap"):
        parts = COMPAT_SPLIT_RE.split(title or "", maxsplit=1)
        if len(parts) > 1:
            compat_tail = parts[1].strip()
            compat_words = [w for w in re.sub(r'[^\w\u0600-\u06FF\s\+\-]', ' ', compat_tail).split() if w.lower() not in ("من", "مع", "لون", "ماركة")][:4]
            if compat_words:
                short_compat = " ".join(compat_words)
                spec_ar.append(f"(متوافق مع {short_compat})")

    return spec_ar, spec_en


_DANGLING_AR_WORDS = {
    "من", "مع", "في", "على", "إلى", "الى", "عن", "بـ", "لـ", "او", "أو", "و",
    "مزود", "مزودة", "مصنوع", "مصنوعة", "قابلة", "قابل", "متعدد", "متعددة", "ذات", "ذو", "بها", "خاصية",
    "لتخزين", "لحفظ", "لتنظيف", "للاستخدام", "مقاس", "بحجم", "بسعة", "بقوة", "بطول", "بوزن",
    "لون", "بلون", "موديل", "عدد", "مناسب", "مناسبة", "متوافق", "متوافقة", "مصمم", "مصممة",
    "عبوة", "طقم", "مجموعة", "بدون", "عالي", "عالية", "فائق", "فائقة",
}

_AR_UNIT_NEXT_WORDS = {
    "قطعة", "قطعه", "قطع", "كيس", "أكياس", "اكياس", "جم", "جرام", "مل", "لتر", "كجم", "كيلو",
    "سم", "مم", "متر", "وات", "واط", "بوصة", "حنفية", "حنفيات", "أدوار", "ادوار", "علبة", "عبوة", "باكيت", "زجاجة",
}

def _ascii_fold_compact(s):
    import unicodedata
    nf = unicodedata.normalize("NFKD", str(s or ""))
    no_acc = "".join(ch for ch in nf if not unicodedata.combining(ch))
    return re.sub(r'[^a-z0-9]', '', no_acc.lower())


def _dedupe_brand_prefix(text, brand_en=""):
    """يمنع تكرار اسم الماركة في بداية العنوان الإنجليزي حتى مع اختلاف المسافات/الشرط/الهمزات (مثل La Roche-Posay LA ROCHE POSAY أو L'Oreal Paris L’Oréal Paris)."""
    if not text or not brand_en:
        return text
    s = str(text).strip()
    s = re.sub(r'^\s*\[([^\]]{2,30})\]\s*', r'\1 ', s).strip()
    b_compact = _ascii_fold_compact(brand_en)
    if len(b_compact) < 2:
        return s
    toks = s.split()
    # فحص ما إذا كانت أول 1..4 كلمات هي نفس الماركة (مع احتمال تكرارها مرتين متتاليتين)
    for k in (4, 3, 2, 1):
        if len(toks) >= k:
            head_c = _ascii_fold_compact(" ".join(toks[:k]))
            if head_c == b_compact:
                rest_toks = toks[k:]
                # لو تكررت الماركة مرة ثانية مباشرة بعدها نحذف التكرار الثاني أيضاً!
                for k2 in (4, 3, 2, 1):
                    if len(rest_toks) >= k2 and _ascii_fold_compact(" ".join(rest_toks[:k2])) == b_compact:
                        rest_toks = rest_toks[k2:]
                        break
                rest = " ".join(rest_toks).lstrip(" -—:;,.")
                return f"{brand_en} {rest}".strip() if rest else brand_en
    s_compact = _ascii_fold_compact(s)
    if b_compact not in s_compact:
        return f"{brand_en} {s}".strip()
    return s


def _title_contains_brand(text, brand_en):
    """يتحقق هل الماركة مذكورة بالفعل في العنوان (سواء بالإنجليزية أو بأي كتابة عربية معروفة أو هيكل صوتي مطابق) لمنع تكرارها."""
    if not text or not brand_en:
        return False
    b_low = brand_en.lower().strip()
    if not b_low:
        return False
    t_low = text.lower()
    if re.search(rf'(?:^|[\s\-—,/(\[])({re.escape(b_low)})(?:$|[\s\-—,/)\]])', t_low):
        return True
    b_comp = _ascii_fold_compact(b_low)
    t_comp = _ascii_fold_compact(t_low)
    if len(b_comp) >= 4 and b_comp in t_comp:
        return True
    t_norm = norm_ar_token(text)
    for ar_k, en_v in RAW_BRAND_EN_MAP.items():
        if en_v.lower() == b_low and re.search(r'[\u0600-\u06FF]', ar_k):
            kn = norm_ar_token(ar_k)
            if kn and re.search(r'(?:^|\s)' + re.escape(kn) + r'(?:\s|$)', t_norm):
                return True
    # مطابقة الهيكل الصوتي للكلمات العربية في العنوان مع اسم الماركة الإنجليزي (يمنع تكرار مثلاً: كيرفري ... — Carefree أو روت تو اند ... — Root To End)
    b_skel = _phonetic_skeleton(brand_en)
    if b_skel and len(b_skel) >= 3:
        ar_words = [w for w in t_norm.split() if len(w) >= 2]
        for idx_w in range(len(ar_words)):
            for span in (1, 2, 3):
                if idx_w + span <= len(ar_words):
                    phrase_skel = _phonetic_skeleton(" ".join(ar_words[idx_w:idx_w + span]))
                    if phrase_skel == b_skel or (len(b_skel) >= 4 and phrase_skel[:4] == b_skel[:4]):
                        return True
    if b_low in ("camay", "kemei") and re.search(r'(?:^|\s)كامي(?:\s|$)', t_norm):
        return True
    if b_low == "ni fo" and re.search(r'(?:^|\s)ني\s*فو(?:\s|$)', t_norm):
        return True
    return False


_AR_CLAUSE_FLUFF_RE = re.compile(
    r'^(?:مثالي[ةه]?\s*ل|مناسب[ةه]?\s*ل|هدية\s*(?:مثالية|رائعة)|متعدد(?:ة)?\s*الاستخدامات|'
    r'قد\s*تختلف\s*(?:العبوة|الألوان|الشكل)|مقاسات?\s*معيارية|ضمان\s*(?:عام|سنة|سنتين|وكيل)|'
    r'جودة\s*عالية|سهل\s*الاستخدام|مريح\s*للغاية|تصميم\s*(?:عصري|أنيق|مريح)|'
    r'أصلي\s*100|اصلي\s*100|شحن\s*مجاني|توصيل\s*سريع)',
    re.IGNORECASE,
)

_EN_CLAUSE_FLUFF_RE = re.compile(
    r'^(?:ideal\s+for|perfect\s+(?:for|gift)|great\s+for|suitable\s+for|easy\s+to\s+|'
    r'compatible\s+with|for\s+(?:pc|mac|home|office|work|gaming|men|women|kids|travel|home\s*&\s*office)|'
    r'package\s+may\s+vary|color\s+may\s+vary|gift\s+for|warranty|anti-?ghosting|plug\s*(?:&|and)\s*play)',
    re.IGNORECASE,
)


def _trim_at_word_boundary(text, max_len, is_ar=True):
    s = re.sub(r'\s+', ' ', (text or "")).strip(" -—,:;.|/،؛")
    if len(s) <= max_len:
        return s
    cut = s[:max_len].rsplit(" ", 1)[0].strip(" -—,:;.|/،؛")
    if not cut:
        cut = s[:max_len].strip()
    if is_ar:
        norm_dangling = {norm_ar_token(d) for d in _DANGLING_AR_WORDS} | {
            norm_ar_token(w) for w in (
                "من", "مع", "في", "على", "إلى", "الى", "و", "أو", "او", "ذو", "ذات",
                "خاصة", "بجهاز", "لهاتف", "متوافق", "متوافقة", "بـ", "لـ",
                "بمفاتيح", "بقاعدة", "بتقنية", "بقوة", "بسعة", "بدقة", "بمعدل",
                "بنظام", "بشاشة", "بإضاءة", "باضاءة", "بألوان", "بالوان", "بمقاس", "بوزن", "بطول", "بسمك",
                "جميع", "انواع", "أنواع", "لنوع", "لزيادة", "ومستخرج", "تتميز", "بقدرتها", "الفائقة",
            )
        }
        toks = cut.split()
        while len(toks) > 2 and (norm_ar_token(toks[-1]) in norm_dangling or toks[-1] in ("-", "—", "+", "×")):
            toks.pop()
        cut = " ".join(toks).strip(" -—,:;.|/،؛")
    else:
        toks = cut.split()
        while len(toks) > 2 and toks[-1].lower().strip(",.;:-") in ("for", "with", "and", "or", "in", "to", "of", "by", "the", "a", "an", "&", "-"):
            toks.pop()
        cut = " ".join(toks).strip(" -—,:;.|/")
    # إزالة أي قوس مفتوح غير مغلق في نهاية العنوان بعد الاقتطاع (مثل "(30ml")
    if cut.count("(") > cut.count(")"):
        last_open = cut.rfind("(")
        cut = (cut[:last_open] + " " + cut[last_open + 1:]).strip()
    if cut.count("[") > cut.count("]"):
        last_open_b = cut.rfind("[")
        cut = (cut[:last_open_b] + " " + cut[last_open_b + 1:]).strip()
    return re.sub(r'\s+', ' ', cut).strip(" -—,:;.|/،؛")


def _smart_clean_ar_title(title, brand_en="", extra_specs_ar=None, max_len=84):
    """
    ينظف العنوان العربي الحقيقي للمنتج مع الحفاظ الكامل على هويته وموديله ومواصفاته (Real-Title-First V3):
    - يزيل التكرارات والحشو التسويقي وعبارات التملص (قد تختلف العبوة) دون حذف نوع المنتج أو موديله.
    - لا يحقن الماركة وسط الجملة أبداً ولا يكررها إذا كانت مكتوبة بالفعل بالعربي أو الإنجليزي.
    - لا يقص الكلمات العربية من المنتصف ولا يترك حروف جر معلقة.
    """
    t = re.sub(r'[\u200b-\u200f\ufeff]', '', str(title or ""))
    t = re.sub(r'\s+', ' ', t).strip()
    if not t:
        return ""

    # 1. إصلاحات شائعة لعناوين نون وأمازون مصر
    t = re.sub(r'^\s*متوافق(?:ة)?\s*مع\s+(?=(?:واقي|شاش[ةه]\s*حماية|لاصق[ةه]|جراب|كفر|حافظة|سوار))', '', t)
    t = re.sub(r'\bواقي\s*شاش[ةه]\s+متوافق\s+مع\s+واقي\s*(?:ال)?شاش[ةه]\s*', 'واقي شاشة ', t)
    t = re.sub(r'(\d+)\s+م(?=\s+(?:لوفة|لوفه|للاستحمام|شاور|غسول|شامبو|كريم|سيروم|زيت|بخاخ|اسبراي|مع|من|لل))', r'\1 مل', t)
    t = re.sub(r'(?:قد\s*تختلف\s*(?:العبوة|الألوان|الالوان|الشكل)[^،,|—]*)', '', t)
    t = re.sub(r'\s*لنوع\s*البشرة\s*(?:كل|عادية|جميع|دهنية|جافة|مختلطة)?\b', '', t)
    t = re.sub(r'\s*اوف\s*جوسيهون\b', '', t)
    t = re.sub(r'(?:أصلي|اصلي)\s*100%?', '', t)
    t = re.sub(r'\bار\s*جي\s*بي\b|\bآر\s*جي\s*بي\b', 'RGB', t)
    t = re.sub(r'\b(?:دي\s*ال\s*3)\b', 'DL3', t)

    # الاحتفاظ بالمعلومات المهمة داخل الأقواس مثل (12 قطعة) أو (الجيل الثاني) أو (50 جم)
    def _keep_useful_parens(m):
        inner = m.group(1).strip()
        if re.search(r'(?:\d+\s*(?:قطعة|قطعه|قطع|جم|جرام|مل|لتر|كجم|سم|متر|مم|وات|واط|عبوة|باكيت|كيس|بوصة|انش|مفتاح)|الجيل\s*(?:الأول|الاول|الثاني|الثالث|الرابع)|2nd|3rd|4th|\d+(?:GB|TB|Hz|W|mAh))', inner, re.I):
            return f" ({inner}) "
        return " "
    t = re.sub(r'[\(\[\{]([^\)\]\}]*)[\)\]\}]', _keep_useful_parens, t)
    t = re.sub(r'\s+', ' ', t).strip()

    # 2. تقسيم الجُمل وتجميع الجُمل المفيدة (بدون القص الأعمى عند 8 كلمات)
    raw_clauses = [c.strip(" -—,:;.|/،؛") for c in re.split(r'\s*(?:،|,|\||—|–|؛|\s-\s)\s*', t) if c.strip(" -—,:;.|/،؛")]
    if not raw_clauses:
        raw_clauses = [t]

    picked_parts = []
    cur_len = 0
    for idx, cl in enumerate(raw_clauses):
        if idx > 0 and _AR_CLAUSE_FLUFF_RE.match(cl):
            continue
        # إزالة تكرار نفس الكلمة/العبارة في بداية العنوان (مثل: "لوحة ماوس كبيرة لوحة ماوس ألعاب كبيرة" أو "فريش خلاط فريش شبح")
        cl_toks = cl.split()
        if len(cl_toks) >= 4:
            # تكرار عبارة من كلمتين (مثل "لوحة ماوس ... لوحة ماوس")
            for k_span in (3, 2):
                if len(cl_toks) >= k_span * 2:
                    p1 = [norm_ar_token(x) for x in cl_toks[:k_span]]
                    for j in range(k_span, min(len(cl_toks) - k_span + 1, k_span + 3)):
                        p2 = [norm_ar_token(x) for x in cl_toks[j:j + k_span]]
                        if p1 == p2 and all(p1):
                            cl_toks = cl_toks[j:]
                            break
            # تكرار أول كلمة (الماركة) بعد كلمة واحدة (مثل: "فريش خلاط فريش شبح" -> "خلاط فريش شبح")
            if len(cl_toks) >= 3 and norm_ar_token(cl_toks[0]) == norm_ar_token(cl_toks[2]) and len(cl_toks[0]) >= 3:
                cl_toks = cl_toks[1:]
        cl = " ".join(cl_toks)

        if idx == 0:
            picked_parts.append(cl)
            cur_len = len(cl)
        elif cur_len < 58 and (cur_len + len(cl) + 2) <= max_len + 12:
            picked_parts.append(cl)
            cur_len += len(cl) + 2
        elif cur_len < 42:
            picked_parts.append(cl)
            cur_len += len(cl) + 2
            break
        else:
            break

    res = "، ".join(picked_parts)
    # إزالة الحشو اللفظي العام فقط في نهاية أو حواف الجملة
    res = re.sub(r'\s+', ' ', res).strip(" -—,:;.|/،؛")

    # 3. قص آمن عند حدود الكلمات بدون قطع أي كلمة أو ترك حرف جر معلق
    res = _trim_at_word_boundary(res, max_len=max_len, is_ar=True)

    # 4. إضافة الماركة فقط لو كانت غائبة تماماً عن العنوان العربي (لا تكرار أبداً ولا حقن وسط الجملة!)
    if brand_en and not _title_contains_brand(res, brand_en):
        suffix = f" — {brand_en}"
        if len(res) + len(suffix) <= max_len + 4:
            res = res + suffix
        else:
            res = _trim_at_word_boundary(res, max_len=max_len - len(suffix), is_ar=True) + suffix

    return res[:88].strip(" -—,:;.|/،؛")


def _clean_natural_ar_fallback(title, brand_en="", extra_specs_ar=None):
    return _smart_clean_ar_title(title, brand_en=brand_en, extra_specs_ar=extra_specs_ar, max_len=84)


_EN_TYPO_FIXES = {
    "frezzer": "Freezer",
    "frezer": "Freezer",
    "stwatch": "Smartwatch",
    "smartwtch": "Smartwatch",
    "earphon": "Earphone",
    "headphon": "Headphone",
    "refrigrator": "Refrigerator",
    "refregirator": "Refrigerator",
    "blutooth": "Bluetooth",
    "wirless": "Wireless",
    "chargar": "Charger",
    "freeclip": "FreeClip",
    "onkuma": "Onikuma",
}

_EN_SEO_FLUFF = {
    "groundbreaking", "aesthetic", "feather", "featherlight", "wearing", "revolutionary",
    "amazing", "best", "authentic", "ultimate", "perfect", "newest", "latest", "upgraded",
    "frz", "ref", "stylish", "elegant", "ergonomic", "comfortable",
    "high-quality", "heavy-duty", "premium", "luxury", "superb", "awesome",
}

def _strip_en_seo_fluff(words):
    """ينظف الكلمات التسويقية العشوائية وأخطاء الإملاء الشائعة في عناوين المتاجر."""
    cleaned = []
    for raw_w in words:
        wl = raw_w.lower().strip(",.;:")
        if not wl:
            continue
        if wl in _EN_TYPO_FIXES:
            w_out = _EN_TYPO_FIXES[wl]
        elif wl in _EN_SEO_FLUFF and len(cleaned) >= 2:
            continue
        else:
            w_out = raw_w
        if not cleaned or cleaned[-1].lower() != w_out.lower():
            cleaned.append(w_out)
    return cleaned


def _clean_en_official_title(en_title, brand_en="", max_len=84):
    """ينظف العنوان الإنجليزي الرسمي للمتجر بذكاء (Real-Title-First V3) فيحافظ على الموديل والمواصفات الأساسية بدون حشو SEO."""
    if not en_title:
        return ""
    s = re.sub(r'[\u200b-\u200f\ufeff]', '', str(en_title))
    s = re.sub(r'[\u0600-\u06FF]+', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    if len(s) < 5:
        return ""
    clauses = [c.strip(" ,.-—|") for c in re.split(r'\s*(?:\||–|—|\s-\s|,)\s*', s) if c.strip(" ,.-—|")]
    if not clauses:
        return ""
    picked = []
    cur_len = 0
    for idx, cl in enumerate(clauses):
        if idx > 0 and _EN_CLAUSE_FLUFF_RE.match(cl):
            continue
        cl_clean = " ".join(_strip_en_seo_fluff(cl.split()))
        if not cl_clean:
            continue
        if idx == 0:
            picked.append(cl_clean)
            cur_len = len(cl_clean)
        elif cur_len < 54 and (cur_len + len(cl_clean) + 2) <= max_len:
            picked.append(cl_clean)
            cur_len += len(cl_clean) + 2
        else:
            break
    out = ", ".join(picked).strip(" ,.-—|")
    if not out:
        return ""
    out = _dedupe_brand_prefix(out, brand_en)
    out = _trim_at_word_boundary(out, max_len=max_len, is_ar=False)
    return out


def _clean_en_slug_title(en_slug, brand_en=""):
    if not en_slug:
        return ""
    s = en_slug.strip()
    if "://" in s:
        m_noon = re.search(r'noon\.com/[a-z]{2,5}-en/([^/?#]+)/[A-Z0-9]{8,}/p', s, re.I)
        m_amz = re.search(r'amazon\.[a-z.]+/(?:-/en/)?([^/?#]+)/dp/[A-Z0-9]{10}', s, re.I)
        if m_noon:
            s = m_noon.group(1)
        elif m_amz and not re.search(r'%[0-9A-F]{2}', m_amz.group(1), re.I):
            s = m_amz.group(1)
        else:
            return ""
    s = re.sub(r'[-_]+', ' ', s).strip()
    if not s or re.search(r'[\u0600-\u06FF]', s):
        return ""
    words = _strip_en_seo_fluff(s.split())[:10]
    while words and words[-1].lower() in ("for", "with", "and", "or", "in", "to", "of", "by", "the", "a", "an"):
        words.pop()
    titled = []
    for w in words:
        if w in _EN_TYPO_FIXES.values():
            titled.append(w)
        elif w.upper() in ("USB", "HDMI", "LED", "LCD", "QLED", "OLED", "UHD", "FHD", "HD", "ANC", "ENC", "TWS", "RGB", "ARGB", "PWM", "SSD", "RAM", "5G", "4K", "3K", "2K", "PD", "GAN", "VA", "IPS", "QHD", "WQHD"):
            titled.append(w.upper())
        elif re.match(r'^\d+(?:gb|tb|mah|w|l|ml|kg|hz|mp|mm|cm)$', w, re.I):
            titled.append(w.upper().replace("MAH", "mAh").replace("ML", "ml").replace("KG", "kg").replace("HZ", "Hz").replace("MM", "mm").replace("CM", "cm"))
        else:
            titled.append(w.capitalize())
    out = " ".join(titled)
    out = _dedupe_brand_prefix(out, brand_en)
    return _trim_at_word_boundary(out, max_len=84, is_ar=False)


# أزواج الفئات المتعارضة مادياً بصورة قاطعة (تُستخدم لاكتشاف الترجمة العربية التالفة على أمازون دون إفساد العناوين الصحيحة)
_STRICT_INCOMPATIBLE_CAT_PAIRS = {
    frozenset(("wall_charger", "charging_cable")),
    frozenset(("wall_charger", "power_strip")),
    frozenset(("ethernet_cable", "charging_cable")),
    frozenset(("mouse_pad", "mouse")),
    frozenset(("mouse_pad", "gaming_mouse")),
    frozenset(("speaker", "earbuds")),
    frozenset(("speaker", "headphones")),
    frozenset(("protective_case", "smartphone")),
    frozenset(("protective_case", "tablet")),
    frozenset(("protective_case", "earbuds")),
    frozenset(("protective_case", "smartwatch")),
    frozenset(("screen_protector", "smartphone")),
    frozenset(("screen_protector", "tablet")),
    frozenset(("screen_protector", "smartwatch")),
    frozenset(("screen_protector", "gaming_monitor")),
    frozenset(("screen_protector", "smart_tv")),
    frozenset(("watch_strap", "smartwatch")),
    frozenset(("laptop_bag", "laptop")),
    frozenset(("laptop_cooler", "laptop")),
    frozenset(("laptop_charger", "laptop")),
    frozenset(("coffee_drink", "coffee_maker")),
    frozenset(("ironing_board", "steam_iron")),
    frozenset(("appliance_stand", "washing_machine")),
    frozenset(("appliance_stand", "refrigerator")),
    frozenset(("tv_stick", "smart_tv")),
    frozenset(("remote_control", "smart_tv")),
    frozenset(("usb_hub", "stationery")),
    frozenset(("usb_hub", "tools")),
}

# الفئات الواسعة (مُحتفظ بها للتوافق الخلفي مع أي استيراد خارجي)
_BROAD_CATEGORIES_KEEP_TITLE = {
    "grocery", "supplements", "cookware", "dinnerware", "clothing", "shoes",
    "skin_care", "hair_care", "personal_care", "makeup", "sanitary_pads",
    "body_splash", "women_accessories", "detergent", "car_care",
    "tools", "toys", "home_decor", "storage_organizer", "furniture", "stationery",
    "tea_drink", "coffee_drink", "perfume", "oral_care", "kitchen_tools",
    "baby_gear", "pet_supplies", "weights_fitness",
}

def analyze_product(
    title,
    brand=None,
    features=None,
    extra_desc=None,
    en_slug=None,
    breadcrumbs=None,
    specs=None,
    image_url=None,
    price=None,
    use_vision=True,
    allow_network_translate=True,
    product_url=None,
    en_title=None,
    en_brand=None,
    en_breadcrumbs=None,
):
    """
    المحلل الذكي ثنائي اللغة (Real-Title-First Bilingual Intelligence V3):
    - يحتفظ دائماً بهوية المنتج الحقيقية (موديله ومقاسه ومواصفاته) ولا يستبدل العنوان أبداً بقالب قسم عام خاطئ
      (فلا يتحول ماوس باد إلى "ماوس كمبيوتر"، ولا كابل Cat8 إلى "كابل شحن"، ولا لابتوب IdeaPad إلى "لابتوب 512GB"!).
    - يجمع بين النسخة الإنجليزية الرسمية للمتجر (/-/en/dp/) + النسخة العربية + الرؤية الحاسوبية (CLIP)
      لكشف الترجمة العربية الآلية التالفة فقط (عند وجود تعارض مادي صريح)، وعندها يترجم العنوان الإنجليزي الرسمي
      باحترافية مع حماية أسماء الماركات وأكواد الموديلات.
    """
    t_clean = re.sub(r'[\u200b-\u200f\ufeff]', '', str(title or ""))
    t_clean = re.sub(r'\s+', ' ', t_clean).strip()
    feats_list = [str(f).strip() for f in (features or []) if f and str(f).strip()]
    specs_list = [str(s).strip() for s in (specs or []) if s and str(s).strip()]
    crumbs_str = " > ".join(breadcrumbs) if isinstance(breadcrumbs, (list, tuple)) else str(breadcrumbs or "")
    full_context_text = " | ".join(feats_list + specs_list + ([str(extra_desc)] if extra_desc else []))

    # 0. جلب الحقيقة الرسمية بالإنجليزية من المتجر تلقائياً لأي رابط أمازون مصر عندما لا تكون ممررة مسبقاً
    en_t_clean = re.sub(r'[\u200b-\u200f\ufeff]', '', str(en_title or ""))
    en_t_clean = re.sub(r'\s+', ' ', en_t_clean).strip()
    en_b_clean = str(en_brand or "").strip()
    en_bc_list = list(en_breadcrumbs) if isinstance(en_breadcrumbs, (list, tuple)) else ([en_breadcrumbs] if en_breadcrumbs else [])
    if en_t_clean and len(re.findall(r'[\u0600-\u06FF]', en_t_clean)) > len(re.findall(r'[A-Za-z]', en_t_clean)):
        en_t_clean = ""
    if en_b_clean and re.search(r'[\u0600-\u06FF]', en_b_clean):
        en_b_clean = ""
    en_bc_list = [x for x in en_bc_list if x and not re.search(r'[\u0600-\u06FF]', str(x))]

    if not en_t_clean and allow_network_translate:
        asin_src = product_url or en_slug or ""
        if extract_amazon_asin(asin_src):
            amz_en = fetch_amazon_en_metadata(asin_src)
            if amz_en:
                en_t_clean = amz_en.get("en_title") or ""
                if not en_b_clean:
                    en_b_clean = amz_en.get("en_brand") or ""
                if not en_bc_list:
                    en_bc_list = amz_en.get("en_breadcrumbs") or []

    en_crumbs_str = " > ".join(str(x).strip() for x in en_bc_list if x)
    all_crumbs_str = f"{crumbs_str} > {en_crumbs_str}".strip(" >")

    # 1. استخراج الماركة بالإنجليزية دائماً (بأولوية النسخة الإنجليزية الرسمية + حراس منع سرقة ماركة الجهاز ومنع تداخل Camay/Kemei)
    brand_en = normalize_brand_english(
        brand,
        title=t_clean,
        extra_text=f"{en_slug or ''} {full_context_text}",
        en_brand=en_b_clean,
        en_title=en_t_clean,
        allow_network=allow_network_translate,
    )

    slug_en_title = _clean_en_slug_title(en_slug, brand_en=brand_en)
    en_official_clean = _clean_en_official_title(en_t_clean, brand_en=brand_en) or slug_en_title

    # 2-أ. تقييم الفئة الداخلية (cat_key) من المصدر الإنجليزي الرسمي
    en_ref_for_cat = en_t_clean or slug_en_title
    en_scores = {}
    en_head_matched = set()
    if en_ref_for_cat or en_bc_list:
        en_scores, en_head_matched = _score_text_categories(
            en_ref_for_cat,
            en_slug="",
            breadcrumbs=en_crumbs_str,
            features_text="",
            brand_en=brand_en,
            price=price,
        )
        for bc_k, bc_v in _score_en_breadcrumbs(en_bc_list).items():
            if not _is_cat_forbidden(bc_k, brand_en=brand_en, price=price, breadcrumbs_str=all_crumbs_str, title_str=t_clean):
                en_scores[bc_k] = en_scores.get(bc_k, 0.0) + bc_v

    ranked_en = sorted(en_scores.items(), key=lambda x: x[1], reverse=True)
    en_best_cat = ranked_en[0][0] if ranked_en else None
    en_best_score = ranked_en[0][1] if ranked_en else 0.0

    # 2-ب. تقييم الفئة الداخلية (cat_key) من المصدر العربي بمفرده (بدون خلط مسار الإنجليزي حتى نكتشف أي تعارض حقيقي!)
    ar_scores, ar_head_matched = _score_text_categories(
        t_clean,
        en_slug="" if en_t_clean else (en_slug or ""),
        breadcrumbs=crumbs_str,
        features_text=full_context_text,
        brand_en=brand_en,
        price=price,
    )
    for bc_k, bc_v in _score_store_breadcrumbs(breadcrumbs).items():
        if not _is_cat_forbidden(bc_k, brand_en=brand_en, price=price, breadcrumbs_str=all_crumbs_str, title_str=t_clean):
            ar_scores[bc_k] = ar_scores.get(bc_k, 0.0) + bc_v
    ranked_ar = sorted(ar_scores.items(), key=lambda x: x[1], reverse=True)
    ar_best_cat = ranked_ar[0][0] if ranked_ar else None
    ar_best_score = ranked_ar[0][1] if ranked_ar else 0.0

    is_placeholder_title = (
        not t_clean
        or len(t_clean) < 6
        or any(ph in t_clean for ph in ("منتج على نون", "منتج على أمازون", "منتج مميز على"))
    )

    # 3. التحقق البصري عبر صورة المنتج (CLIP Vision) وحسم التعارض المادي الصريح فقط
    strict_conflict = bool(
        en_best_cat and ar_best_cat and en_best_cat != ar_best_cat
        and frozenset((en_best_cat, ar_best_cat)) in _STRICT_INCOMPATIBLE_CAT_PAIRS
    )
    vision_res = None
    should_check_vision = use_vision and bool(image_url) and (
        strict_conflict
        or is_placeholder_title
        or (not en_t_clean and ar_best_cat in _AMBIGUOUS_TEXT_CATS and ar_best_score < 55.0)
    )
    if should_check_vision:
        vision_res = classify_product_image(image_url)

    ar_title_corrupted = is_placeholder_title
    chosen_cat = ar_best_cat

    # حسم الفئة الداخلية واكتشاف الترجمة العربية التالفة بدقة جراحية:
    if en_best_cat and en_best_score >= 48.0:
        if ar_best_cat is None or ar_best_cat == en_best_cat:
            chosen_cat = en_best_cat
        elif strict_conflict:
            # تعارض مادي صريح بين النسخة الإنجليزية الرسمية والعنوان العربي (مثل Wall Charger vs كابل شحن، أو Mouse Pad vs ماوس!)
            v_probs = (vision_res or {}).get("probs") or {}
            v_en = v_probs.get(en_best_cat, 0.0)
            v_ar = v_probs.get(ar_best_cat, 0.0)
            if en_best_score >= 58.0 or v_en > v_ar + 0.08:
                chosen_cat = en_best_cat
                ar_title_corrupted = True
            else:
                chosen_cat = ar_best_cat
        else:
            # مجرد فرق فئة فرعية (مثلاً gaming_keyboard vs keyboard) -> نأخذ الأدق دون إفساد العنوان العربي
            chosen_cat = en_best_cat if en_best_score >= ar_best_score else ar_best_cat

    # التدقيق البصري الاحتياطي فقط في حال غياب عنوان إنجليزي رسمي أو وجود عنوان placeholder
    if vision_res and not en_t_clean:
        v_cat = vision_res["top_cat"]
        v_prob = vision_res["top_prob"]
        v_cos = vision_res.get("max_cos", 0.0)
        v_probs = vision_res.get("probs") or {}
        if v_cat in CATEGORY_BY_KEY and not _is_cat_forbidden(v_cat, brand_en, price, all_crumbs_str, title_str=t_clean):
            if is_placeholder_title and v_prob >= 0.48:
                chosen_cat = v_cat
                ar_title_corrupted = True
            elif chosen_cat and v_cat != chosen_cat and frozenset((v_cat, chosen_cat)) in _STRICT_INCOMPATIBLE_CAT_PAIRS:
                if v_prob >= 0.65 and v_cos >= 0.29 and v_probs.get(chosen_cat, 0.0) < 0.08:
                    chosen_cat = v_cat
                    ar_title_corrupted = True

    # حارس أسبقية الإكسسوار للفئة الداخلية فقط
    acc_cat = _detect_leading_accessory(t_clean) or _detect_leading_accessory(en_t_clean or slug_en_title)
    if acc_cat and chosen_cat != acc_cat and (chosen_cat is None or chosen_cat in _DEVICE_CATS_FOR_ACCESSORY_GUARD):
        chosen_cat = acc_cat

    # 4. استخراج المواصفات الداعمة للوصف الذكي
    title_for_specs = "" if ar_title_corrupted else t_clean
    specs_ar_list, specs_en_list = _extract_rich_specs(
        title_for_specs,
        en_slug="" if (ar_title_corrupted or en_t_clean) else (en_slug or ""),
        specs_text="" if ar_title_corrupted else " ".join(specs_list),
        cat_key=chosen_cat or "",
        brand_en=brand_en,
        en_title=en_t_clean or (slug_en_title if ar_title_corrupted else ""),
    )

    cat_ar, cat_en, cat_fallback_desc = None, None, None
    if chosen_cat and chosen_cat in CATEGORY_BY_KEY:
        _, _, cat_ar, cat_en, cat_fallback_desc = CATEGORY_BY_KEY[chosen_cat]

    # 5. بناء الاسم العربي والإنجليزي وفق معمارية (Real-Title-First V3):
    #    الاسم الحقيقي للمنتج هو المصدر الأول دائماً؛ ولا يُستخدم قالب القسم العام إلا لو كان العنوان فارغاً/شكلياً بالكامل!
    ar_letter_count = len(re.findall(r'[\u0600-\u06FF]', t_clean))
    en_letter_count = len(re.findall(r'[A-Za-z]', t_clean))
    t_is_arabic = ar_letter_count >= 3 and ar_letter_count >= en_letter_count * 0.25
    t_is_mostly_english = en_letter_count >= 5 and ar_letter_count < 3

    # 5-أ. بناء الاسم الإنجليزي الحقيقي أولاً (الأدق لأن عناوين أمازون الإنجليزية الرسمية لا تعاني من أخطاء الترجمة الآلية)
    if en_official_clean and len(en_official_clean) >= 6:
        name_en = en_official_clean
    elif t_is_mostly_english and not is_placeholder_title:
        name_en = _clean_en_official_title(t_clean, brand_en=brand_en)
    else:
        name_en = ""

    # 5-ب. بناء الاسم العربي الحقيقي:
    if t_is_arabic and not ar_title_corrupted:
        name_ar = _smart_clean_ar_title(t_clean, brand_en=brand_en, extra_specs_ar=specs_ar_list)
    elif name_en:
        # العنوان العربي غير متوفر أو كان بالإنجليزية فقط أو ثبت تلف ترجمته الآلية -> نترجم العنوان الإنجليزي الرسمي بدقة مع حماية الماركة والموديل!
        tr_ar = translate_en_to_ar_fast(name_en, brand_en=brand_en, timeout=3.5) if allow_network_translate else ""
        if tr_ar and len(tr_ar) >= 5:
            name_ar = _smart_clean_ar_title(tr_ar, brand_en=brand_en, extra_specs_ar=specs_ar_list)
        elif cat_ar:
            spec_ar_str = " ".join(specs_ar_list).strip()
            name_ar = f"{cat_ar} {brand_en} {spec_ar_str}".strip() if (brand_en and brand_en.lower() not in spec_ar_str.lower()) else f"{cat_ar} {spec_ar_str}".strip()
        else:
            name_ar = name_en
    elif cat_ar:
        spec_ar_str = " ".join(specs_ar_list).strip()
        name_ar = f"{cat_ar} {brand_en} {spec_ar_str}".strip() if (brand_en and brand_en.lower() not in spec_ar_str.lower()) else f"{cat_ar} {spec_ar_str}".strip()
    else:
        name_ar = _smart_clean_ar_title(t_clean, brand_en=brand_en)

    # 5-ج. استكمال الاسم الإنجليزي (لمنتجات نون العربية الصرفة التي لا تملك عنواناً إنجليزياً رسمياً)
    if not name_en:
        if allow_network_translate and name_ar and re.search(r'[\u0600-\u06FF]', name_ar):
            ar_for_tr = re.sub(r'\s*—\s*' + re.escape(brand_en) + r'\s*$', '', name_ar, flags=re.I) if brand_en else name_ar
            tr_en = translate_ar_to_en_fast(ar_for_tr, timeout=3.5, brand_en=brand_en)
            if tr_en and len(tr_en) >= 5:
                name_en = _clean_en_official_title(tr_en, brand_en=brand_en)
        if not name_en and cat_en:
            spec_en_str = " ".join(specs_en_list).strip()
            name_en = f"{brand_en} {spec_en_str} {cat_en}".strip() if (brand_en and brand_en.lower() not in spec_en_str.lower()) else f"{spec_en_str} {cat_en}".strip()
        if not name_en:
            tr_translit = transliterate_ar_to_en(name_ar)
            name_en = tr_translit if len(tr_translit) >= 5 else (f"{brand_en} Product".strip() if brand_en else "Selected Deal")

    # تنظيف صارم يضمن عدم وجود أي حرف عربي في السطر الإنجليزي أبداً وعدم قطع الكلمات
    name_en = re.sub(r'[\u0600-\u06FF]+', ' ', name_en)
    name_en = _trim_at_word_boundary(name_en, max_len=86, is_ar=False)
    if len(re.findall(r'[A-Za-z]{2,}', name_en)) == 0:
        name_en = en_official_clean or (f"{brand_en} Product".strip() if brand_en else "Selected Deal")

    name_ar = _trim_at_word_boundary(name_ar, max_len=88, is_ar=True)

    # 6. بناء الوصف العربي الدقيق (متطابق دائماً مع المنتج الحقيقي ولا يعارضه أبداً)
    safe_feats = [] if ar_title_corrupted else feats_list
    safe_extra = None if ar_title_corrupted else extra_desc
    description = build_smart_description(
        name_ar,
        features=safe_feats,
        extra_desc=safe_extra,
        brand_en=brand_en,
        cat_key=chosen_cat,
        cat_fallback_desc=cat_fallback_desc,
        extracted_specs_ar=specs_ar_list,
    )

    return {
        "brand_en": brand_en,
        "cat_key": chosen_cat,
        "name_ar": name_ar,
        "name_en": name_en,
        "description": description,
        "vision": vision_res,
        "ar_title_corrupted": ar_title_corrupted,
    }


def build_smart_description(title, features=None, extra_desc=None, brand_en="", cat_key=None, cat_fallback_desc=None, extracted_specs_ar=None):
    """يبني وصفاً عربياً نظيفاً ودقيقاً يشرح المنتج الحقيقي ويدمج مواصفاته الفعلية بدون حشو أو تكرار ممل."""
    noise_phrases = (
        "حول هذه السلعة", "بلد المنشأ", "رقم الموديل", "تاريخ توفر", "ضمان",
        "أبعاد", "الوزن:", "وزن السلعة", "العلامة التجارية:", "الماركة:",
        "لو اشتريت منتج من نون", "تقديم التقييم", "نحن نفخر بدعم جميع منتجاتنا",
    )
    clean_ar_feats = []
    for f in (features or []):
        fc = re.sub(r'\s+', ' ', str(f)).strip()
        if any(np in fc for np in noise_phrases):
            continue
        if len(fc) >= 18 and re.search(r'[\u0600-\u06FF]', fc):
            clean_ar_feats.append(fc)

    if clean_ar_feats:
        desc_text = "؛ ".join(clean_ar_feats[:2])
        if len(desc_text) > 220:
            desc_text = desc_text[:220].rsplit(" ", 1)[0]
        if not desc_text.endswith("."):
            desc_text += "."
        return desc_text

    if extra_desc and len(str(extra_desc).strip()) > 18:
        ce = re.sub(r'\s+', ' ', str(extra_desc).strip())
        if re.search(r'[\u0600-\u06FF]', ce) and not any(np in ce for np in noise_phrases):
            if len(ce) > 210:
                ce = ce[:210].rsplit(" ", 1)[0] + "."
            elif not ce.endswith("."):
                ce += "."
            return ce

    b_suffix = f" من {brand_en}" if brand_en else ""
    specs_clean = [s.strip("() ").strip() for s in (extracted_specs_ar or []) if s and len(s.strip("() ")) >= 2]
    specs_phrase = ""
    if specs_clean:
        specs_phrase = " (" + "، ".join(specs_clean[:3]) + ")"

    if not cat_fallback_desc and cat_key and cat_key in CATEGORY_BY_KEY:
        cat_fallback_desc = CATEGORY_BY_KEY[cat_key][4]

    if cat_fallback_desc:
        base_desc = cat_fallback_desc
        if brand_en and brand_en.lower() not in base_desc.lower():
            first_comma = base_desc.find("،")
            if 5 < first_comma < 50:
                base_desc = base_desc[:first_comma] + b_suffix + specs_phrase + base_desc[first_comma:]
                return base_desc
            m_clause = re.search(
                r'\s+(?=(?:بشاشة|بصوت|بتصميم|بتدفق|بتبريد|ببرامج|بمعالج|بمحرك|بشفرات|بوعاء|بسرعات|بدقة|بمعدل|بتركيبة|بخامات|بقوة|بسعة|يدعم|تدعم|يمنحك|تمنحك|تتميز|يتميز|يجمع|تجمع|تستخلص|لتحضير|لتنظيف|لتصفيف|لتبريد|لتشغيل|لنقل|لوضع|لحماية|لفرم|لحمل|يوفر|تساعدك))',
                base_desc,
            )
            if m_clause and 6 <= m_clause.start() <= 60:
                return base_desc[:m_clause.start()] + b_suffix + specs_phrase + base_desc[m_clause.start():]
            return f"{base_desc.rstrip('.')}{specs_phrase} ({brand_en})."
        if specs_phrase and specs_clean[0].lower() not in base_desc.lower():
            return f"{base_desc.rstrip('.')}{specs_phrase}."
        return base_desc

    clean_t = _clean_natural_ar_fallback(title, brand_en="")
    return f"منتج عملي عالي الجودة والاعتمادية{b_suffix} ({clean_t}){specs_phrase}، مصمم بخامات متينة لتقديم أداء ممتاز وقيمة حقيقية مقابل السعر."
