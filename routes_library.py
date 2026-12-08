"""
הספרייה של המשתמש: השירים שאהבתי, האמנים שאני אוהב, והסטטיסטיקות עם כרטיס השיתוף.
"""
import json
import os
import time
from collections import Counter
from html import escape
from flask import redirect, request, session
from lastfm import get_tags_for_artists
import library
import taste
import themes
from i18n import _
from urllib.parse import urlsplit
from previews import preview_url
from engine import to_result, album_year
from vibes import get_features
import web
from web import (
    GENRE_NAMES, app, cell, cover, current_vibe, decade_label, format_rank, header, liked_artist_tags, page,
    spotify_link, stat_boxes, user_id, youtube_link,
)
from scripts import COPY_JS, EXPORT_JS, RECEIPT_JS, LAZY_PLAY_JS, SAVE_CARD_JS, SAVED_JS, TABLE_JS


@app.route("/saved-tracks")
def saved_tracks():
    sp = web.get_spotify_client()
    if sp is None:
        return redirect("/login")

    uid = user_id(sp)
    saved = library.cached(uid, "saved", lambda: library.all_saved_tracks(sp))
    track_ranks, _objects = library.cached(uid, "top_tracks", lambda: library.top_ranks(sp, "tracks"))

    tracks = []
    for item in saved:
        track = item["track"]
        result = to_result(track)
        result.update(
            album=track.get("album", {}).get("name", ""),
            added=item.get("added_at", "")[:10],
            duration=track.get("duration_ms") or 0,
            rank=library.best_rank(track_ranks.get(track["id"])),
        )
        tracks.append(result)

    columns = [("", None), ("", None), ("", None), (_("שיר"), "text"), (_("אמן"), "text"), (_("אלבום"), "text"),
               (_("נוסף"), "text"), (_("אורך"), "num"), (_("דירוג"), "num")]
    # הטבלה נבנית בדפדפן (SAVED_JS) מהנתונים המקוצרים: פי 4 פחות מאשר שורות HTML מוכנות
    rows = [
        [t["uri"], t["name"], t["artists"], t["album_id"] or "", t["album"], short_image(t["image"]),
         t["added"], t["duration"], t["rank"][0] if t["rank"] else 0, format_rank(t["rank"])]
        for t in tracks
    ]
    texts = {"check": _("לסמן את {a0}"), "play": _("השמעת קטע מ{a0}"), "open": _("פתיחה בספוטיפיי"),
             "youtube": _("חיפוש ביוטיוב")}

    artists_count = len({a for t in tracks for a, _name in t["artists"]})
    total_hours = sum(t["duration"] for t in tracks) / 3_600_000
    note = (
        _('<p class="note">לחיצה על ▶ משמיעה קטע מהשיר (ואם אין, נפתח נגן ספוטיפיי בתחתית). "דירוג" הוא המקום של השיר '
        "ב-50 השירים שאתם הכי שומעים (ב-4 השבועות האחרונים, ב-6 החודשים האחרונים, או בכל הזמנים).</p>")
    )
    return page(
        _("<h1>כל השירים שאהבתי</h1>")
        + stat_boxes([(_("שירים"), len(tracks)), (_("אמנים"), artists_count), (_("שעות האזנה ברשימה"), f"{total_hours:.1f}")])
        + '<details class="more-options help">' + _('<summary>איך משתמשים בדף הזה?</summary>') + note
        + _('<p class="note">טיפ: חפשו אמן או אלבום, לחצו "סמן את כל המוצגים", ואז "צור פלייליסט". ')
        + _('לפלייליסט לפי ז\'אנר או מצב רוח מתוך השירים שאהבתם, השתמשו ב<a href="/build">יצירת פלייליסט</a>.</p>')
        + '</details>'
        + _('<input type="text" class="search" data-table="tracks" placeholder="חיפוש שיר, אמן או אלבום...">')
        + '<form method="post" action="/save">'
        + '<div class="toolbar">'
        + _('<label class="field">שם לפלייליסט מהשירים שסימנתי')
        + _('<input type="text" name="title" value="פלייליסטור - השירים שאהבתי" maxlength="100"></label>')
        + _('<button type="button" class="btn secondary" data-check-visible="tracks">סמן את כל המוצגים</button>')
        + _('<button type="submit" class="btn">צור פלייליסט מהמסומנים</button>')
        + "</div>"
        + export_toolbar("tracks")
        + f'<div class="table-wrap"><table id="tracks" class="sortable numbered"><thead>{header(columns)}</thead>'
        + "<tbody></tbody></table></div>"
        + _('<noscript><p class="note">כדי לראות את הרשימה צריך לאפשר JavaScript בדפדפן.</p></noscript>')
        + "</form>"
        + f'<script type="application/json" id="tracks-data">{json_for_page(rows)}</script>',
        title=_("כל השירים שאהבתי"), wide=True,
        script=SAVED_JS.replace("__T__", json.dumps(texts, ensure_ascii=False)) + TABLE_JS + LAZY_PLAY_JS + export_js(),
    )


