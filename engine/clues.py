"""What a photo's path, name and embedded data already say, before anything looks at the picture.

    stephanie/iphone 2025-15-12/IMG_0042.HEIC  ->  person Stephanie, source iPhone, 15 December 2025
"""
import datetime, re, time

IMAGES = set("jpg jpeg heic heif png gif webp tif tiff bmp dng cr2 cr3 nef arw raf orf rw2 avif".split())
VIDEOS = set("mp4 mov m4v 3gp avi mkv mts m2ts wmv webm mpg mpeg flv".split())
RAW = set("dng cr2 cr3 nef arw raf orf rw2".split())

SOURCES = {"iphone": "iPhone", "ipad": "iPad", "android": "Android", "samsung": "Samsung", "pixel": "Pixel", "tiktok": "TikTok", "tik tok": "TikTok",
           "instagram": "Instagram", "insta": "Instagram", "ig": "Instagram", "facebook": "Facebook", "fb": "Facebook", "messenger": "Messenger",
           "whatsapp": "WhatsApp", "viber": "Viber", "telegram": "Telegram", "signal": "Signal", "snapchat": "Snapchat", "snap": "Snapchat", "line": "LINE",
           "wechat": "WeChat", "twitter": "X", "reddit": "Reddit", "pinterest": "Pinterest", "youtube": "YouTube", "gopro": "GoPro", "dji": "DJI", "drone": "DJI",
           "canon": "Canon", "nikon": "Nikon", "sony": "Sony", "fujifilm": "Fujifilm", "dslr": "Camera", "camera": "Camera", "webcam": "Webcam", "zoom": "Zoom",
           "screenshots": "Screenshots", "screenshot": "Screenshots", "screen recordings": "Screen recordings", "comfyui": "AI generated", "midjourney": "AI generated",
           "photobooth": "Photo Booth", "photo booth": "Photo Booth", "airdrop": "AirDrop", "onlyfans": "OnlyFans", "google photos": "Google Photos"}
CATEGORY_WORDS = {"food": "Food", "pets": "Animals", "dogs": "Animals", "cats": "Animals", "travel": "Travel", "trips": "Travel", "vacation": "Travel", "family": "People",
                  "friends": "People", "selfies": "People", "work": "Work", "wallpapers": "Wallpapers", "wallpaper": "Wallpapers", "memes": "Memes", "receipts": "Documents",
                  "documents": "Documents", "scans": "Documents", "art": "Art and graphics", "nature": "Nature", "cars": "Vehicles", "sports": "Sports"}
NSFW_WORDS = {"nsfw", "xxx", "porn", "nude", "nudes", "lewd", "18+", "onlyfans", "hentai", "boudoir"}
PRIVATE_WORDS = {"private", "secret", "hidden", "confidential", "passport", "passports", "ids", "medical", "bank", "sensitive"}
# Words about the folder, not about what is in the pictures.
FILLER = set("old new drive disk hdd ssd usb card save saves saved stuff things misc various random backup backups file files folder folders phone export exports import imports "
             "download downloads collection collections archive copy more other others mixed assorted photo photos pic pics picture pictures image images video videos vid vids reels posts stories".split())
# Folders that describe storage, not content. Files directly inside them are split by date.
DUMP = re.compile(r"(?i)^(dcim|\d{3}[a-z_]{3,5}\d?|\d{3}_\w{1,5}|camera( roll| uploads)?|downloads?|desktop|pictures|photos?|images?|videos?|movies|media|misc|unsorted|untitled( folder)?|"
                  r"new folder.*|untitled.*|saved( pictures)?|backup.*|sorted|takeout|google photos|photos from \d{4}|recents|all|everything|stuff|temp|tmp|sent|received|people|everyone else|no .*|icloud.*|to sort)$")
# Folders that are a part of the set above them.
PART = re.compile(r"(?i)^(edits?|edited|raws?|jpe?gs?|heic|png|mp4|mov|originals?|exports?|selects?|best|finals?|vids?|videos?|clips?|pics?|photos?|images?|thumbs?|thumbnails?|live|cover|\d{1,2}|part ?\d+)$")

MONTHS = {m: i % 12 + 1 for i, m in enumerate("january february march april may june july august september october november december "
                                                "jan feb mar apr may jun jul aug sep oct nov dec".split())}
MONTHS["sept"] = 9
NOW_YEAR = datetime.date.today().year


