import random
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import requests
from spotipy.exceptions import SpotifyException

import index_store
from vibes import distance, get_features, profile_for, strength

HEBREW_RE = re.compile(r"[֐-׿]")

# כמה תוצאות ספוטיפיי מחזיר בכל בקשת חיפוש, וכמה עמודים לכל היותר נבקש לכל מונח
PAGE_SIZE = 10
MAX_PAGES = 20
# מכמה עמודים ראשונים מגרילים נקודת התחלה, כדי שכל פלייליסט ייצא שונה
RANDOM_START_PAGES = 3
# כמה מונחים נחפש במקביל. יותר מזה מתקרב להגבלת הבקשות של ספוטיפיי
TERM_WORKERS = 3
# מונחים דלים (כמו "sad" או "psytrance") מקבלים עוד חיפושים עם מילים נרדפות, כשהתוצאות מעטות
TERM_ALIASES = {
    "sad": ["sad songs", "heartbreak"],
    "psytrance": ["goa trance", "psychedelic trance"],
    "breakup": ["heartbreak", "sad songs"],
    "ballad": ["love ballad", "power ballad"],
    "nostalgia": ["throwback", "nostalgic"],
    "sing along": ["sing along songs"],
}

# 10 מצבי רוח בטופס. לכל אחד: מונחי החיפוש בספוטיפיי
GENRE_HINTS = {
    "שמח": ["pop", "dance", "funk"],
    "עצוב": ["sad", "ballad", "indie"],
    "אנרגטי": ["rock", "electronic", "hip hop"],
    "רגוע": ["chill", "acoustic", "jazz"],
    "רומנטי": ["romantic", "r&b", "soul"],
    "נוסטלגי": ["oldies", "80s", "90s"],
    "מוטיבציה": ["motivation", "hip hop", "rock"],
    "שבור לב": ["breakup", "sad", "ballad"],
    "בא לרקוד": ["dance", "party", "house"],
    "חולמני": ["dream pop", "ambient", "indie"],
}

# מונחים נוספים לכל מצב רוח, רק להשלמה: הם נבנים באינדקס (ברקע), ומהם משלימים כשאין מספיק שירים שמתאימים
# לאווירה. הם לא משתתפים בחיפוש הרגיל, כדי שהז'אנר שנבחר לא יתדלדל
MOOD_POOL_TERMS = {
    "שמח": ["feel good", "happy", "summer hits", "upbeat"],
    "עצוב": ["sad songs", "melancholy", "heartbreak", "emotional", "piano ballad", "sad piano", "sad indie", "tearjerker", "acoustic sad",
             "sad acoustic", "depressing songs", "rainy day", "slow sad songs", "crying songs", "sad pop"],
    "אנרגטי": ["edm", "workout", "power", "hard rock"],
    "רגוע": ["relax", "calm", "peaceful", "acoustic chill", "lo-fi"],
    "רומנטי": ["love songs", "slow jams", "romance", "acoustic love"],
    "מוטיבציה": ["gym", "motivational", "hype", "epic"],
    "שבור לב": ["heartbreak", "breakup songs", "crying", "lonely", "breakup ballad", "heartache", "missing you", "sad love songs",
                 "break up", "broken heart", "lost love", "unrequited love", "sad ballad", "ex girlfriend"],
    "בא לרקוד": ["club", "dancefloor", "dance pop", "latin dance"],
    "חולמני": ["dream", "shoegaze", "ethereal", "chillwave"],
}
# ז'אנרים ישראליים נוספים: יש בהם שירים מכל מצב רוח, והסינון לפי אווירה בוחר מהם. הם חשובים בעיקר
# לבקשות בעברית, כי יש הרבה פחות שירים בעברית באינדקס
HEBREW_POOL_TERMS = ["israeli singer-songwriter", "israeli electronic", "israeli jazz", "hasidic", "israeli ballad", "israeli indie",
                      "israeli love songs", "mizrahi ballad", "hebrew songs"]


def pool_terms(mood, language, used=()):
    """מונחי ההשלמה למצב הרוח (ולעברית גם הז'אנרים הישראליים), בלי אלה שכבר בשימוש."""
    terms = list(MOOD_POOL_TERMS.get(mood, []))
    if language in ("עברית", "ביחד"):
        terms += HEBREW_POOL_TERMS
    return [t for t in dict.fromkeys(terms) if t not in used]


