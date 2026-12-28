"""Front to Back — a log of albums listened to from the first track to the last.

Type an album name; the server looks it up (iTunes Search API, falling back to
MusicBrainz + Cover Art Archive), downloads the cover once into data/covers/,
and serves everything itself. SQLite in data/ftb.db. Single-user, password login.
"""
import json
import os
import re
import secrets
import sqlite3
import time
import unicodedata
from datetime import date
from functools import wraps
from pathlib import Path

import requests
from PIL import Image
from markupsafe import escape
from dig import Dig, key_of
from flask import (Flask, abort, g, jsonify, redirect, request, send_from_directory,
                   session)

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
COVERS = DATA / "covers"
COVERS.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA / "ftb.db"


def _load_env():
    f = BASE / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env()
PASSWORD = os.environ["FTB_PASSWORD"]
app = Flask(__name__, static_folder=None)
app.secret_key = os.environ["FTB_SECRET"]
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("FTB_SECURE_COOKIE", "1") == "1",
                  PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 180,
                  MAX_CONTENT_LENGTH=12 * 1024 * 1024)

HTTP = requests.Session()
HTTP.headers["User-Agent"] = "FrontToBack/0.1 (personal album log)"

SCHEMA = """
CREATE TABLE IF NOT EXISTS albums(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL, year TEXT,
  genre TEXT, tracks TEXT, runtime_ms INTEGER, cover TEXT, source TEXT, source_id TEXT,
  rating INTEGER DEFAULT 0, created REAL);
CREATE UNIQUE INDEX IF NOT EXISTS albums_src ON albums(source, source_id) WHERE source_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS listens(
  id INTEGER PRIMARY KEY, album_id INTEGER NOT NULL REFERENCES albums(id),
  date TEXT NOT NULL, notes TEXT DEFAULT '', created REAL, deleted REAL);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
"""


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def _close(_):
    d = g.pop("db", None)
    if d:
        d.close()


with sqlite3.connect(DB_PATH) as c:
    c.executescript(SCHEMA)
    if "color" not in [r[1] for r in c.execute("PRAGMA table_info(albums)")]:
        c.execute("ALTER TABLE albums ADD COLUMN color TEXT")  # a cover's main colour, for shelf spines
    lcols = [r[1] for r in c.execute("PRAGMA table_info(listens)")]
    if "outcome" not in lcols:   # 'finished' (front to back), 'bailed' (couldn't get through it), 'listening' (in progress)
        c.execute("ALTER TABLE listens ADD COLUMN outcome TEXT NOT NULL DEFAULT 'finished'")
    if "stopped_at" not in lcols:  # roughly which track a bailed listen ended on, or where a listening one is up to
        c.execute("ALTER TABLE listens ADD COLUMN stopped_at INTEGER")
    # ratings: five stars became three tiers (1 Good, 2 Loved, 3 Essential). Convert old values once.
    if not c.execute("SELECT 1 FROM settings WHERE k='rating_scale'").fetchone():
        c.execute("""UPDATE albums SET rating = CASE WHEN rating >= 5 THEN 3 WHEN rating = 4 THEN 2
                     WHEN rating >= 1 THEN 1 ELSE 0 END""")
        c.execute("INSERT INTO settings(k, v) VALUES('rating_scale', 'tiers')")


# ---------- auth ----------
def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if not session.get("ok"):
            if request.path.startswith("/api/"):
                return jsonify(error="login required"), 401
            return redirect("/login")
        return f(*a, **k)
    return w


# ---------- sharing: a read-only public view of the library ----------
PUBLIC_URL = os.environ.get("FTB_PUBLIC_URL", "https://music.brkovic.duckdns.org").rstrip("/")
SETTING_DEFAULTS = {"public": "1", "notes": "1", "now": "0", "bailed": "0", "listening": "1", "name": ""}


def settings():
    out = dict(SETTING_DEFAULTS)
    out.update({k: v for k, v in db().execute("SELECT k, v FROM settings") if k in SETTING_DEFAULTS})
    return out


def is_owner():
    return bool(session.get("ok"))


def can_view():
    return is_owner() or settings()["public"] == "1"


def view_required(f):
    """Readable by the owner, and by anyone while the library is shared."""
    @wraps(f)
    def w(*a, **k):
        if not can_view():
            if request.path.startswith("/api/"):
                return jsonify(error="login required"), 401
            return redirect("/login")
        return f(*a, **k)
    return w


@app.get("/api/me")
def api_me():
    st = settings()
    return jsonify(owner=is_owner(), public=st["public"] == "1", notes=st["notes"] == "1" or is_owner(),
                   now=st["now"] == "1", bailed=st["bailed"] == "1", listening=st["listening"] == "1",
                   name=st["name"], url=PUBLIC_URL)


@app.post("/api/settings")
@login_required
def api_settings():
    b = request.get_json(force=True) or {}
    d = db()
    for k in ("public", "notes", "now", "bailed", "listening"):
        if k in b:
            d.execute("INSERT OR REPLACE INTO settings(k, v) VALUES(?, ?)", (k, "1" if b[k] else "0"))
    if "name" in b:
        d.execute("INSERT OR REPLACE INTO settings(k, v) VALUES(?, ?)", ("name", str(b["name"] or "").strip()[:60]))
    d.commit()
    return api_me()