def names():
    try:
        with open("/usr/share/dict/propernames") as f:
            out = {l.strip().lower() for l in f}
    except OSError:
        out = set()
    # Names that are more often something else in a folder title.
    return out - {"art", "christian", "summer", "may", "june", "april", "august", "dawn", "rose", "sandy", "guy", "mark", "bill", "grant", "drew", "ray", "rich", "dale",
                  "old", "part", "no", "list", "real", "the", "those", "think", "trying", "root", "page", "space", "plastic", "price", "shadow", "shatter", "rogue", "rodent", "pilot", "panacea", "tuna",
                  "tolerant", "sergeant", "vice", "will", "win", "stagger", "sanity", "son", "ram", "mat", "case", "king", "lord", "judge", "chip", "clay", "cliff", "per", "po", "ping", "knapper", "barrio", "sir",
                  "skip", "spike", "spy", "tor", "wolf", "mac", "rand", "joy", "hope", "faith", "grace", "sunny", "major", "earl", "duke", "chase", "carol", "robin", "jean", "gene", "pat", "sue", "bob", "jay", "van", "dan"} | EXTRA_NAMES


EXTRA_NAMES = set("steph stephanie mike michael chris alex alexa angelo angela anna maria jose juan mia mae joy jen jenny jessica jess ashley kim kimberly nicole sofia sophia "
                  "bella isabella chloe emma olivia ella lily luna zoe aya yuki sakura mei ling wei raj priya omar fatima ahmed ali sara sarah daniel danny ben sam max leo noah liam "
                  "lucas ethan ryan kevin brian jason justin joshua josh matt matthew andrew andy tony nick jake jacob mama mom mum dad papa lola lolo tita tito ate kuya".split())
NAMES = names()


def ordinary():
    try:
        with open("/usr/share/dict/words") as f:
            return {w.strip() for w in f if w[:1].islower()}
    except OSError:
        return set()


WORDS = ordinary()


def day(y, m, d):
    try:
        if 1970 <= y <= NOW_YEAR + 1:
            return datetime.date(y, m, d)
    except ValueError:
        pass
    return None


def find_date(text):
    """(date, precision, text without the date). Precision is 'day', 'month', 'year' or None. Accepts 2025-12-15 and 2025-15-12."""
    for m in re.finditer(r"(?<!\d)((?:19|20)\d\d)([-_. ]?)(\d\d?)\2(\d\d?)(?!\d)", text):
        if not m[2] and len(m[3]) + len(m[4]) != 4:
            continue
        y, a, b = int(m[1]), int(m[3]), int(m[4])
        d = day(y, a, b) or day(y, b, a)
        if d:
            return d, "day", text[:m.start()] + " " + text[m.end():]
    for m in re.finditer(r"(?<!\d)(\d\d?)([-_. ])(\d\d?)\2((?:19|20)\d\d)(?!\d)", text):
        a, b, y = int(m[1]), int(m[3]), int(m[4])
        d = day(y, b, a) or day(y, a, b)
        if d:
            return d, "day", text[:m.start()] + " " + text[m.end():]
    word = "|".join(sorted(MONTHS, key=len, reverse=True))
    m = re.search(r"(?i)(?<![a-z])(?:(\d{1,2})(?:st|nd|rd|th)?[ -])?(%s)[a-z]*\.?[ -]?(?:(\d{1,2})(?:st|nd|rd|th)?,?[ -])?((?:19|20)\d\d)(?!\d)" % word, text)
    if m:
        dd = m[1] or m[3]
        d = day(int(m[4]), MONTHS[m[2].lower()], int(dd or 1))
        if d:
            return d, "day" if dd else "month", text[:m.start()] + " " + text[m.end():]
    m = re.search(r"(?<!\d)((?:19|20)\d\d)[-_. ](0[1-9]|1[0-2])(?!\d)", text)
    if m and day(int(m[1]), int(m[2]), 1):
        return day(int(m[1]), int(m[2]), 1), "month", text[:m.start()] + " " + text[m.end():]
    m = re.search(r"(?<!\d)((?:19|20)\d\d)(?!\d)", text)
    if m and day(int(m[1]), 1, 1):
        return day(int(m[1]), 1, 1), "year", text[:m.start()] + " " + text[m.end():]
    return None, None, text