# 15 האירועים הנפוצים, לפי קטגוריות בתפריט. לכל אחד: מונחי החיפוש בספוטיפיי
EVENT_GROUPS = {
    "ספורט": {
        "ריצה": ["workout", "electronic", "hip hop"],
        "חדר כושר": ["workout", "hip hop", "rock"],
    },
    "יום יום": {
        "נסיעה באוטו": ["road trip", "pop", "rock"],
        "עבודה וריכוז": ["instrumental", "lo-fi", "chill"],
        "לימודים": ["lo-fi", "instrumental", "chill"],
        "בישול": ["jazz", "soul", "funk"],
        "ניקיון הבית": ["pop", "dance", "funk"],
        "לפני השינה": ["sleep", "ambient", "piano"],
    },
    "חגיגות": {
        "מסיבה": ["party", "dance", "house"],
        "יום הולדת": ["party", "pop", "dance"],
        "חתונה": ["wedding", "pop", "dance"],
        "על האש": ["mizrahi", "pop", "reggae"],
        "שבת בבית": ["israeli folk", "acoustic", "jewish"],
    },
    "בחוץ": {
        "ים": ["summer", "reggae", "pop"],
        "טיול בטבע": ["folk", "acoustic", "indie"],
    },
}
EVENT_HINTS = {event: terms for group in EVENT_GROUPS.values() for event, terms in group.items()}

LANGUAGES = ["ביחד", "עברית", "אנגלית"]

# ז'אנרים לבחירה: (שם בתפריט, מונח החיפוש בספוטיפיי)
HEBREW_GENRES = [
    ("פופ ישראלי", "israeli pop"),
    ("מזרחית", "mizrahi"),
    ("ים תיכוני", "mediterranean"),
    ("רוק ישראלי", "israeli rock"),
    ("היפ הופ ישראלי", "israeli hip hop"),
    ("אינדי ישראלי", "israeli indie"),
    ("שירי ארץ ישראל", "israeli folk"),
    ("מוזיקה יהודית וחסידית", "jewish"),
    ("טראנס ישראלי", "psytrance"),
]
WORLD_GENRES = [
    ("פופ", "pop"), ("רוק", "rock"), ("היפ הופ", "hip hop"), ("R&B", "r&b"),
    ("דאנס ואלקטרוני", "dance"), ("לטיני", "latin"), ("ג'אז", "jazz"),
    ("קאנטרי", "country"), ("מטאל", "metal"), ("K-Pop", "k-pop"), ("קלאסית", "classical"),
]
HEBREW_GENRE_TERMS = {term for _, term in HEBREW_GENRES}
# 10 הז'אנרים בטופס היצירה, כולם בעברית. הרשימות המלאות למעלה משמשות לשמות ז'אנרים בסטטיסטיקות
GENRE_CHOICES = [
    ("פופ ישראלי", "israeli pop"),
    ("מזרחית וים תיכוני", "mizrahi"),
    ("רוק ישראלי", "israeli rock"),
    ("שירי ארץ ישראל", "israeli folk"),
    ("היפ הופ וראפ", "hip hop"),
    ("פופ בינלאומי", "pop"),
    ("רוק ומטאל", "rock"),
    ("דאנס ואלקטרוני", "dance"),
    ("R&B וסול", "r&b"),
    ("לטיני", "latin"),
]


def is_hebrew(text):
    return bool(HEBREW_RE.search(text))


def build_terms(genre, mood, event, language):
    terms = []
    if genre:
        terms.append(genre)
    terms += GENRE_HINTS.get(mood, [])
    terms += EVENT_HINTS.get(event, [])
    if language == "עברית":
        terms.insert(0, "israeli")
    # בלי כפילויות, בלי לשנות את הסדר
    return list(dict.fromkeys(terms)) or ["pop"]


WORD_RE = re.compile(r"[^\W\d_]+")
# מילים נפוצות בספרדית, פורטוגזית, איטלקית וצרפתית, שכמעט לא מופיעות בשמות שירים באנגלית
FOREIGN_WORDS = {
    "el", "los", "las", "del", "que", "con", "por", "para", "una", "amor", "corazon",
    "vida", "noche", "cancion", "quiero", "campanas", "alba",
    "dos", "das", "nao", "voce", "meu", "minha",
    "della", "che", "sono", "je", "les", "et", "moi", "toi",
}


def is_english(title):
    """שם באנגלית: רק אותיות לטיניות בלי סימנים (ñ, é, ç...), ובלי מילים נפוצות משפות אחרות."""
    if not title.isascii():
        return False
    words = {w.lower() for w in WORD_RE.findall(title)}
    return bool(words) and not words & FOREIGN_WORDS


