"""מצב אורח: בנייה בלי חשבון ספוטיפיי (האפליקציה מורשית רק ל-5 משתמשים), עם ייצוא במקום שמירה."""
import web
from conftest import FakeSpotify


def guest_client(client, monkeypatch):
    sp = FakeSpotify()
    monkeypatch.setattr(web, "guest_client", lambda: sp)
    assert client.get("/guest").headers["Location"] == "/build"
    return sp


def csrf_of(client):
    with client.session_transaction() as session:
        return session.setdefault("csrf", "guest-csrf")


def test_landing_page_offers_guest_entry(client):
    html = client.get("/").get_data(as_text=True)
    assert 'href="/guest"' in html and 'href="/login"' in html


def test_guest_can_open_build_form_without_personal_options(client, monkeypatch):
    guest_client(client, monkeypatch)
    html = client.get("/build").get_data(as_text=True)
    assert "אורח" in html and 'href="/login"' in html
    assert 'value="liked"' not in html and 'name="personal"' not in html


def test_guest_builds_a_preview_with_links_instead_of_saving(client, monkeypatch):
    sp = guest_client(client, monkeypatch)
    token = csrf_of(client)
    response = client.post("/build", data={"csrf": token, "genre_choice": "rock", "count": "8",
                                           "source": "liked", "personal": "on"})
    html = response.get_data(as_text=True)
    assert response.status_code == 200 and "שירים בשבילך" in html
    assert 'data-kind="links"' in html and "התחברות לשמירה בספוטיפיי" in html
    assert 'formaction="/build/more"' in html
    assert not [c for c in sp.calls if "current_user" in str(c)]


def test_guest_cannot_use_account_pages_or_save(client, monkeypatch):
    guest_client(client, monkeypatch)
    token = csrf_of(client)
    for path in ("/stats", "/saved-tracks", "/my-artists", "/my-playlists", "/existing-playlists", "/favourites"):
        assert client.get(path).headers["Location"].endswith("/login"), path
    response = client.post("/save", data={"csrf": token, "uri": "spotify:track:1", "title": "x"})
    assert response.headers["Location"].endswith("/login")


def test_guest_more_button_and_preview_lookup_work(client, monkeypatch):
    guest_client(client, monkeypatch)
    token = csrf_of(client)
    client.post("/build", data={"csrf": token, "genre_choice": "rock", "count": "8"})
    assert client.get("/preview?artist=a&title=b").status_code == 200


def test_logging_out_of_guest_blocks_build_again(client, monkeypatch):
    guest_client(client, monkeypatch)
    client.get("/logout")
    assert client.get("/build").headers["Location"].endswith("/login")


def test_guest_client_failure_redirects_to_login(client, monkeypatch):
    monkeypatch.setattr(web, "guest_client", lambda: None)
    client.get("/guest")
    assert client.get("/build").headers["Location"].endswith("/login")


def test_guest_page_in_english(client, monkeypatch):
    guest_client(client, monkeypatch)
    token = csrf_of(client)
    client.post("/lang", data={"csrf": token, "lang": "en", "back": "/"})
    html = client.post("/build", data={"csrf": token, "genre_choice": "rock", "count": "8"}).get_data(as_text=True)
    assert "Copy Spotify links" in html and "Log in to save on Spotify" in html and "browsing as a guest" in html


def test_account_outside_the_allowlist_gets_a_friendly_page_and_guest_mode(client, monkeypatch):
    import spotipy
    sp = FakeSpotify()

    def forbidden(*args, **kwargs):
        raise spotipy.SpotifyException(403, -1, "User not registered in the Developer Dashboard")

    sp.current_user_saved_tracks = forbidden
    monkeypatch.setattr(web, "get_spotify_client", lambda: sp)
    with client.session_transaction() as session:
        session["token_info"] = {"access_token": "x"}
        session["scope"] = web.SCOPE
        session["user_id"] = "tester"
    response = client.get("/saved-tracks")
    html = response.get_data(as_text=True)
    assert response.status_code == 403 and "לא מאושר באפליקציה" in html and 'href="/build"' in html
    with client.session_transaction() as session:
        assert "token_info" not in session and session["guest"] and session["user_id"].startswith("guest-")


def test_guests_share_one_build_budget(client, monkeypatch):
    import web
    monkeypatch.setattr(web, "GUEST_BUILD_LIMIT", (2, 600))
    client.get("/guest")
    with client.session_transaction() as s:
        s["csrf"] = "t"
    codes = [client.post("/build", data={"csrf": "t"}, headers={"X-Forwarded-For": f"9.9.9.{n}"}).status_code for n in range(3)]
    assert codes[2] == 429 and 429 not in codes[:2]