def folder(name):
    """What one folder name says: date, precision, source, person, category, flags and whatever words remain as a title."""
    out = {"date": None, "precision": None, "source": None, "person": None, "category": None, "title": None, "nsfw": False, "private": False}
    if DUMP.match(name.strip()):
        low = name.strip().lower()
        out["source"] = {"google photos": "Google Photos"}.get(low)
        m = re.match(r"(?i)photos from (\d{4})$", name.strip())
        if m:
            out["date"], out["precision"] = day(int(m[1]), 1, 1), "year"
        return out
    out["date"], out["precision"], rest = find_date(name)
    rest = re.sub(r"[_\-–—,()\[\].]+", " ", rest)
    words = rest.split()
    for size in (2, 1):
        i = 0
        while i + size <= len(words):
            w = " ".join(words[i:i + size]).lower()
            if w in SOURCES:
                out["source"] = out["source"] or SOURCES[w]
                out["nsfw"] |= w in NSFW_WORDS
                del words[i:i + size]
            else:
                i += 1
    low = [w.lower().strip("'s") if w.lower().endswith("'s") else w.lower() for w in words]
    out["nsfw"] |= any(w in NSFW_WORDS for w in low)
    out["private"] = any(w in PRIVATE_WORDS for w in low)
    keep = [w for w, l in zip(words, low) if l not in NSFW_WORDS | PRIVATE_WORDS | {"or", "and", "from", "the", "photos", "pics", "videos", "vids", "of", "my", "copy"} or l == "and"]
    keep = [w for w in keep if not re.match(r"^\d{1,2}$", w)]
    plain = [k.lower() for k in keep if k.lower() != "and"]
    if len(plain) == 1 and plain[0] in CATEGORY_WORDS:
        out["category"] = CATEGORY_WORDS[plain[0]]
    elif 1 <= len(plain) <= 3 and plain[0] in NAMES and all(re.match(r"^[^\W\d]+$", p) for p in plain):
        # "Stephanie", "Stephanie Cruz" and "mom and dad" are people. "Stephanie birthday" is an event with Stephanie in it.
        if len(plain) == 1 or "and" in [k.lower() for k in keep] or all(p in NAMES or (WORDS and p not in WORDS and p.rstrip("s") not in WORDS) for p in plain):
            out["person"] = " ".join(k if k.lower() == "and" else k[:1].upper() + k[1:] for k in keep)
        else:
            out["person"], out["title"] = keep[0].capitalize(), " ".join(keep)
    elif [p for p in plain if len(p) > 1 and p not in FILLER]:
        out["title"] = " ".join(keep)
    return out


FILE_SOURCES = [(re.compile(p, re.I), s) for p, s in (
    (r"^(IMG|VID|AUD)-\d{8}-WA\d+|whatsapp", "WhatsApp"), (r"^FB_IMG_|^fb_|facebook|^\d{6,}_\d{8,}_\d{8,}_[a-z]\b", "Facebook"), (r"^received_\d+|messenger", "Messenger"),
    (r"instagram|^IG_", "Instagram"), (r"tiktok|^ssstik|snaptik|musically|^v\d{2}[0-9a-f]{30}", "TikTok"), (r"viber|-V\.\w+$", "Viber"), (r"telegram|^photo_\d{4}-\d\d-\d\d", "Telegram"),
    (r"^signal-", "Signal"), (r"^snapchat-", "Snapchat"), (r"^mmexport", "WeChat"), (r"^line_", "LINE"),
    (r"screen ?recording|^RPReplay", "Screen recordings"), (r"screen ?_?shot|^simulator screen|^scr\d{8}", "Screenshots"),
    (r"^comfyui|^chatgpt image|dall.?e|gemini_generated|midjourney|stable.?diffusion|^image_(large_)?[0-9a-f]{8}-", "AI generated"),
    (r"^dji_", "DJI"), (r"^(gopr|gx|gh|gp)\d{4,}", "GoPro"), (r"^pxl_", "Pixel"), (r"^(dsc|_dsc|dscn|dscf|_mg)[_\d]", "Camera"))]