@app.get("/login")
def login_page():
    if is_owner():
        return redirect("/")
    return send_from_directory(BASE / "static", "login.html")


@app.post("/login")
def login():
    if secrets.compare_digest(request.form.get("password", ""), PASSWORD):
        session.permanent = True
        session["ok"] = True
        return redirect("/")
    time.sleep(1)
    return redirect("/login?bad=1")


@app.post("/logout")
def logout():
    session.clear()
    return redirect("/login")


# ---------- metadata lookup ----------
def _big_art(url):
    return re.sub(r"/\d+x\d+bb\.", "/1000x1000bb.", url or "")


def search_itunes(q):
    r = HTTP.get("https://itunes.apple.com/search",
                 params={"term": q, "entity": "album", "limit": 12, "media": "music"}, timeout=8)
    r.raise_for_status()
    out = []
    for x in r.json().get("results", []):
        out.append({"source": "itunes", "source_id": str(x["collectionId"]),
                    "title": x.get("collectionName", ""), "artist": x.get("artistName", ""),
                    "year": (x.get("releaseDate") or "")[:4], "genre": x.get("primaryGenreName", ""),
                    "track_count": x.get("trackCount"),
                    "thumb": (x.get("artworkUrl100") or "").replace("100x100bb", "300x300bb")})
    albums = [x for x in out if not x["title"].endswith(" - Single")]
    return albums or out


def search_musicbrainz(q):
    params = {"query": f"({q}) AND primarytype:album", "fmt": "json", "limit": 8}
    r = HTTP.get("https://musicbrainz.org/ws/2/release-group/", params=params, timeout=8)
    if r.status_code == 503:  # MusicBrainz rate limit; one polite retry
        time.sleep(1.2)
        r = HTTP.get("https://musicbrainz.org/ws/2/release-group/", params=params, timeout=8)
    r.raise_for_status()
    out = []
    for x in r.json().get("release-groups", []):
        credit = "".join(a.get("name", "") + a.get("joinphrase", "") for a in x.get("artist-credit", []))
        out.append({"source": "musicbrainz", "source_id": x["id"], "title": x.get("title", ""),
                    "artist": credit, "year": (x.get("first-release-date") or "")[:4], "genre": "",
                    "track_count": None,
                    "thumb": f"https://coverartarchive.org/release-group/{x['id']}/front-250"})
    return out


# ---------- Spotify (optional: needs SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET in .env) ----------
SPOTIFY_ID = os.environ.get("SPOTIFY_CLIENT_ID", "")
SPOTIFY_SECRET = os.environ.get("SPOTIFY_CLIENT_SECRET", "")
_sp_token = {"value": None, "expires": 0}


def spotify_get(path, params=None):
    if time.time() > _sp_token["expires"] - 60:
        r = HTTP.post("https://accounts.spotify.com/api/token", data={"grant_type": "client_credentials"},
                      auth=(SPOTIFY_ID, SPOTIFY_SECRET), timeout=8)
        r.raise_for_status()
        j = r.json()
        _sp_token.update(value=j["access_token"], expires=time.time() + j.get("expires_in", 3600))
    url = path if path.startswith("https://") else "https://api.spotify.com/v1" + path
    r = HTTP.get(url, params=params, headers={"Authorization": "Bearer " + _sp_token["value"]}, timeout=8)
    r.raise_for_status()
    return r.json()


# ---------- Spotify, as the user: now playing (one-time Connect, refresh token kept in data/) ----------
SPOTIFY_REDIRECT = os.environ.get("SPOTIFY_REDIRECT_URI", "https://music.brkovic.duckdns.org/callback")
SP_USER_FILE = DATA / "spotify-user.json"
_sp_user = {"token": None, "expires": 0}
_now_cache = {"at": 0, "body": None}


def _sp_refresh_token():
    try:
        return json.loads(SP_USER_FILE.read_text()).get("refresh_token")
    except (OSError, ValueError):
        return None


def _sp_save_refresh(tok):
    SP_USER_FILE.write_text(json.dumps({"refresh_token": tok}))
    SP_USER_FILE.chmod(0o600)


def spotify_user_get(path):
    if time.time() > _sp_user["expires"] - 60:
        rt = _sp_refresh_token()
        if not rt:
            return None
        r = HTTP.post("https://accounts.spotify.com/api/token", auth=(SPOTIFY_ID, SPOTIFY_SECRET), timeout=8,
                      data={"grant_type": "refresh_token", "refresh_token": rt})
        r.raise_for_status()
        j = r.json()
        _sp_user.update(token=j["access_token"], expires=time.time() + j.get("expires_in", 3600))
        if j.get("refresh_token"):
            _sp_save_refresh(j["refresh_token"])
    return HTTP.get("https://api.spotify.com/v1" + path, headers={"Authorization": "Bearer " + _sp_user["token"]},
                    timeout=8)