def export_toolbar(source):
    """
    כפתורי ייצוא של רשימת שירים: העתקה כטקסט (לוואטסאפ, להערות) או הורדה כקובץ CSV (לאקסל).
    source: "tracks" לטבלת השירים שאהבתי, "playlist" לתצוגה המקדימה. מיוצאים השירים המסומנים, ואם אין, כל המוצגים.
    """
    return (
        f'<div class="toolbar export" data-export="{source}">'
        f'<button type="button" class="btn secondary" data-kind="copy">{escape(_("📋 העתקת הרשימה"))}</button>'
        f'<button type="button" class="btn secondary" data-kind="csv">{escape(_("⬇️ הורדה כקובץ (CSV)"))}</button>'
        + (f'<button type="button" class="btn secondary" data-kind="links">{escape(_("🔗 העתקת קישורי ספוטיפיי"))}</button>'
           if source == "playlist" else "")
        + "</div>"
        + (_('<p class="note">🔁 בלי חיבור לספוטיפיי? העתיקו את הרשימה והדביקו אותה ב-<a href="https://www.tunemymusic.com/transfer" target="_blank" rel="noopener">TuneMyMusic</a> (מקור: טקסט). הוא יוצר ממנה פלייליסט בספוטיפיי, Apple Music או YouTube Music.</p>')
           if source == "playlist" else "")
    )


def export_js():
    texts = {"copied": _("✅ הועתק"), "empty": _("אין שירים לייצא."), "song": _("שיר"), "artist": _("אמן"),
             "album": _("אלבום")}
    return EXPORT_JS.replace("__X__", json.dumps(texts, ensure_ascii=False))


SPOTIFY_IMAGES = "https://i.scdn.co/image/"


def short_image(url):
    """כתובת תמונה של ספוטיפיי בלי ההתחלה הקבועה (SAVED_JS מוסיף אותה בחזרה)."""
    return url[len(SPOTIFY_IMAGES):] if url.startswith(SPOTIFY_IMAGES) else url