def from_name(name):
    """(timestamp or None, source or None) from a file name."""
    src = next((s for r, s in FILE_SOURCES if r.search(name)), None)
    m = re.search(r"(?i)((?:19|20)\d\d-\d\d-\d\d) at (\d{1,2})[.:](\d\d)[.:](\d\d)\s?([ap])m", name)
    if m:  # "Screenshot 2026-08-05 at 7.03.02 PM"
        d = find_date(m[1])[0]
        if d and 1 <= int(m[2]) <= 12 and int(m[3]) < 60 and int(m[4]) < 60:
            return time.mktime((d.year, d.month, d.day, int(m[2]) % 12 + (12 if m[5].lower() == "p" else 0), int(m[3]), int(m[4]), 0, 0, -1)), src
    m = re.search(r"(?<!\d)((?:19|20)\d\d)[-_.]?(\d\d)[-_.]?(\d\d)(?:[-_. T]|\s?at\s?){1,4}(\d\d)[-_.:h]?(\d\d)[-_.:m]?(\d\d)", name)
    if m:
        d = day(int(m[1]), int(m[2]), int(m[3]))
        if d and int(m[4]) < 24 and int(m[5]) < 60 and int(m[6]) < 60:
            return time.mktime((d.year, d.month, d.day, int(m[4]), int(m[5]), int(m[6]), 0, 0, -1)), src
    m = re.search(r"(?<!\d)(1[0-9]{9})(\d{3})?(?!\d)", name)
    if m and 1.0e9 < int(m[1]) < time.time() + 86400:
        return float(m[1]), src
    d, precision, _ = find_date(name)
    if d and precision == "day":
        return time.mktime((d.year, d.month, d.day, 12, 0, 0, 0, 0, -1)), src
    return None, src


def stamp(text):
    """A date written inside the file: '2025:12:15 18:03:22' or '2025-12-15T18:03:22+0800'. The clock time is kept as written."""
    m = re.match(r"(\d{4})[:-](\d\d)[:-](\d\d)[T ](\d\d):(\d\d):(\d\d)", str(text or ""))
    if not m or not day(int(m[1]), int(m[2]), int(m[3])):
        return None
    return time.mktime(tuple(int(x) for x in m.groups()) + (0, 0, -1))


def device(make, model, software):
    text = " ".join(str(x) for x in (make, model) if x).strip()
    for k, v in (("iphone", "iPhone"), ("ipad", "iPad"), ("gopro", "GoPro"), ("dji", "DJI"), ("pixel", "Pixel"), ("samsung", "Samsung")):
        if k in text.lower():
            return v
    s = str(software or "").lower()
    for k in ("instagram", "tiktok", "snapchat"):
        if k in s:
            return SOURCES[k]
    return "Camera" if text else None


# Apple Vision's labels, folded into a few plain categories. First match with enough weight wins.
LABELS = {
    "Screenshots": "screenshot", "Documents": "document printed_page receipt passport checkbook credit_card chart diagram newspaper envelope whiteboard handwriting coupon ticket",
    "Food": "food drink dessert meal restaurant cake coffee sushi pizza", "Animals": "animal dog cat bird mammal pet fish",
    "Sports": "sport recreation soccer basketball gymnastics swimming cycling skiing surfing workout", "Vehicles": "car vehicle motorcycle aircraft automobile boat",
    "Nature": "beach mountain ocean forest waterfall sunset_sunrise flower lake sky garden snow island land vegetation", "Travel": "cityscape landmark monument museum castle airport hotel skyscraper street tower",
    "Art and graphics": "illustrations painting art graffiti", "Home": "interior_room furniture kitchen bedroom living_room"}
LABELS = {k: v.split() for k, v in LABELS.items()}
PRIVATE_LABELS = ("passport", "credit_card", "checkbook", "medicine", "currency", "money", "license_plate", "receipt")
EVENTS = (("Wedding", "wedding bride groom wedding_dress wedding_cake"), ("Birthday", "birthday_cake"), ("Christmas", "christmas_tree christmas_decoration santa_claus"),
          ("Graduation", "graduation"), ("Halloween", "jack_o_lantern"), ("Fireworks", "fireworks"), ("Concert", "concert"), ("Party", "nightclub disco_ball celebration"),
          ("Beach", "beach sunbathing snorkeling"), ("Hike", "hiking"), ("Snow trip", "skiing snowboarding snowman"), ("Camping", "camping tent"),
          ("Theme park", "amusement_park rollercoaster ferris_wheel"), ("Zoo", "zoo"))
EVENTS = [(n, w.split()) for n, w in EVENTS]


def holiday(d):
    return {(12, 24): "Christmas", (12, 25): "Christmas", (12, 31): "New Year", (1, 1): "New Year", (10, 31): "Halloween", (2, 14): "Valentine's Day"}.get((d.month, d.day))