@app.get("/spotify/connect")
def spotify_connect():
    if not session.get("ok"):
        return redirect("/login")
    if not (SPOTIFY_ID and SPOTIFY_SECRET):
        return "Spotify credentials aren't set in .env.", 400
    session["sp_state"] = secrets.token_urlsafe(16)
    q = requests.compat.urlencode({"client_id": SPOTIFY_ID, "response_type": "code", "redirect_uri": SPOTIFY_REDIRECT,
                                   "scope": "user-read-currently-playing user-read-playback-state",
                                   "state": session["sp_state"]})
    return redirect("https://accounts.spotify.com/authorize?" + q)


@app.get("/callback")
def spotify_callback():
    if not session.get("ok"):
        return redirect("/login")
    if not request.args.get("state") or request.args.get("state") != session.pop("sp_state", None):
        return "That Spotify sign-in didn't match. Try connecting again.", 400
    if request.args.get("error"):
        return redirect("/#spotify-declined")
    r = HTTP.post("https://accounts.spotify.com/api/token", auth=(SPOTIFY_ID, SPOTIFY_SECRET), timeout=8,
                  data={"grant_type": "authorization_code", "code": request.args.get("code", ""),
                        "redirect_uri": SPOTIFY_REDIRECT})
    if not r.ok:
        return f"Spotify refused the sign-in ({r.status_code}). Check the redirect URI in the Spotify dashboard.", 502
    j = r.json()
    _sp_save_refresh(j["refresh_token"])
    _sp_user.update(token=j["access_token"], expires=time.time() + j.get("expires_in", 3600))
    return redirect("/")


@app.post("/spotify/disconnect")
def spotify_disconnect():
    if not session.get("ok"):
        abort(401)
    SP_USER_FILE.unlink(missing_ok=True)
    _sp_user.update(token=None, expires=0)
    _now_cache.update(at=0, body=None)
    return jsonify(ok=True)


@app.get("/api/now-playing")
def now_playing():
    if not is_owner() and not (can_view() and settings()["now"] == "1"):
        return jsonify(available=False)
    if not (SPOTIFY_ID and SPOTIFY_SECRET):
        return jsonify(available=False)
    if not _sp_refresh_token():
        return jsonify(available=True, connected=False)
    if time.time() - _now_cache["at"] < 4 and _now_cache["body"] is not None:
        return jsonify(_now_cache["body"])
    body = {"available": True, "connected": True, "item": None}
    try:
        r = spotify_user_get("/me/player/currently-playing")
        if r is not None and r.status_code == 200 and r.content:
            j = r.json()
            t = j.get("item") or {}
            if j.get("currently_playing_type") == "track" and t:
                al = t.get("album", {})
                body["item"] = {
                    "playing": bool(j.get("is_playing")), "progress_ms": j.get("progress_ms") or 0,
                    "duration_ms": t.get("duration_ms") or 0, "name": t.get("name", ""),
                    "artist": ", ".join(a.get("name", "") for a in t.get("artists", [])),
                    "album": al.get("name", ""), "album_id": al.get("id", ""),
                    "album_artist": ", ".join(a.get("name", "") for a in al.get("artists", [])),
                    "year": (al.get("release_date") or "")[:4], "track_count": al.get("total_tracks"),
                    "thumb": _sp_image(al.get("images"), 250), "small": _sp_image(al.get("images"), 64),
                    "url": (t.get("external_urls") or {}).get("spotify", ""),
                }
        elif r is not None and r.status_code == 401:
            _sp_user.update(expires=0)
    except (requests.RequestException, ValueError) as e:
        app.logger.warning("now playing: %s", e)
        body["error"] = True
    _now_cache.update(at=time.time(), body=body)
    return jsonify(body)


def _sp_image(images, want):
    """The smallest image at least `want` px wide, else the largest."""
    images = sorted(images or [], key=lambda i: i.get("width") or 0)
    for i in images:
        if (i.get("width") or 0) >= want:
            return i["url"]
    return images[-1]["url"] if images else ""


def search_spotify(q):
    items = spotify_get("/search", {"q": q, "type": "album", "limit": 10}).get("albums", {}).get("items", [])
    out = [{"source": "spotify", "source_id": x["id"], "title": x.get("name", ""),
            "artist": ", ".join(a.get("name", "") for a in x.get("artists", [])),
            "year": (x.get("release_date") or "")[:4], "genre": "", "track_count": x.get("total_tracks"),
            "thumb": _sp_image(x.get("images"), 250), "_type": x.get("album_type")} for x in items if x]
    albums = [x for x in out if x.pop("_type") != "single"]
    return albums or out