def passes_language(track, language):
    text = track["name"] + " " + " ".join(a["name"] for a in track["artists"])
    if language == "עברית":
        return is_hebrew(text)
    if language == "אנגלית":
        # שם השיר קובע, ושם האמן רק לא אמור להיות בעברית
        return is_english(track["name"]) and not is_hebrew(text)
    # "ביחד": רק עברית או אנגלית, בלי שירים בשפות אחרות
    return is_hebrew(text) or is_english(track["name"])


def album_year(track):
    """שנת היציאה של האלבום, או None. ספוטיפיי נותן תאריך מלא, שנה בלבד, או שנה וחודש."""
    date = (track.get("album") or {}).get("release_date") or ""
    return int(date[:4]) if date[:4].isdigit() else None


def passes_years(track, years):
    """years הוא (מ-שנה, עד-שנה) או None. שיר בלי שנה ידועה לא עובר סינון לפי שנה."""
    if not years:
        return True
    year = album_year(track)
    return year is not None and years[0] <= year <= years[1]


def to_result(track):
    return {
        "id": track.get("id"),
        "album_id": track.get("album", {}).get("id"),
        "name": track["name"],
        "artist": ", ".join(a["name"] for a in track["artists"]),
        "artists": [(a["id"], a["name"]) for a in track["artists"]],
        "uri": track["uri"],
        "image": album_image(track),
        "duration": track.get("duration_ms") or 0,
        "year": album_year(track) or "",
    }


def album_image(track):
    """התמונה הקטנה ביותר של העטיפה, מספיקה לרשימה."""
    images = track.get("album", {}).get("images") or []
    return images[-1]["url"] if images else ""


def search_page(sp, query, page):
    response = sp.search(q=query, type="track", limit=PAGE_SIZE, offset=page * PAGE_SIZE)
    return response["tracks"]["items"]


def accepted(track, language, years):
    return passes_language(track, language) and passes_years(track, years)


def collect_for_query(sp, query, language, wanted, years=None):
    """אוסף עד wanted שירים לשאילתה, החל מעמוד אקראי."""
    start = random.randrange(RANDOM_START_PAGES)
    tracks = []
    # מנקודת ההתחלה עד הסוף, ואם עדיין חסר, גם העמודים שלפניה
    for pages in (range(start, MAX_PAGES), range(start)):
        for page in pages:
            items = search_page(sp, query, page)
            if not items:
                break
            tracks += [t for t in items if t and accepted(t, language, years)]
            if len(tracks) >= wanted:
                return tracks
    return tracks


def collect_for_term(sp, term, language, wanted, years=None):
    """קודם מהאינדקס המקומי (ראה build_index.py), ואם אין בו שירים מתאימים, מחפש בספוטיפיי."""
    indexed = [t for t in index_store.load_term(term) if accepted(t, language, years)]
    if indexed:
        return indexed
    try:
        return search_term(sp, term, language, wanted, years)
    except (SpotifyException, requests.RequestException) as error:
        # ספוטיפיי מוגבל או לא זמין: מדלגים על המונח הזה, והשאר ממשיכים לעבוד
        print(f"[פלייליסטור] מדלגים על {term}: {error}")
        return []


def search_term(sp, term, language, wanted, years=None):
    """
    קודם מחפש לפי ז'אנר אמיתי בספוטיפיי, ואם אין כזה ז'אנר, לפי מילת חיפוש רגילה.
    אם עדיין מעט מדי שירים, מוסיפים את המילים הנרדפות של המונח (TERM_ALIASES).
    """
    tracks = collect_for_query(sp, f'genre:"{term}"', language, wanted, years)
    if not tracks:
        tracks = collect_for_query(sp, term, language, wanted, years)
    for alias in TERM_ALIASES.get(term, []):
        if len(tracks) >= wanted:
            break
        known = {t["uri"] for t in tracks}
        tracks += [t for t in collect_for_query(sp, alias, language, wanted, years) if t["uri"] not in known]
    return tracks


def pick(pools, count, seen):
    """בוחר שירים לסירוגין מכל מאגר, כדי שכל מונח יקבל ייצוג."""
    for pool in pools:
        random.shuffle(pool)
    results = []
    while len(results) < count and any(pools):
        for pool in pools:
            while pool:
                track = pool.pop()
                if track["uri"] not in seen:
                    seen.add(track["uri"])
                    results.append(to_result(track))
                    break
            if len(results) >= count:
                break
    return results