def json_for_page(value):
    """JSON שאפשר לשים בתוך תגית script בעמוד: "</" היה סוגר את התגית באמצע."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


@app.route("/preview")
def preview_lookup():
    """כתובת קטע של 30 שניות לשיר, לכפתור ▶ בטבלת השירים שאהבת. נטען רק כשלוחצים."""
    if not (session.get("token_info") or web.is_guest()):
        return {"url": ""}, 401
    url = preview_url(request.args.get("artist", ""), request.args.get("title", ""))
    return {"url": url}


@app.route("/my-artists")
def my_artists():
    sp = web.get_spotify_client()
    if sp is None:
        return redirect("/login")

    uid = user_id(sp)
    saved = library.cached(uid, "saved", lambda: library.all_saved_tracks(sp))
    followed = library.cached(uid, "followed", lambda: library.followed_artists(sp))
    artist_ranks, artist_objects = library.cached(uid, "top_artists", lambda: library.top_ranks(sp, "artists"))
    artists = library.collect_artists(saved, followed, artist_ranks, artist_objects)

    # תגיות מ-Last.fm רק לאמנים בלי ז'אנר מספוטיפיי שאתה עוקב אחריהם או שומע הרבה, כדי שהעמוד ייטען מהר
    need_tags = [a for a in artists if not a["genres"] and (a["followed"] or a["rank"])]
    for a, tags in zip(need_tags, get_tags_for_artists([a["name"] for a in need_tags])):
        a["genres"] = tags

    columns = [("", None), (_("אמן"), "text"), (_("שירים שאהבתי"), "num"),
               (_("הדירוג שלך"), "num"), (_("ז'אנרים"), "text"), (_("עוקב"), "num")]
    artists.sort(key=lambda a: (a["rank"][0] if a["rank"] else 999, -a["liked"]))
    rows = []
    for a in artists:
        row = (
            f"<td>{spotify_link('', 'artist', a['id'], cover(a['image']))}</td>"
            + cell(a["name"], cls="name", html=spotify_link(a["name"], "artist", a["id"]) + youtube_link(a["name"], a["name"]))
            + cell(a["liked"])
            + cell(format_rank(a["rank"]), -a["rank"][0] if a["rank"] else "")
            + cell(", ".join(a["genres"][:3]), cls="name muted")
            + cell("✓" if a["followed"] else "", 1 if a["followed"] else 0)
        )
        # שלושת האמנים שהכי שומעים מודגשים ומונפשים (מדליה זהב, כסף וארד)
        hot = f' class="hot hot{a["rank"][0]}"' if a["rank"] and a["rank"][0] <= 3 else ""
        rows.append(f"<tr{hot}>{row}</tr>")

    # בעברית הקופסה האחרונה מוצגת הכי שמאלה
    return page(
        _("<h1>כל האמנים שאני אוהב</h1>")
        + stat_boxes([
            (_("אמנים"), len(artists)),
            (_("בין המובילים שלי"), sum(1 for a in artists if a["rank"])),
            (_("אני עוקב אחריהם"), sum(a["followed"] for a in artists)),
        ])
        + _('<input type="text" class="search" data-table="artists" placeholder="חיפוש אמן או ז\'אנר...">')
        + f'<div class="table-wrap"><table id="artists" class="sortable numbered"><thead>{header(columns)}</thead>'
        + f'<tbody>{"".join(rows)}</tbody></table></div>',
        title=_("כל האמנים שאני אוהב"), wide=True, script=TABLE_JS,
    )


def bar_chart(rows):
    """שורות (שם, כמות) כגרף עמודות אופקיות. העמודה הארוכה ביותר היא 100%."""
    top = max((count for _label, count in rows), default=1) or 1
    # מודגשת ומונפשת השורה עם הכי הרבה (ראו .bar-row.top), ולא הראשונה: עשורים, למשל, מסודרים לפי זמן.
    # אם כל השורות שוות אין מובילה, ובשוויון בין כמה שורות כולן מודגשות
    leaders = {i for i, (_label, count) in enumerate(rows) if count == top}
    if len(rows) > 1 and len(leaders) == len(rows):
        leaders = set()
    return '<div class="bars">' + "".join(
        f'<div class="bar-row{" top" if i in leaders else ""}"><span>{escape(label)}</span>'
        f'<span class="track"><span class="fill" style="width:{count * 100 // top}%"></span></span>'
        f'<span class="num">{count}</span></div>'
        for i, (label, count) in enumerate(rows)
    ) + "</div>"


RECEIPT_WIDTH = 34


def receipt_text(artists, total, date):
    """
    "קבלה" של האמנים האהובים, כטקסט במרווח אחיד (מתאים לוואטסאפ ולסטורי): שורה לכל אמן עם כמות השירים.
    artists: [(שם, כמות)]. שם ארוך נחתך, כדי שהשורות יישארו באותו רוחב.
    """
    line = "-" * RECEIPT_WIDTH
    rows = []
    for name, count in artists:
        shown = name if len(name) <= RECEIPT_WIDTH - 6 else name[:RECEIPT_WIDTH - 7] + "…"
        rows.append(f"{shown}{str(count).rjust(RECEIPT_WIDTH - len(shown))}")
    return "\n".join(
        [_("🧾 הקבלה המוזיקלית שלי").center(RECEIPT_WIDTH), date.center(RECEIPT_WIDTH), line]
        + rows
        + [line, f"{_('סה״כ שירים')}{str(total).rjust(RECEIPT_WIDTH - len(_('סה״כ שירים')))}", line,
           _("תודה שהקשבתם 🎧").center(RECEIPT_WIDTH)]
    )


def meters(rows):
    """שורות (שם, אחוז 0 עד 100) כמדדים: רוחב העמודה הוא האחוז עצמו, ולא יחסי לשורה הגדולה ביותר."""
    return '<div class="bars meters">' + "".join(
        f'<div class="bar-row"><span>{escape(label)}</span>'
        f'<span class="track"><span class="fill" style="width:{value}%"></span></span>'
        f'<span class="num">{value}%</span></div>'
        for label, value in rows
    ) + "</div>"


# כמה מהשירים האחרונים שאהבתם נכנסים לפרופיל המוזיקלי. 4 בקשות ל-ReccoBeats לכל היותר, כדי שהעמוד ייטען מהר
PROFILE_SAMPLE = 160


def music_profile(uid, saved):
    """הפרופיל (taste.mood_profile) של השירים האחרונים שאהבתם. נשמר רק כשהצליח, כדי לנסות שוב אם השירות לא ענה."""
    def load():
        ids = [item["track"]["id"] for item in saved[:PROFILE_SAMPLE] if item["track"].get("id")]
        found = get_features(ids)
        return taste.mood_profile([found.get(i) for i in ids])
    profile = library.cached(uid, "mood_profile", load)
    if profile is None:
        library.forget(uid, "mood_profile")
    return profile


def badge(emoji, title, text):
    """תיבה עם אמוג'י גדול, כותרת ושורת הסבר (כמו "הווייב שלך" בדף הבית)."""
    return (
        f'<div class="vibe"><span class="vibe-emoji" aria-hidden="true">{emoji}</span>'
        f'<span class="vibe-text"><b>{escape(title)}</b><span>{escape(text)}</span></span></div>'
    )