def search_all(q):
    """iTunes first (best art). If it has no result matching every word, ask Spotify and MusicBrainz too."""
    words = set(_tokens(q))

    def score(x):
        hay = set(_tokens(x["title"] + " " + x["artist"]))
        return sum(w in hay for w in words) / max(len(words), 1)

    sources = [search_itunes] + ([search_spotify] if SPOTIFY_ID and SPOTIFY_SECRET else []) + [search_musicbrainz]
    results, errors = [], []
    for i, fn in enumerate(sources):
        try:
            found = fn(q)
        except (requests.RequestException, ValueError, KeyError) as e:
            errors.append(f"{fn.__name__}: {e}")
            continue
        results += found
        if i == 0 and any(score(x) == 1 for x in found):
            break
    # drop the same album found in two catalogues; keep the first (better-art) copy
    seen, unique = set(), []
    for x in results:
        k = (" ".join(_tokens(x["title"])), " ".join(_tokens(x["artist"])))
        if k not in seen:
            seen.add(k)
            unique.append(x)
    unique.sort(key=lambda x: -score(x))  # stable: catalogue order within a tie
    return unique[:14], errors


def itunes_genre(title, artist):
    """Apple's genre for an album found elsewhere: find the artist, then the album among their releases.
    Falls back to the artist's own genre when the album itself isn't on Apple."""
    first = re.split(r",| & | feat\.? | x ", artist)[0].strip()
    try:
        r = HTTP.get("https://itunes.apple.com/search", params={"term": first, "entity": "musicArtist", "limit": 5}, timeout=6)
        r.raise_for_status()
        want = set(_tokens(first))
        hit = next((x for x in r.json().get("results", []) if set(_tokens(x.get("artistName", ""))) == want), None)
        if not hit:
            return ""
        r = HTTP.get("https://itunes.apple.com/lookup", params={"id": hit["artistId"], "entity": "album", "limit": 200}, timeout=8)
        r.raise_for_status()
    except (requests.RequestException, ValueError):
        return ""
    t = set(_tokens(_core(title)))
    for x in r.json().get("results", [])[1:]:
        xt = set(_tokens(_core(x.get("collectionName", ""))))
        if t and len(t & xt) / len(t) >= .75:
            return x.get("primaryGenreName", "")
    return hit.get("primaryGenreName", "")


def details(source, sid):
    """Full metadata for a chosen match: tracklist, runtime, big cover URL."""
    if source == "itunes":
        r = HTTP.get("https://itunes.apple.com/lookup", params={"id": sid, "entity": "song"}, timeout=10)
        r.raise_for_status()
        res = r.json().get("results", [])
        if not res:
            return None
        a = res[0]
        songs = sorted((s for s in res[1:] if s.get("wrapperType") == "track"),
                       key=lambda s: (s.get("discNumber", 1), s.get("trackNumber", 0)))
        tracks = [{"n": s.get("trackNumber"), "disc": s.get("discNumber", 1), "name": s.get("trackName", ""),
                   "ms": s.get("trackTimeMillis") or 0} for s in songs]
        return {"title": a.get("collectionName", ""), "artist": a.get("artistName", ""),
                "year": (a.get("releaseDate") or "")[:4], "genre": a.get("primaryGenreName", ""),
                "tracks": tracks, "runtime_ms": sum(t["ms"] for t in tracks),
                "art": _big_art(a.get("artworkUrl100"))}
    if source == "deezer":
        a = DIG.album(int(sid))
        if not a:
            return None
        a["genre"] = itunes_genre(a["title"], a["artist"]) or a["genre"]  # keep one genre vocabulary
        return a
    if source == "spotify":
        a = spotify_get(f"/albums/{sid}")
        items, page = list(a.get("tracks", {}).get("items", [])), a.get("tracks", {}).get("next")
        while page:
            j = spotify_get(page)
            items += j.get("items", [])
            page = j.get("next")
        tracks = [{"n": t.get("track_number"), "disc": t.get("disc_number", 1), "name": t.get("name", ""),
                   "ms": t.get("duration_ms") or 0} for t in items]
        genre = (a.get("genres") or [""])[0]
        if not genre and a.get("artists"):
            try:
                genre = (spotify_get(f"/artists/{a['artists'][0]['id']}").get("genres") or [""])[0]
            except requests.RequestException:
                pass
        return {"title": a.get("name", ""), "artist": ", ".join(x.get("name", "") for x in a.get("artists", [])),
                "year": (a.get("release_date") or "")[:4], "genre": genre.title(),
                "tracks": tracks, "runtime_ms": sum(t["ms"] for t in tracks),
                "art": _sp_image(a.get("images"), 640)}
    if source == "musicbrainz":
        r = HTTP.get(f"https://musicbrainz.org/ws/2/release-group/{sid}",
                     params={"inc": "releases+artist-credits", "fmt": "json"}, timeout=10)
        r.raise_for_status()
        rg = r.json()
        rels = sorted(rg.get("releases", []), key=lambda x: x.get("date") or "9999")
        tracks = []
        if rels:
            time.sleep(1)  # MusicBrainz asks for ≤1 request/second
            rr = HTTP.get(f"https://musicbrainz.org/ws/2/release/{rels[0]['id']}",
                          params={"inc": "recordings", "fmt": "json"}, timeout=10)
            if rr.ok:
                for m in rr.json().get("media", []):
                    for t in m.get("tracks", []):
                        tracks.append({"n": t.get("position"), "disc": m.get("position", 1),
                                       "name": t.get("title", ""), "ms": t.get("length") or 0})
        credit = "".join(a.get("name", "") + a.get("joinphrase", "") for a in rg.get("artist-credit", []))
        return {"title": rg.get("title", ""), "artist": credit, "year": (rg.get("first-release-date") or "")[:4],
                "genre": "", "tracks": tracks, "runtime_ms": sum(t["ms"] for t in tracks),
                "art": f"https://coverartarchive.org/release-group/{sid}/front-1200"}
    return None


