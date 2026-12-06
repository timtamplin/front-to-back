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
from datetime import date
from functools import wraps
from pathlib import Path

import requests
from PIL import Image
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


@app.get("/login")
def login_page():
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


@app.get("/api/search")
@login_required
def api_search():
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify(results=[])
    words = set(_tokens(q))

    def score(x):
        hay = set(_tokens(x["title"] + " " + x["artist"]))
        return sum(w in hay for w in words) / max(len(words), 1)

    results, errors = [], []
    for fn in (search_itunes, search_musicbrainz):
        try:
            found = fn(q)
        except (requests.RequestException, ValueError) as e:
            errors.append(str(e))
            continue
        results += found
        # iTunes has the better art; only ask MusicBrainz when iTunes has no full match
        if any(score(x) == 1 for x in found):
            break
    # stable sort: best word match first, original (popularity) order within a tie
    results.sort(key=lambda x: -score(x))
    return jsonify(results=results[:12], error=None if results or not errors else "lookup failed")


def _tokens(s):
    return re.findall(r"[a-z0-9]+", s.lower())


# ---------- albums & listens ----------
def album_json(row, listens):
    return {"id": row["id"], "title": row["title"], "artist": row["artist"], "year": row["year"] or "",
            "genre": row["genre"] or "", "tracks": json.loads(row["tracks"] or "[]"),
            "runtime_ms": row["runtime_ms"] or 0, "rating": row["rating"] or 0,
            "cover": f"/covers/{row['cover']}" if row["cover"] else "",
            "thumb": f"/covers/{thumb_of(row['cover'])}" if row["cover"] else "",
            "source": row["source"] or "", "source_id": row["source_id"] or "", "listens": listens}


@app.get("/api/albums")
@login_required
def api_albums():
    d = db()
    ls = {}
    for l in d.execute("SELECT * FROM listens WHERE deleted IS NULL ORDER BY date DESC, created DESC"):
        ls.setdefault(l["album_id"], []).append({"id": l["id"], "date": l["date"], "notes": l["notes"] or ""})
    rows = d.execute("SELECT * FROM albums").fetchall()
    return jsonify(albums=[album_json(r, ls[r["id"]]) for r in rows if r["id"] in ls])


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
    elif b.get("source") in ("itunes", "musicbrainz") and b.get("source_id"):
        row = d.execute("SELECT id FROM albums WHERE source=? AND source_id=?", (b["source"], str(b["source_id"]))).fetchone()
        if row:
            aid = row["id"]
        else:
            try:
                info = details(b["source"], str(b["source_id"]))
            except (requests.RequestException, ValueError):
                info = None
            if not info:
                return jsonify(error="Couldn't fetch that album's details. Try again."), 502
            cur = d.execute("INSERT INTO albums(title,artist,year,genre,tracks,runtime_ms,source,source_id,created)"
                            " VALUES(?,?,?,?,?,?,?,?,?)",
                            (info["title"], info["artist"], info["year"], info["genre"], json.dumps(info["tracks"]),
                             info["runtime_ms"], b["source"], str(b["source_id"]), time.time()))
            aid = cur.lastrowid
            name = fetch_cover(info["art"], aid)
            if name:
                d.execute("UPDATE albums SET cover=? WHERE id=?", (name, aid))
    else:
        title, artist = (b.get("title") or "").strip(), (b.get("artist") or "").strip()
        if not title or not artist:
            return jsonify(error="Album and artist are needed."), 400
        aid = d.execute("INSERT INTO albums(title,artist,year,created) VALUES(?,?,?,?)",
                        (title[:300], artist[:300], (b.get("year") or "")[:4], time.time())).lastrowid
    if "rating" in b:
        d.execute("UPDATE albums SET rating=? WHERE id=?", (max(0, min(5, int(b.get("rating") or 0))), aid))
    lid = d.execute("INSERT INTO listens(album_id,date,notes,created) VALUES(?,?,?,?)",
                    (aid, _valid_date(b.get("date")), (b.get("notes") or "")[:5000], time.time())).lastrowid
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
    if "rating" in b:
        d.execute("UPDATE albums SET rating=? WHERE id=?", (max(0, min(5, int(b["rating"] or 0))), row["album_id"]))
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
    db().execute("UPDATE albums SET cover=? WHERE id=?", (name, aid))
    db().commit()
    return jsonify(cover=f"/covers/{name}")


@app.get("/covers/<path:name>")
@login_required
def cover(name):
    resp = send_from_directory(COVERS, name, max_age=60 * 60 * 24 * 365)
    return resp


@app.get("/")
@login_required
def index():
    return send_from_directory(BASE / "static", "index.html", max_age=0)


if __name__ == "__main__":
    app.run(port=5020, debug=True)
