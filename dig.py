"""Digging: album suggestions that lead *away* from what's already in the library.

Four routes, each built from Deezer's public API (no key):
  near    one step over      an artist related to one you rated highly, that you haven't logged
  far     two steps out      a related artist's related artist; further from home
  past    before your time   something older than where your library leans
  away    off the map        a well-loved album in a genre you've never logged

Every suggestion carries the reason it was chosen. Deezer responses are cached in SQLite for a week.
"""
import json
import random
import re
import sqlite3
import time
import unicodedata

import requests

API = "https://api.deezer.com"
HTTP = requests.Session()
HTTP.headers["User-Agent"] = "FrontToBack/0.1 (personal album log)"
LANES = {"near": "One step over", "far": "Two steps out", "past": "Before your time", "away": "Off the map"}
SKIP_TITLE = re.compile(r"\b(live|greatest|best of|hits|collection|anthology|karaoke|tribute|instrumentals?|"
                        r"remix(es)?|acoustic|unplugged|sessions|soundtrack|edition box|essentials?|playlist|single|ep)\b", re.I)
SKIP_GENRES = {"All", "Kids", "Films/Games"}


def tokens(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", s)


def key_of(title, artist):
    return " ".join(tokens(re.sub(r"\s*[\(\[].*?[\)\]]", "", title))) + "|" + " ".join(tokens(artist))


class Dig:
    def __init__(self, db_path):
        self.db_path = db_path
        with self._c() as c:
            c.execute("CREATE TABLE IF NOT EXISTS dz_cache(k TEXT PRIMARY KEY, body TEXT, at REAL)")
            c.execute("CREATE TABLE IF NOT EXISTS dig_dismissed(k TEXT PRIMARY KEY, at REAL)")

    def _c(self):
        return sqlite3.connect(self.db_path)

    # ---------- Deezer, cached ----------
    def get(self, path, ttl=7 * 86400, **params):
        k = path + "?" + "&".join(f"{a}={b}" for a, b in sorted(params.items()))
        with self._c() as c:
            row = c.execute("SELECT body, at FROM dz_cache WHERE k=?", (k,)).fetchone()
        if row and time.time() - row[1] < ttl:
            return json.loads(row[0])
        r = HTTP.get(API + path, params=params, timeout=8)
        r.raise_for_status()
        j = r.json()
        if isinstance(j, dict) and j.get("error"):
            if j["error"].get("code") == 4:  # quota: back off once
                time.sleep(1.2)
                return self.get(path, ttl, **params)
            raise ValueError(j["error"].get("message", "deezer error"))
        with self._c() as c:
            c.execute("INSERT OR REPLACE INTO dz_cache(k, body, at) VALUES(?,?,?)", (k, json.dumps(j), time.time()))
        return j

    def artist_id(self, name):
        first = re.split(r",| & | feat\.? | x ", name)[0].strip()
        want = tokens(first)
        for a in self.get("/search/artist", q=first, limit=5).get("data", []):
            if tokens(a.get("name")) == want:
                return a["id"]
        return None

    def related(self, artist_id):
        return self.get(f"/artist/{artist_id}/related", limit=25).get("data", [])

    def albums_of(self, artist_id):
        out = [a for a in self.get(f"/artist/{artist_id}/albums", limit=60).get("data", [])
               if a.get("record_type") == "album" and not SKIP_TITLE.search(a.get("title", ""))]
        return out

    # ---------- choosing ----------
    def landmark(self, artist_id, before=None, rnd=random):
        """One of an artist's best-loved albums (by Deezer fans), optionally released before a year."""
        albums = self.albums_of(artist_id)
        if before:
            albums = [a for a in albums if a.get("release_date", "9999")[:4] < str(before)]
        albums.sort(key=lambda a: -(a.get("fans") or 0))
        return rnd.choice(albums[:3]) if albums else None

    def build(self, library, per_lane=2, seed=None, avoid=()):
        """library: [{'title','artist','year','genre','rating','plays','last'}]. Returns a list of suggestions."""
        rnd = random.Random(seed)
        with self._c() as c:
            dismissed = {r[0] for r in c.execute("SELECT k FROM dig_dismissed")}
        have_artists = {" ".join(tokens(re.split(r",| & | feat\.? ", a["artist"])[0])) for a in library}
        have_keys = {key_of(a["title"], a["artist"]) for a in list(library) + list(avoid)}
        # artists you bailed on (and never finished anything by) aren't suggested again
        finished_artists = {" ".join(tokens(re.split(r",| & | feat\.? ", a["artist"])[0])) for a in library}
        avoid_artists = {" ".join(tokens(re.split(r",| & | feat\.? ", a["artist"])[0])) for a in avoid} - finished_artists
        taken = set()

        def fresh(artist_name):
            k = " ".join(tokens(artist_name))
            return k not in have_artists and k not in avoid_artists

        def card(lane, album, artist_name, reason):
            k = key_of(album["title"], artist_name)
            if k in have_keys or k in dismissed or k in taken:
                return None
            taken.add(k)
            return {"lane": lane, "lane_label": LANES[lane], "reason": reason, "key": k,
                    "dz_id": album["id"], "title": album["title"], "artist": artist_name,
                    "year": (album.get("release_date") or "")[:4],
                    "cover": album.get("cover_xl") or album.get("cover_big") or "",
                    "thumb": album.get("cover_medium") or album.get("cover_big") or ""}

        # seeds: what you rated highest, with a little weight for what you heard most recently
        weights = [(3 if a["rating"] >= 3 else 2 if a["rating"] == 2 else 1) + (1 if a.get("recent") else 0) for a in library]
        seeds = []
        pool = list(zip(library, weights))
        while pool and len(seeds) < 8:
            pick = rnd.choices(range(len(pool)), weights=[w for _, w in pool])[0]
            a = pool.pop(pick)[0]
            if all(" ".join(tokens(a["artist"])) != " ".join(tokens(s["artist"])) for s in seeds):
                seeds.append(a)

        out = {k: [] for k in LANES}
        years = sorted(int(a["year"]) for a in library if str(a.get("year", "")).isdigit())
        lean = years[len(years) // 2] if years else 2010

        for s in seeds:
            if all(len(v) >= per_lane for v in out.values()):
                break
            try:
                sid = self.artist_id(s["artist"])
                if not sid:
                    continue
                rel = [r for r in self.related(sid) if fresh(r["name"])]
                rel_ids = {r["id"] for r in self.related(sid)}
                because = f"Because you loved {s['title']}"
                # one step over
                if len(out["near"]) < per_lane and rel:
                    r = rnd.choice(rel[:10])
                    alb = self.landmark(r["id"], rnd=rnd)
                    c = alb and card("near", alb, r["name"], f"{because} · {s['artist']} → {r['name']}")
                    if c:
                        out["near"].append(c)
                # two steps out: a neighbour's neighbour that isn't a neighbour of the seed
                if len(out["far"]) < per_lane and rel:
                    mid = rnd.choice(rel[:12])
                    far = [r for r in self.related(mid["id"])
                           if r["id"] not in rel_ids and r["id"] != sid and fresh(r["name"])]
                    if far:
                        r = rnd.choice(far[:12])
                        alb = self.landmark(r["id"], rnd=rnd)
                        c = alb and card("far", alb, r["name"], f"{s['artist']} → {mid['name']} → {r['name']}")
                        if c:
                            out["far"].append(c)
                # before your time: an older record from this corner of your taste
                if len(out["past"]) < per_lane:
                    cutoff = min(lean - 10, int(s["year"]) - 5 if str(s.get("year", "")).isdigit() else lean)
                    for r in rnd.sample(rel[:15], min(len(rel[:15]), 6)):
                        alb = self.landmark(r["id"], before=cutoff, rnd=rnd)
                        if alb:
                            yr = alb.get("release_date", "")[:4]
                            c = card("past", alb, r["name"],
                                     f"From {yr}. Your library leans {lean // 10 * 10}s · kin to {s['artist']}")
                            if c:
                                out["past"].append(c)
                                break
            except (requests.RequestException, ValueError, KeyError):
                continue

        # off the map: genres you've never logged
        try:
            mine = {t for a in library for t in tokens(a.get("genre", "")) if len(t) > 1}

            compact = {"".join(tokens(a.get("genre", ""))) for a in library}

            def logged(name):  # "Electro" counts as covered by "Electronic", "Rock" by "Hard Rock", "R&B" by "R&B"
                n = "".join(tokens(name))
                if any(n and (n in c or c in n) for c in compact if c):
                    return True
                return any(t == m or (len(t) >= 5 and m.startswith(t)) or (len(m) >= 5 and t.startswith(m))
                           for t in tokens(name) if len(t) > 1 for m in mine)

            genres = [g for g in self.get("/genre", ttl=30 * 86400).get("data", [])
                      if g["name"] not in SKIP_GENRES and not logged(g["name"])]
            rnd.shuffle(genres)
            for g in genres:
                if len(out["away"]) >= per_lane:
                    break
                # editors' picks travel better than the (very French) charts; charts only as a fallback
                picks = self.get(f"/editorial/{g['id']}/selection", ttl=86400).get("data", [])
                how = "an editors' pick"
                if not picks:
                    picks, how = self.get(f"/chart/{g['id']}/albums", ttl=86400, limit=30).get("data", [])[:15], "charting now"
                picks = [a for a in picks if not SKIP_TITLE.search(a.get("title", ""))]
                if picks:
                    a = rnd.choice(picks)
                    c = card("away", a, a["artist"]["name"], f"No {g['name']} in your library yet · {how}")
                    if c:
                        out["away"].append(c)
        except (requests.RequestException, ValueError, KeyError):
            pass

        # interleave the routes so the crate reads near → far → past → away, twice over
        cards = []
        for i in range(per_lane):
            for lane in LANES:
                if i < len(out[lane]):
                    cards.append(out[lane][i])
        return cards

    def save(self, cards):
        with self._c() as c:
            c.execute("CREATE TABLE IF NOT EXISTS dig_batch(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT, at REAL)")
            c.execute("INSERT OR REPLACE INTO dig_batch(id, body, at) VALUES(1,?,?)", (json.dumps(cards), time.time()))

    def load(self):
        with self._c() as c:
            c.execute("CREATE TABLE IF NOT EXISTS dig_batch(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT, at REAL)")
            row = c.execute("SELECT body, at FROM dig_batch WHERE id=1").fetchone()
            dismissed = {r[0] for r in c.execute("SELECT k FROM dig_dismissed")}
        if not row:
            return None, 0
        return [x for x in json.loads(row[0]) if x["key"] not in dismissed], row[1]

    def dismiss(self, k):
        with self._c() as c:
            c.execute("INSERT OR REPLACE INTO dig_dismissed(k, at) VALUES(?,?)", (k, time.time()))

    def album(self, dz_id):
        """Full album, shaped like a library album, for the stage and the back of the sleeve."""
        a = self.get(f"/album/{dz_id}", ttl=30 * 86400)
        if a.get("error") or not a.get("id"):
            return None
        tracks = [{"n": t.get("track_position") or i + 1, "disc": t.get("disk_number") or 1, "name": t.get("title", ""),
                   "ms": (t.get("duration") or 0) * 1000} for i, t in enumerate(a.get("tracks", {}).get("data", []))]
        if a.get("nb_tracks", 0) > len(tracks):  # long albums page their tracks
            nxt = a.get("tracks", {}).get("next")
            while nxt:
                j = HTTP.get(nxt, timeout=8).json()
                for t in j.get("data", []):
                    tracks.append({"n": t.get("track_position") or len(tracks) + 1, "disc": t.get("disk_number") or 1,
                                   "name": t.get("title", ""), "ms": (t.get("duration") or 0) * 1000})
                nxt = j.get("next")
        genre = ((a.get("genres") or {}).get("data") or [{}])[0].get("name", "")
        return {"title": a.get("title", ""), "artist": (a.get("artist") or {}).get("name", ""),
                "year": (a.get("release_date") or "")[:4], "genre": genre, "tracks": tracks,
                "runtime_ms": (a.get("duration") or 0) * 1000,
                "art": a.get("cover_xl") or a.get("cover_big") or "", "thumb": a.get("cover_medium") or ""}


# ---------- the map: your artists, how they connect, and the unexplored edge ----------
def lead_artist(name):
    return re.split(r",| & | feat\.? | ft\.? | x | with ", name or "", flags=re.I)[0].strip()


def build_map(self, library, frontier_max=26):
    """library: [{'album_id','artist','genre','last'}]. Returns nodes and edges.
    Library artists are linked when Deezer lists one as related to the other. Frontier artists are
    related to yours but absent from the library; the more of your artists they touch, the better."""
    artists = {}
    for a in library:
        name = lead_artist(a["artist"])
        k = " ".join(tokens(name))
        if not k:
            continue
        e = artists.setdefault(k, {"name": name, "albums": [], "genres": {}, "last": ""})
        e["albums"].append(a["album_id"])
        if a.get("genre"):
            e["genres"][a["genre"]] = e["genres"].get(a["genre"], 0) + 1
        e["last"] = max(e["last"], a.get("last") or "")
    ids, rel = {}, {}
    for k, e in artists.items():
        try:
            i = self.artist_id(e["name"])
            if i:
                ids[k] = i
                rel[k] = self.related(i)
        except (requests.RequestException, ValueError):
            continue
    by_id = {i: k for k, i in ids.items()}
    lib_names = set(artists)
    edges, seen = [], set()
    frontier = {}
    with self._c() as c:
        dismissed_artists = {r[0].split("|", 1)[1] for r in c.execute("SELECT k FROM dig_dismissed") if "|" in r[0]}
    for k, rs in rel.items():
        for rank, r in enumerate(rs):
            other = by_id.get(r["id"]) or (" ".join(tokens(r["name"])) if " ".join(tokens(r["name"])) in lib_names else None)
            if other and other != k:
                pair = tuple(sorted((k, other)))
                if pair not in seen:
                    seen.add(pair)
                    edges.append({"a": "a:" + pair[0], "b": "a:" + pair[1], "kind": "lib"})
                continue
            fk = " ".join(tokens(r["name"]))
            if not other and fk not in lib_names and fk not in dismissed_artists:
                f = frontier.setdefault(r["id"], {"name": r["name"], "dz_id": r["id"], "links": {}, "score": 0,
                                                 "picture": r.get("picture_medium") or ""})
                f["links"][k] = rank
                f["score"] += 1 + (25 - rank) / 25   # touching more of your artists matters most; closeness breaks ties
    # kin: two of your artists that share at least two related artists, even if neither lists the other
    rel_sets = {k: {r["id"] for r in rs} for k, rs in rel.items()}
    ks = list(rel_sets)
    for i, x in enumerate(ks):
        for y in ks[i + 1:]:
            pair = tuple(sorted((x, y)))
            if pair not in seen and len(rel_sets[x] & rel_sets[y]) >= 2:
                seen.add(pair)
                edges.append({"a": "a:" + pair[0], "b": "a:" + pair[1], "kind": "kin"})
    front = sorted(frontier.values(), key=lambda f: (-len(f["links"]), -f["score"]))[:frontier_max]
    nodes = [{"id": "a:" + k, "kind": "lib", "name": e["name"], "albums": e["albums"],
              "genre": max(e["genres"], key=e["genres"].get) if e["genres"] else "", "last": e["last"]}
             for k, e in artists.items()]
    for f in front:
        nodes.append({"id": f"f:{f['dz_id']}", "kind": "far", "name": f["name"], "dz_id": f["dz_id"],
                      "picture": f["picture"], "links": ["a:" + k for k in f["links"]]})
        for k in f["links"]:
            edges.append({"a": "a:" + k, "b": f"f:{f['dz_id']}", "kind": "far"})
    return {"nodes": nodes, "edges": edges}


def map_card(self, dz_id, near):
    """The album to put on the stage for an unexplored artist."""
    a = self.get(f"/artist/{dz_id}")
    alb = self.landmark(dz_id)
    if not alb:
        return None
    name = a.get("name", "")
    near = [n for n in near if n][:3]
    reason = ("Sits between " + " and ".join([", ".join(near[:-1]), near[-1]] if len(near) > 1 else near)
              + " on your map") if near else "On the edge of your map"
    return {"lane": "map", "lane_label": "From the map", "reason": reason, "key": key_of(alb["title"], name),
            "dz_id": alb["id"], "title": alb["title"], "artist": name, "year": (alb.get("release_date") or "")[:4],
            "cover": alb.get("cover_xl") or alb.get("cover_big") or "", "thumb": alb.get("cover_medium") or ""}


Dig.build_map = build_map
Dig.map_card = map_card
LANES_ALL = dict(LANES, map="From the map")