def make_thumb(name):
    """400px JPEG beside the original, for grids and lists."""
    try:
        with Image.open(COVERS / name) as im:
            im = im.convert("RGB")
            im.thumbnail((400, 400), Image.LANCZOS)
            im.save(COVERS / f"t-{Path(name).stem}.jpg", "JPEG", quality=84, optimize=True)
    except (OSError, ValueError):
        pass


def cover_color(name):
    """The cover's main colour as #rrggbb: its most common vivid hue if it has one, else its average tone."""
    import colorsys
    try:
        with Image.open(COVERS / name) as im:
            px = list(im.convert("RGB").resize((32, 32)).getdata())
    except (OSError, ValueError):
        return None
    bins = {}
    for r, g, b in px:
        h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if s > .3 and .15 < l < .85:
            k = int(h * 18)
            w, acc = bins.get(k, (0, [0, 0, 0]))
            bins[k] = (w + s, [acc[0] + r, acc[1] + g, acc[2] + b])
    if bins:
        k, (w, acc) = max(bins.items(), key=lambda kv: kv[1][0])
        n = sum(1 for r, g, b in px if int(colorsys.rgb_to_hls(r / 255, g / 255, b / 255)[0] * 18) == k
                and colorsys.rgb_to_hls(r / 255, g / 255, b / 255)[2] > .3
                and .15 < colorsys.rgb_to_hls(r / 255, g / 255, b / 255)[1] < .85)
        if w > 40 and n:
            return "#%02x%02x%02x" % tuple(int(v / n) for v in acc)
    n = len(px)
    return "#%02x%02x%02x" % tuple(int(sum(p[i] for p in px) / n) for i in range(3))


def thumb_of(name):
    t = f"t-{Path(name).stem}.jpg"
    return t if (COVERS / t).exists() else name


def fetch_cover(url, album_id):
    if not url:
        return None
    try:
        r = HTTP.get(url, timeout=15, allow_redirects=True)
        if r.ok and r.headers.get("content-type", "").startswith("image/"):
            ext = ".png" if "png" in r.headers["content-type"] else ".jpg"
            name = f"{album_id}-{int(time.time())}{ext}"
            (COVERS / name).write_bytes(r.content)
            make_thumb(name)
            return name
    except requests.RequestException:
        pass
    return None


# thumbnails for covers saved before thumbnails existed
for _p in COVERS.iterdir():
    if not _p.name.startswith("t-") and not (COVERS / f"t-{_p.stem}.jpg").exists():
        make_thumb(_p.name)


def purge_removed(older_than=86400):
    """Forget albums whose listens were all removed more than a day ago (past any Undo), covers included."""
    cutoff = time.time() - older_than
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute("""SELECT id, cover FROM albums a WHERE NOT EXISTS
                            (SELECT 1 FROM listens l WHERE l.album_id=a.id AND (l.deleted IS NULL OR l.deleted > ?))""",
                         (cutoff,)).fetchall()
        for aid, cov in rows:
            c.execute("DELETE FROM listens WHERE album_id=?", (aid,))
            c.execute("DELETE FROM albums WHERE id=?", (aid,))
            for f in ([cov, f"t-{Path(cov).stem}.jpg"] if cov else []):
                (COVERS / f).unlink(missing_ok=True)
        c.execute("DELETE FROM listens WHERE deleted IS NOT NULL AND deleted < ?", (cutoff,))
    return len(rows)


purge_removed()

with sqlite3.connect(DB_PATH) as c:
    for _id, _cov in c.execute("SELECT id, cover FROM albums WHERE cover IS NOT NULL AND color IS NULL").fetchall():
        c.execute("UPDATE albums SET color=? WHERE id=?", (cover_color(thumb_of(_cov)), _id))


@app.get("/api/search")
@login_required
def api_search():
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify(results=[])
    results, errors = search_all(q)
    for e in errors:
        app.logger.warning("lookup: %s", e)
    return jsonify(results=results, error=None if results or not errors else "lookup failed")