def profile_html(profile, popular):
    """הפרופיל המוזיקלי: הטיפוס, מדדי האווירה, הקצב הממוצע, וכמה הטעם מיינסטרים. ריק אם אין נתונים."""
    if not profile and not popular:
        return ""
    html = _("<h2>🧬 הפרופיל המוזיקלי שלי</h2>")
    if profile:
        emoji, name, text = taste.personality(profile)
        labels = {"energy": _("⚡ אנרגיה"), "danceability": _("💃 ריקוד"), "valence": _("😊 שמחה"),
                  "acousticness": _("🎻 אקוסטי")}
        rows = [(labels[key], round(profile[key] * 100)) for key in taste.PROFILE_FEATURES if profile.get(key) is not None]
        html += (
            _('<p class="note">לפי {a0} השירים האחרונים שאהבתם שיש עליהם נתוני אווירה.</p>', a0=profile["tracks"])
            + badge(emoji, _("הטיפוס המוזיקלי שלכם: {a0}", a0=_(name)), _(text))
            + meters(rows)
        )
        if profile.get("tempo"):
            html += _('<p class="note">🥁 קצב ממוצע: {a0} BPM</p>', a0=round(profile["tempo"]))
    if popular:
        average, emoji, name, text = popular
        html += badge(emoji, _("כמה הטעם שלכם מיינסטרים: {a0}%", a0=average), f"{_(name)}. {_(text)}")
    return html