def genres_of(tags):
    """
    הז'אנרים מטופס היצירה שהתגיות של אמן מתאימות להם. לכל תגית הז'אנר הכי מדויק:
    "israeli pop" נספר כפופ ישראלי ולא גם כפופ בינלאומי.
    """
    found = set()
    for tag in tags:
        fitting = [term for _name, term in GENRE_CHOICES if matches(term, [tag])]
        if fitting:
            found.add(max(fitting, key=len))
    return found


def find_personal_tracks(sp, language, count, seen, years=None, genre="", artist_tags=None):
    """
    שירים של האמנים המועדפים על המשתמש. כשנבחר ז'אנר, רק אמנים מאותו ז'אנר,
    כדי שבפלייליסט רוק לא ייכנס אמן פופ. artist_tags: {id של אמן: תגיות}, למי שאין לו ז'אנרים בספוטיפיי.
    """
    artists = sp.current_user_top_artists(limit=20, time_range="medium_term")["items"]
    if genre:
        tags = artist_tags or {}
        artists = [a for a in artists if genre in genres_of(a.get("genres") or tags.get(a["id"], []))]
    random.shuffle(artists)
    pools = []
    for artist in artists[:5]:
        items = search_page(sp, f'artist:"{artist["name"]}"', 0)
        pools.append([
            t for t in items
            if t and accepted(t, language, years)
            and any(a["id"] == artist["id"] for a in t["artists"])
        ])
    return pick(pools, count, seen)


def separate_artists(results):
    """
    שירים של אותו אמן לא יופיעו ברצף, אם אפשר. בדרך כלל לוקחים את הראשון שאינו של האמן הקודם,
    אבל אמן שנשארו לו מחצית מהשירים או יותר חייב להיכנס עכשיו, אחרת הוא יישאר לבד בסוף ויצטרף ברצף.
    הסדר בתוך כל אמן נשמר.
    """
    def artist_of(track):
        return track["artists"][0][0] if track["artists"] else None

    remaining = list(results)
    ordered = []
    while remaining:
        last = artist_of(ordered[-1]) if ordered else None
        counts = Counter(artist_of(t) for t in remaining)
        urgent = [a for a, count in counts.items() if a is not None and a != last and count * 2 >= len(remaining)]
        wanted = urgent[0] if urgent else None
        index = next(
            (i for i, t in enumerate(remaining) if (artist_of(t) == wanted if urgent else artist_of(t) != last)), 0
        )
        ordered.append(remaining.pop(index))
    return ordered


# כמה שיר יכול לחרוג מהטווחים ולהיכנס רק כדי להשלים (סכום החריגות בכל התכונות, בסקלה של 0 עד 1)
NEAR_VIBE = 0.03
# כמה שירים משאר האינדקס נבדקים להשלמה (כל אחד שלא במטמון הוא בקשה ל-ReccoBeats, 40 בכל בקשה)
OTHER_TERMS_POOL = 300


def filter_by_vibe(pools, mood, event, wanted, ranges=None, tolerance=0.0):
    """
    משאיר רק שירים שמתאימים לאווירה (קצב, אנרגיה, שמחה) לפי ReccoBeats.
    שירים שלא עומדים בטווח נזרקים, והמובהקים ביותר נשארים בראש כל מאגר. עם tolerance נשארים גם
    שירים שחורגים מעט, אחרי המדויקים ולפי הקרבה לטווח. שיר בלי נתוני אווירה לא נכנס אף פעם.
    אם השירות לא עונה בכלל, מחזירים את המאגרים כמו שהם.
    """
    profile = profile_for(mood, event, ranges)
    if not profile:
        return pools
    ids = [t["id"] for pool in pools for t in pool if t.get("id")]
    features = get_features(ids)
    if not features:
        return pools
    filtered = []
    for pool in pools:
        scored = [(distance(features[t["id"]], profile), t) for t in pool if t.get("id") in features]
        fitting = [(d, t) for d, t in scored if d <= tolerance]
        # מדויקים (מרחק 0) קודם, המובהקים ביותר ראשונים. אחריהם הקרובים ביותר לטווח
        fitting.sort(key=lambda pair: (pair[0] > 0, pair[0] if pair[0] > 0 else -strength(features[pair[1]["id"]], profile)))
        # מספיק מועמדים לכל מקום, כדי ש-pick יוכל לבחור ויגוון
        filtered.append([t for _d, t in fitting[:max(wanted * 2, PAGE_SIZE)]])
    return filtered