def _tokens(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", s)


def _core(title):
    """Title without bracketed edition notes: 'Jagged Little Pill (2015 Remaster)' -> 'Jagged Little Pill'."""
    return re.sub(r"\s*[\(\[].*?[\)\]]", "", title).split(" - ")[0]


# ---------- albums & listens ----------
def album_json(row, listens):
    return {"id": row["id"], "title": row["title"], "artist": row["artist"], "year": row["year"] or "",
            "genre": row["genre"] or "", "tracks": json.loads(row["tracks"] or "[]"),
            "runtime_ms": row["runtime_ms"] or 0, "rating": row["rating"] or 0,
            "cover": f"/covers/{row['cover']}" if row["cover"] else "",
            "thumb": f"/covers/{thumb_of(row['cover'])}" if row["cover"] else "",
            "color": row["color"] or "",
            "source": row["source"] or "", "source_id": row["source_id"] or "", "listens": listens}


@app.get("/api/albums")
@view_required
def api_albums():
    d = db()
    st, owner = settings(), is_owner()
    done, tries, going = {}, {}, {}
    for l in d.execute("SELECT * FROM listens WHERE deleted IS NULL ORDER BY date DESC, created DESC"):
        item = {"id": l["id"], "date": l["date"], "notes": l["notes"] or "", "outcome": l["outcome"],
                "stopped_at": l["stopped_at"]}
        if not owner and st["notes"] != "1":
            item["notes"] = ""
        if l["outcome"] == "listening":
            going.setdefault(l["album_id"], item)   # newest in-progress listen
        else:
            (tries if l["outcome"] == "bailed" else done).setdefault(l["album_id"], []).append(item)
    show_tries, show_going = owner or st["bailed"] == "1", owner or st["listening"] == "1"
    rows = d.execute("SELECT * FROM albums").fetchall()
    out, bailed, listening = [], [], []
    for r in rows:
        g = going.get(r["id"]) if show_going else None
        if r["id"] in done:
            a = album_json(r, done[r["id"]])
            a["tries"] = tries.get(r["id"], []) if show_tries else []
            a["going"] = g
            out.append(a)
        elif r["id"] in tries and show_tries:
            a = album_json(r, [])
            a["tries"] = tries[r["id"]]
            a["going"] = g
            bailed.append(a)
        if g:
            a = album_json(r, done.get(r["id"], []))
            a["tries"] = tries.get(r["id"], []) if show_tries else []
            a["going"] = g
            listening.append(a)
    listening.sort(key=lambda a: (a["going"]["date"], a["going"]["id"]), reverse=True)
    return jsonify(albums=out, bailed=bailed, listening=listening)


def _tier(v):
    """0 unrated, 1 Good, 2 Loved, 3 Essential."""
    try:
        return max(0, min(3, int(v or 0)))
    except (TypeError, ValueError):
        return 0


def _track(v):
    try:
        n = int(v)
        return n if 0 < n < 1000 else None
    except (TypeError, ValueError):
        return None


def _valid_date(s):
    try:
        return date.fromisoformat(s).isoformat()
    except (TypeError, ValueError):
        return date.today().isoformat()


@app.post("/api/listens")
@login_required
def api_log():
    """Log a listen. Body: {source, source_id} for a looked-up album, or {title, artist} for a
    manual one, or {album_id} to log another listen of an album already in the log; plus date, notes, rating."""
    b = request.get_json(force=True) or {}
    d = db()
    aid = b.get("album_id")
    if aid:
        if not d.execute("SELECT 1 FROM albums WHERE id=?", (aid,)).fetchone():
            abort(404)
    elif b.get("source") in ("itunes", "spotify", "musicbrainz", "deezer") and b.get("source_id"):
        row = d.execute("SELECT id FROM albums WHERE source=? AND source_id=?", (b["source"], str(b["source_id"]))).fetchone()
        if row:
            aid = row["id"]
        else:
            try:
                info = details(b["source"], str(b["source_id"]))
            except (requests.RequestException, ValueError, KeyError):
                info = None
            if not info:
                return jsonify(error="Couldn't fetch that album's details. Try again."), 502
            if not info["genre"]:
                info["genre"] = itunes_genre(info["title"], info["artist"])
            cur = d.execute("INSERT INTO albums(title,artist,year,genre,tracks,runtime_ms,source,source_id,created)"
                            " VALUES(?,?,?,?,?,?,?,?,?)",
                            (info["title"], info["artist"], info["year"], info["genre"], json.dumps(info["tracks"]),
                             info["runtime_ms"], b["source"], str(b["source_id"]), time.time()))
            aid = cur.lastrowid
            name = fetch_cover(info["art"], aid)
            if name:
                d.execute("UPDATE albums SET cover=?, color=? WHERE id=?", (name, cover_color(name), aid))
    else:
        title, artist = (b.get("title") or "").strip(), (b.get("artist") or "").strip()
        if not title or not artist:
            return jsonify(error="Album and artist are needed."), 400
        aid = d.execute("INSERT INTO albums(title,artist,year,created) VALUES(?,?,?,?)",
                        (title[:300], artist[:300], (b.get("year") or "")[:4], time.time())).lastrowid
    outcome = b.get("outcome") if b.get("outcome") in ("bailed", "listening") else "finished"
    if "rating" in b and outcome == "finished":
        d.execute("UPDATE albums SET rating=? WHERE id=?", (_tier(b.get("rating")), aid))
    if outcome == "listening":   # one album in progress at a time: starting it again just updates it
        row = d.execute("SELECT id FROM listens WHERE album_id=? AND outcome='listening' AND deleted IS NULL",
                        (aid,)).fetchone()
        if row:
            d.execute("UPDATE listens SET date=?, stopped_at=?, notes=CASE WHEN ?='' THEN notes ELSE ? END WHERE id=?",
                      (_valid_date(b.get("date")), _track(b.get("stopped_at")), (b.get("notes") or "")[:5000],
                       (b.get("notes") or "")[:5000], row["id"]))
            d.commit()
            return jsonify(album_id=aid, listen_id=row["id"])
    lid = d.execute("INSERT INTO listens(album_id,date,notes,created,outcome,stopped_at) VALUES(?,?,?,?,?,?)",
                    (aid, _valid_date(b.get("date")), (b.get("notes") or "")[:5000], time.time(), outcome,
                     _track(b.get("stopped_at")) if outcome != "finished" else None)).lastrowid
    d.commit()
    return jsonify(album_id=aid, listen_id=lid)


@app.patch("/api/listens/<int:lid>")
@login_required
def api_edit_listen(lid):
    b = request.get_json(force=True) or {}
    d = db()
    row = d.execute("SELECT album_id FROM listens WHERE id=?", (lid,)).fetchone()
    if not row:
        abort(404)
    if "date" in b:
        d.execute("UPDATE listens SET date=? WHERE id=?", (_valid_date(b["date"]), lid))
    if "notes" in b:
        d.execute("UPDATE listens SET notes=? WHERE id=?", ((b["notes"] or "")[:5000], lid))
    if b.get("outcome") in ("finished", "bailed", "listening"):
        d.execute("UPDATE listens SET outcome=? WHERE id=?", (b["outcome"], lid))
        if b["outcome"] == "finished":
            d.execute("UPDATE listens SET stopped_at=NULL WHERE id=?", (lid,))
    if "stopped_at" in b and b.get("outcome") != "finished":
        d.execute("UPDATE listens SET stopped_at=? WHERE id=?", (_track(b["stopped_at"]), lid))
    if "rating" in b:
        d.execute("UPDATE albums SET rating=? WHERE id=?", (_tier(b["rating"]), row["album_id"]))
    d.commit()
    return jsonify(ok=True)


@app.delete("/api/listens/<int:lid>")
@login_required
def api_delete_listen(lid):
    db().execute("UPDATE listens SET deleted=? WHERE id=?", (time.time(), lid))
    db().commit()
    return jsonify(ok=True)


@app.post("/api/listens/<int:lid>/restore")
@login_required
def api_restore_listen(lid):
    db().execute("UPDATE listens SET deleted=NULL WHERE id=?", (lid,))
    db().commit()
    return jsonify(ok=True)


@app.post("/api/albums/<int:aid>/cover")
@login_required
def api_upload_cover(aid):
    f = request.files.get("cover")
    if not f or not (f.mimetype or "").startswith("image/"):
        return jsonify(error="Choose an image file."), 400
    ext = ".png" if f.mimetype == "image/png" else ".webp" if f.mimetype == "image/webp" else ".jpg"
    name = f"{aid}-{int(time.time())}{ext}"
    f.save(COVERS / name)
    make_thumb(name)
    db().execute("UPDATE albums SET cover=?, color=? WHERE id=?", (name, cover_color(name), aid))
    db().commit()
    return jsonify(cover=f"/covers/{name}")


# ---------- digging: suggestions that lead away from the usual ----------
DIG = Dig(DB_PATH)


def _dig_library():
    d = db()
    rows = d.execute("""SELECT a.*, MAX(l.date) AS last FROM albums a JOIN listens l ON l.album_id=a.id
                        WHERE l.deleted IS NULL AND l.outcome='finished' GROUP BY a.id""").fetchall()
    recent = sorted((r["last"] for r in rows), reverse=True)[:8]
    return [{"title": r["title"], "artist": r["artist"], "year": r["year"] or "", "genre": r["genre"] or "",
             "rating": r["rating"] or 0, "recent": r["last"] in recent} for r in rows]


def _dig_avoid():
    """Albums you tried and couldn't get through, unless you later finished them."""
    return [{"title": r["title"], "artist": r["artist"]} for r in db().execute(
        """SELECT a.title, a.artist FROM albums a WHERE
             EXISTS (SELECT 1 FROM listens l WHERE l.album_id=a.id AND l.deleted IS NULL AND l.outcome='bailed') AND
             NOT EXISTS (SELECT 1 FROM listens l WHERE l.album_id=a.id AND l.deleted IS NULL AND l.outcome='finished')""")]


def _dig_fresh(cards, lib):
    going = [{"title": r["title"], "artist": r["artist"]} for r in db().execute(
        """SELECT a.title, a.artist FROM albums a JOIN listens l ON l.album_id=a.id
           WHERE l.deleted IS NULL AND l.outcome='listening'""")]
    have = {key_of(a["title"], a["artist"]) for a in lib + _dig_avoid() + going}
    return [c for c in cards if c["key"] not in have]


@app.get("/api/dig")
@login_required
def api_dig():
    lib = _dig_library()
    if not lib:
        return jsonify(cards=[], at=0)
    cards, at = DIG.load()
    if cards is None or len(_dig_fresh(cards, lib)) < 3:
        cards, at = DIG.build(lib, avoid=_dig_avoid()), time.time()
        DIG.save(cards)
    return jsonify(cards=_dig_fresh(cards, lib), at=at)


@app.post("/api/dig/again")
@login_required
def api_dig_again():
    lib = _dig_library()
    try:
        cards = DIG.build(lib, seed=time.time(), avoid=_dig_avoid())
    except Exception as e:  # keep the old crate rather than an empty one
        app.logger.warning("dig: %s", e)
        return jsonify(error="Couldn't dig right now. Try again in a minute."), 502
    DIG.save(cards)
    return jsonify(cards=_dig_fresh(cards, lib), at=time.time())


@app.post("/api/dig/dismiss")
@login_required
def api_dig_dismiss():
    k = str((request.get_json(force=True) or {}).get("key", ""))[:300]
    if k:
        DIG.dismiss(k)
    return jsonify(ok=True)


@app.get("/api/dig/album/<int:dz_id>")
@login_required
def api_dig_album(dz_id):
    try:
        a = DIG.album(dz_id)
    except Exception:
        a = None
    if not a:
        return jsonify(error="Couldn't load that album."), 502
    return jsonify(title=a["title"], artist=a["artist"], year=a["year"], genre=a["genre"], tracks=a["tracks"],
                   runtime_ms=a["runtime_ms"], cover=a["art"], thumb=a["thumb"])


@app.get("/api/map")
@view_required
def api_map():
    d = db()
    rows = d.execute("""SELECT a.id, a.artist, a.genre, MAX(l.date) AS last FROM albums a JOIN listens l ON l.album_id=a.id
                        WHERE l.deleted IS NULL AND l.outcome='finished' GROUP BY a.id""").fetchall()
    lib = [{"album_id": r["id"], "artist": r["artist"], "genre": r["genre"] or "", "last": r["last"]} for r in rows]
    try:
        m = DIG.build_map(lib, frontier_max=26 if is_owner() else 0)
    except Exception as e:
        app.logger.warning("map: %s", e)
        return jsonify(error="Couldn't draw the map right now."), 502
    return jsonify(m)


@app.post("/api/map/artist/<int:dz_id>")
@login_required
def api_map_artist(dz_id):
    near = (request.get_json(force=True) or {}).get("near") or []
    try:
        c = DIG.map_card(dz_id, [str(n)[:80] for n in near][:3])
    except Exception:
        c = None
    if not c:
        return jsonify(error="No album to suggest for that artist."), 404
    return jsonify(c)


# ---------- app icons and manifest: public, so a phone can add it to the home screen ----------
@app.get("/icons/<path:name>")
def icons(name):
    return send_from_directory(BASE / "static" / "icons", name, max_age=60 * 60 * 24 * 7)


@app.get("/apple-touch-icon.png")
@app.get("/apple-touch-icon-precomposed.png")
def apple_touch_icon():
    return send_from_directory(BASE / "static" / "icons", "apple-touch-icon.png", max_age=60 * 60 * 24 * 7)


@app.get("/favicon.ico")
def favicon():
    return send_from_directory(BASE / "static" / "icons", "favicon-32.png", mimetype="image/png", max_age=60 * 60 * 24 * 7)


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory(BASE / "static", "manifest.webmanifest", mimetype="application/manifest+json", max_age=3600)


@app.get("/covers/<path:name>")
@view_required
def cover(name):
    resp = send_from_directory(COVERS, name, max_age=60 * 60 * 24 * 365)
    return resp


@app.get("/")
@view_required
def index():
    html = (BASE / "static" / "index.html").read_text()
    st = settings()
    title = f"{st['name']}'s records" if st["name"] else "Front to Back"
    meta = [f'<meta property="og:title" content="{escape(title)}">', '<meta property="og:type" content="website">',
            f'<meta property="og:url" content="{PUBLIC_URL}/">', '<meta name="twitter:card" content="summary_large_image">']
    if st["public"] == "1":
        d = db()
        n = d.execute("SELECT count(DISTINCT album_id) FROM listens WHERE deleted IS NULL AND outcome='finished'").fetchone()[0]
        last = d.execute("""SELECT a.title, a.artist, a.cover FROM listens l JOIN albums a ON a.id=l.album_id
                             WHERE l.deleted IS NULL AND l.outcome='finished' ORDER BY l.date DESC, l.created DESC LIMIT 1""").fetchone()
        desc = f"{n} albums heard from the first track to the last." + (f" Last on the stage: {last['title']} by {last['artist']}." if last else "")
        meta.append(f'<meta property="og:description" content="{escape(desc)}">')
        meta.append(f'<meta name="description" content="{escape(desc)}">')
        if last and last["cover"]:
            meta.append(f'<meta property="og:image" content="{PUBLIC_URL}/covers/{escape(last["cover"])}">')
    resp = app.response_class(html.replace("<!--meta-->", "\n".join(meta), 1), mimetype="text/html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


if __name__ == "__main__":
    app.run(port=5020, debug=True)