def receipt_html(top_artists, total):
    """הקבלה על המסך, עם כפתור העתקה. ריקה אם אין אמנים."""
    if not top_artists:
        return ""
    text = receipt_text(top_artists, total, time.strftime("%d.%m.%Y"))
    return (
        _("<h2>🧾 הקבלה שלי</h2>")
        + f'<pre class="receipt" id="receipt-text" dir="ltr">{escape(text)}</pre>'
        + f'<div class="toolbar"><button type="button" class="btn secondary" id="copy-receipt">'
        f'{escape(_("📋 העתקת הקבלה"))}</button></div>'
    )


@app.route("/stats")
def my_stats():
    """גרף ז'אנרים ועשורים, האמנים הכי אהובים, וכרטיס טקסט לשיתוף. מבוסס על השירים שאהבתם."""
    sp = web.get_spotify_client()
    if sp is None:
        return redirect("/login")

    uid = user_id(sp)
    saved = library.cached(uid, "saved", lambda: library.all_saved_tracks(sp))
    if not saved:
        return page(
            _("<h1>הסטטיסטיקות שלי</h1>"
            '<p class="note">עדיין אין שירים שאהבתם בספוטיפיי. שמרו כמה שירים, ואז תופיע כאן התמונה המלאה.</p>')
        )
    tags = liked_artist_tags(sp, uid, saved)

    decades, artist_counts, names = Counter(), Counter(), {}
    for item in saved:
        track = item["track"]
        year = album_year(track)
        if year:
            decades[year // 10 * 10] += 1
        for a in track["artists"]:
            if a.get("id"):
                artist_counts[a["id"]] += 1
                names[a["id"]] = a["name"]
    # ז'אנר נספר לפי כמות השירים שאהבתם מהאמנים שלו, כדי שאמן שאוהבים הרבה ישפיע יותר
    genre_counts = Counter()
    for artist_id, count in artist_counts.items():
        for tag in set(tags.get(artist_id, [])):
            genre_counts[tag] += count

    top_artists = [(names[i], c) for i, c in artist_counts.most_common(10)]
    top_genres = [(_(GENRE_NAMES.get(tag, tag)), c) for tag, c in genre_counts.most_common(10)]
    decade_rows = [(decade_label(decade), c) for decade, c in sorted(decades.items())]

    # הכרטיס בלי אמוג'י (ראו share_card_svg), והטקסט לשיתוף עם אמוג'י
    tiles, lines = [], [_("🎧 ככה נשמע הטעם המוזיקלי שלי"), _("❤️ {a0:,} שירים שאהבתי. אפס חרטות 😎", a0=len(saved))]
    if top_artists:
        tiles.append((_("האמן שהכי אהבתי"), top_artists[0][0]))
        lines.append(_("🎤 האמן שהכי אהבתי: {a0}", a0=top_artists[0][0]))
    if top_genres:
        tiles.append((_("הז'אנר המוביל"), top_genres[0][0]))
        lines.append(_("🎶 הז'אנר המוביל: {a0}", a0=top_genres[0][0]))
    if decades:
        best_decade = decade_label(max(decades.items(), key=lambda kv: kv[1])[0])
        tiles.append((_("העשור האהוב"), best_decade))
        lines.append(_("📅 העשור האהוב: {a0}", a0=best_decade))
    if len(top_artists) >= 3:
        medals = ("🥇", "🥈", "🥉")
        lines.append(_("🏆 הטופ 3 שלי: ") + "  ".join(f"{m} {name}" for m, (name, _count) in zip(medals, top_artists)))
    profile = music_profile(uid, saved)
    popular = taste.mainstream([item["track"].get("popularity") for item in saved])
    if profile:
        lines.append(_("🧬 הטיפוס המוזיקלי שלי: {a0}", a0=_(taste.personality(profile)[1])))
    lines.append(_("👀 חושבים שיש לכם טעם יותר טוב? תוכיחו 👉 {a0}", a0=public_site()))
    card_text = "\n".join(lines)
    theme = current_vibe()["theme"]

    genres_html = (
        bar_chart(top_genres) if top_genres
        else _('<p class="note">עוד אין מספיק תגיות ז\'אנר לאמנים שאהבתם.</p>')
    )
    return page(
        _("<h1>הסטטיסטיקות שלי</h1>")
        + stat_boxes([(_("שירים שאהבתי"), len(saved)), (_("אמנים שונים"), len(artist_counts))])
        + profile_html(profile, popular)
        + _("<h2>ז'אנרים שאתם הכי אוהבים</h2>")
        + _('<p class="note">לפי התגיות של האמנים שאהבתם. ככל שיש לכם יותר שירים מאמן, הוא שוקל יותר.</p>')
        + genres_html
        + _("<h2>עשורים</h2>")
        + (bar_chart(decade_rows) if decade_rows else _('<p class="note">אין מידע על שנות היציאה.</p>'))
        + _("<h2>האמנים שאהבתם הכי הרבה</h2>")
        + bar_chart(top_artists)
        + receipt_html(top_artists, len(saved))
        + _("<h2>📸 כרטיס לשיתוף</h2>")
        + '<div class="share">'
        + share_card_svg(len(saved), tiles, theme)
        + _('<div><p class="note" style="margin-top:0">מוכן לסטורי או לפוסט. שתפו את התמונה, '
        'או העתיקו את הטקסט לוואטסאפ.</p>')
        + '<div class="toolbar">'
        + _('<button type="button" class="btn" id="share-card" hidden>📲 שיתוף</button>')
        + _('<button type="button" class="btn secondary" id="save-card">⬇️ שמירה כתמונה</button></div>')
        + _("<textarea id=\"card-text\" class=\"copy\" readonly aria-label=\"טקסט לשיתוף\">{a0}</textarea>", a0=escape(card_text))
        + _('<div class="toolbar"><button type="button" class="btn secondary" id="copy-card">📋 העתקת טקסט</button></div>')
        + "</div></div>"
        + _('<p><a href="/">חזרה לדף הבית</a></p>'),
        title=_("הסטטיסטיקות שלי"), wide=True, script=COPY_JS + SAVE_CARD_JS + RECEIPT_JS,
    )


CARD_WIDTH, CARD_HEIGHT = 1080, 1350


def public_site():
    """כתובת האתר לשיתוף, למשל https://example.ngrok-free.dev, לפי כתובת החזרה של ספוטיפיי."""
    parts = urlsplit(os.getenv("SPOTIFY_REDIRECT_URI") or request.host_url)
    return f"{parts.scheme}://{parts.netloc}"


def share_card_svg(total, tiles, theme):
    """
    כרטיס לשיתוף בגודל 1080 על 1350, היחס של פוסט באינסטגרם. הדפדפן ממיר אותו ל-PNG (ראו SAVE_CARD_JS).
    tiles: עד שלוש שורות (כותרת, ערך). הכול ממורכז, כדי שהעברית לא תתהפך בתמונה שנוצרת מחוץ לעמוד.
    בלי אמוג'י, כי הם לא נראים נכון בתמונה שנוצרת בדפדפן.
    """
    t = themes.THEMES.get(theme, themes.THEMES["default"])
    c1, c2, c3 = t["colors"]
    accent = t["accent"]
    mid = CARD_WIDTH // 2

    def text(y, size, content, fill="#ffffff", weight="400", opacity="1"):
        return (
            f'<text x="{mid}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'fill-opacity="{opacity}" text-anchor="middle">{escape(content)}</text>'
        )

    tile_html = ""
    for i, (label, value) in enumerate(tiles[:3]):
        y = 600 + i * 170
        tile_html += (
            f'<rect x="90" y="{y}" width="900" height="146" rx="36" fill="#ffffff" fill-opacity="0.07" '
            'stroke="#ffffff" stroke-opacity="0.14" stroke-width="2"/>'
            + text(y + 52, 32, label, "#ffffff", "400", "0.7")
            + text(y + 112, 54, value[:26], "#ffffff", "700")
        )
    # עמודי אקולייזר קטנים בתחתית, כקישוט
    bars = "".join(
        f'<rect x="{150 + i * 32}" y="{1196 - h}" width="18" height="{h}" rx="9" fill="url(#card-accent)" fill-opacity="0.8"/>'
        for i, h in enumerate([28, 52, 76, 44, 92, 60, 36, 84, 56, 98, 40, 70, 30, 88, 62, 46, 80, 34, 66, 50, 90, 38, 58])
    )
    return (
        _("<svg id=\"card-svg\" class=\"share-svg\" xmlns=\"http://www.w3.org/2000/svg\" role=\"img\" aria-label=\"כרטיס הטעם המוזיקלי שלי\" width=\"{a0}\" height=\"{a1}\" viewBox=\"0 0 {a2} {a3}\" direction=\"rtl\" font-family=\"Segoe UI, Arial, sans-serif\"><defs><radialGradient id=\"glow1\" cx=\"0.15\" cy=\"0.1\" r=\"0.75\"><stop offset=\"0\" stop-color=\"{a4}\" stop-opacity=\"0.75\"/><stop offset=\"1\" stop-color=\"{a5}\" stop-opacity=\"0\"/></radialGradient><radialGradient id=\"glow2\" cx=\"0.95\" cy=\"0.75\" r=\"0.7\"><stop offset=\"0\" stop-color=\"{a6}\" stop-opacity=\"0.65\"/><stop offset=\"1\" stop-color=\"{a7}\" stop-opacity=\"0\"/></radialGradient><radialGradient id=\"glow3\" cx=\"0.2\" cy=\"1\" r=\"0.55\"><stop offset=\"0\" stop-color=\"{a8}\" stop-opacity=\"0.45\"/><stop offset=\"1\" stop-color=\"{a9}\" stop-opacity=\"0\"/></radialGradient><linearGradient id=\"card-accent\" x1=\"0\" y1=\"0\" x2=\"1\" y2=\"0\"><stop offset=\"0\" stop-color=\"{a10}\"/><stop offset=\"1\" stop-color=\"{a11}\"/></linearGradient></defs><rect width=\"{a12}\" height=\"{a13}\" fill=\"#0f1016\"/><rect width=\"{a14}\" height=\"{a15}\" fill=\"url(#glow1)\"/><rect width=\"{a16}\" height=\"{a17}\" fill=\"url(#glow2)\"/><rect width=\"{a18}\" height=\"{a19}\" fill=\"url(#glow3)\"/><rect x=\"{a20}\" y=\"80\" width=\"300\" height=\"64\" rx=\"32\" fill=\"#ffffff\" fill-opacity=\"0.1\"/>", a0=CARD_WIDTH, a1=CARD_HEIGHT, a2=CARD_WIDTH, a3=CARD_HEIGHT, a4=c1, a5=c1, a6=c2, a7=c2, a8=c3, a9=c3, a10=c1, a11=accent, a12=CARD_WIDTH, a13=CARD_HEIGHT, a14=CARD_WIDTH, a15=CARD_HEIGHT, a16=CARD_WIDTH, a17=CARD_HEIGHT, a18=CARD_WIDTH, a19=CARD_HEIGHT, a20=mid - 150)
        + text(124, 32, _("פלייליסטור"), "#ffffff", "600", "0.9")
        + text(260, 80, _("הטעם המוזיקלי שלי"), "#ffffff", "700")
        + text(450, 180, f"{total:,}", accent, "800")
        + text(520, 44, _("שירים שאהבתי. אפס חרטות."), "#ffffff", "400", "0.78")
        + tile_html
        + bars
        + text(1280, 34, _("חושבים שיש לכם טעם יותר טוב? בדקו בפלייליסטור"), "#ffffff", "600", "0.85")
        + "</svg>"
    )