def find_tracks(sp, genre, mood, event, language, count, personal=False, ranges=None, years=None, exclude=(),
                artist_tags=None):
    """
    מחזיר רשימת שירים (dict עם name, artist, uri) לפי הקריטריונים.
    exclude: כתובות של שירים שכבר בפלייליסט, כדי לא להביא אותם שוב (הוסף עוד שירים).
    artist_tags: תגיות של האמנים המועדפים, כדי לבחור מהם רק את אלה שמתאימים לז'אנר.
    """
    seen = set(exclude)
    results = []
    if personal:
        try:
            results = find_personal_tracks(sp, language, count // 2, seen, years, genre, artist_tags)
        except (SpotifyException, requests.RequestException) as error:
            # האמנים המועדפים הם תוספת. אם ספוטיפיי לא זמין, ממשיכים בלעדיהם
            print(f"[פלייליסטור] מדלגים על האמנים המועדפים: {error}")

    terms = build_terms(genre, mood, event, language)
    wanted = count - len(results)
    # כל מונח אוסף בערך פי שניים ממה שצריך, כדי שיהיה ממה לבחור
    per_term = max(PAGE_SIZE, -(-wanted * 2 // len(terms)))
    # המונחים נאספים במקביל, כך שבקשה לכמה ז'אנרים לא מחכה לכל אחד בתורו
    with ThreadPoolExecutor(max_workers=TERM_WORKERS) as pool:
        raw = list(pool.map(lambda term: collect_for_term(sp, term, language, per_term, years), terms))
    # filter_by_vibe מחזיר רשימות חדשות, כך שהשירים שלא עברו את הסינון נשארים ב-raw להשלמה
    results += pick(filter_by_vibe([list(p) for p in raw], mood, event, wanted, ranges), wanted, seen)
    vibe = (mood, event, ranges)
    if profile_for(*vibe):
        # חסרים שירים: קודם הקרובים ביותר לאווירה. שיר שלא מתאים בכלל לא נכנס, גם אם הרשימה תהיה קצרה יותר
        results += pick(
            filter_by_vibe([list(p) for p in raw], mood, event, wanted, ranges, NEAR_VIBE), count - len(results), seen
        )
    if profile_for(*vibe) and len(results) < count:
        # משלימים משירים שמתאימים לאווירה: קודם ממונחי ההשלמה של מצב הרוח, ובלי ז'אנר מסוים גם מכל שאר האינדקס
        extra = pool_terms(mood, language, terms)
        pooled = [t for term in extra for t in index_store.load_term(term)]
        if not genre:
            pooled += index_store.load_others(set(terms) | set(extra))
        pooled = list({t["id"]: t for t in pooled if t.get("id") and accepted(t, language, years)}.values())
        random.shuffle(pooled)
        results += pick(
            filter_by_vibe([pooled[:OTHER_TERMS_POOL]], mood, event, wanted, ranges, NEAR_VIBE),
            count - len(results), seen,
        )
    results += top_up(sp, raw, terms, language, years, count - len(results), seen, vibe)
    random.shuffle(results)
    return separate_artists(results)


# כמה סבבי השלמה לכל היותר, כשאין מספיק שירים. כל סבב מבקש פי שניים ממה שחסר
TOP_UP_ROUNDS = 2


def top_up(sp, raw, terms, language, years, missing, seen, vibe=None):
    """
    משלים שירים כשנמצאו פחות ממה שביקשת. קודם שירים מאותם מונחים שלא התאימו בדיוק לאווירה,
    אחר כך חיפוש ישיר בספוטיפיי (בלי האינדקס המקומי, שבו לפעמים יש מעט שירים למונח),
    ובסוף מונח כללי לפי השפה. הז'אנר, השפה והשנים תמיד נשמרים.
    """
    found = []
    has_vibe = bool(vibe and profile_for(*vibe))
    # בלי אווירה (ז'אנר בלבד) מושלמים שירים מאותם מונחים. עם אווירה זה כבר נעשה לפי הקרבה לטווח
    if missing > 0 and not has_vibe:
        found += pick(raw, missing, seen)
    broad = ["israeli"] if language == "עברית" else ["pop"]
    for _ in range(TOP_UP_ROUNDS):
        need = missing - len(found)
        if need <= 0:
            break
        search_terms = terms + [t for t in broad if t not in terms]
        per_term = max(PAGE_SIZE, -(-need * 2 // len(search_terms)))

        def search(term):
            try:
                return search_term(sp, term, language, per_term + len(seen), years)
            except (SpotifyException, requests.RequestException) as error:
                print(f"[פלייליסטור] השלמה דילגה על {term}: {error}")
                return []
        with ThreadPoolExecutor(max_workers=TERM_WORKERS) as pool:
            pools = list(pool.map(search, search_terms))
        if has_vibe:
            pools = filter_by_vibe(pools, *vibe[:2], need, vibe[2], NEAR_VIBE)
        added = pick(pools, need, seen)
        if not added:
            break
        found += added
    return found


def matches(term, tags):
    """האם מונח (למשל "israeli pop") מתאים לתגיות של אמן. כל מילה במונח צריכה להופיע בתגיות."""
    words = " ".join(tags).lower()
    return all(word in words for word in term.lower().split())


def filter_liked_by_vibe(scored, mood, event, ranges=None):
    """
    אותו סינון אווירה כמו בחיפוש, רק לשירים שאהבת. שירים שלא מתאימים לקצב ולאנרגיה נזרקים,
    והמובהקים ביותר מקבלים ניקוד גבוה יותר. אם השירות לא עונה, לא משנים כלום.
    """
    profile = profile_for(mood, event, ranges)
    if not profile or not scored:
        return scored
    features = get_features([track["id"] for _, track in scored if track.get("id")])
    if not features:
        return scored
    fitting = []
    for score, track in scored:
        found = features.get(track.get("id"))
        if found and distance(found, profile) == 0:
            fitting.append((score + strength(found, profile), track))
    return fitting


def find_liked_tracks(saved, artist_tags, genre, mood, event, language, count, ranges=None, years=None, exclude=()):
    """
    פלייליסט מתוך השירים שאהבת. artist_tags: {id של אמן: [ז'אנרים ותגיות]}.
    אם בחרת ז'אנר, נשארים רק שירים שהאמן שלהם מתאים לו. מצב רוח ואירוע מעדיפים שירים מתאימים.
    """
    extra_terms = GENRE_HINTS.get(mood, []) + EVENT_HINTS.get(event, [])
    scored = []
    for item in saved:
        track = item["track"]
        if track.get("uri") in exclude or not track.get("uri", "").startswith("spotify:track:"):
            continue
        if not accepted(track, language, years):
            continue
        tags = [t for a in track["artists"] for t in artist_tags.get(a.get("id"), [])]
        if genre and not matches(genre, tags):
            continue
        score = sum(matches(term, tags) for term in extra_terms) + random.random()
        scored.append((score, track))
    fitting = filter_liked_by_vibe(scored, mood, event, ranges)
    fitting.sort(key=lambda pair: pair[0], reverse=True)
    if len(fitting) < count:
        # לא מספיק שירים שמתאימים בדיוק לאווירה: משלימים מהשאר שמתאימים לז'אנר, לשפה ולשנים.
        # עם אווירה, רק שירים קרובים לטווח. בלי נתוני אווירה לא משלימים בשיר שאולי הפוך
        chosen = {track["uri"] for _, track in fitting}
        rest = sorted((pair for pair in scored if pair[1]["uri"] not in chosen), key=lambda pair: pair[0], reverse=True)
        profile = profile_for(mood, event, ranges)
        if profile:
            features = get_features([t["id"] for _, t in rest if t.get("id")])
            if features:
                rest = [pair for pair in rest if features.get(pair[1].get("id"))
                        and distance(features[pair[1]["id"]], profile) <= NEAR_VIBE]
                rest.sort(key=lambda pair: distance(features[pair[1]["id"]], profile))
        fitting += rest
    results = [to_result(track) for _, track in fitting[:count]]
    random.shuffle(results)
    return separate_artists(results)


# התיאור שהאפליקציה כותבת לפלייליסטים שהיא יוצרת. לפיו מזהים אותם ברשימה ובעריכה
PLAYLIST_DESCRIPTION = "נוצר ב-פלייליסטור"


def create_playlist(sp, name, uris, description=PLAYLIST_DESCRIPTION):
    """יוצר פלייליסט פרטי עם השירים. מחזיר (id, קישור בספוטיפיי)."""
    playlist = sp.current_user_playlist_create(name=name, public=False, description=description)
    # ספוטיפיי מקבל עד 100 שירים בכל בקשת הוספה
    for start in range(0, len(uris), 100):
        sp.playlist_add_items(playlist["id"], uris[start:start + 100])
    return playlist["id"], playlist["external_urls"]["spotify"]
