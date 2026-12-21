# Front to Back

A log of the albums you've listened to from the first track to the last. You type an album's name, pick the match and add a note. It finds the cover, the tracklist and the rest, and puts the album on the stage.

**[See it live](https://music.brkovic.duckdns.org/)**: my own library, read-only.

![An album on the stage](docs/screenshots/stage.jpg)

Streaming apps remember songs and keep suggesting more of the same. This remembers albums, and only the ones you gave your full attention.

## What it does

- **One album on the stage**, lit in the colours of its cover. Click the sleeve and it turns over to show the tracklist and your notes.
- **Good, Loved, Essential** instead of stars. If you finished it, it was never going to be one star.
- **Still listening** and **Didn't finish** are part of the record too.
- **Dig** suggests albums that lead *away* from what you usually play, and says why.
- **Four ways to browse:** covers, a CD shelf, a list, and a map of how your artists connect.
- **Share it** as a read-only page, or keep it private.

| | |
|---|---|
| ![The back of a sleeve](docs/screenshots/back.jpg) | ![The CD shelf](docs/screenshots/shelf.jpg) |
| ![The map of artists](docs/screenshots/map.jpg) | <img src="docs/screenshots/phone.jpg" width="240" alt="On a phone"> |

## Run your own

It's early: I use it every day, but it was built for one person on one server. You'll need Python 3.10 or newer. A Docker image is [on the roadmap](docs/roadmap.md).

```bash
git clone https://github.com/timtamplin/front-to-back.git
cd front-to-back
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env        # then set your password and secret
.venv/bin/gunicorn --workers 2 --timeout 60 --bind 127.0.0.1:5020 app:app
```

Open http://127.0.0.1:5020/login and press `n` to log your first album. No API keys are needed; Spotify is optional.

Before putting it on the internet:

- Put it behind a reverse proxy with https, then set `FTB_SECURE_COOKIE=1` and `FTB_PUBLIC_URL` to your address.
- **The library is public by default.** To keep it private, sign in and turn off sharing in the Sharing panel at the bottom of the page.
- Use a long password. Wrong guesses are slowed down but not blocked.

Everything you add lives in `data/`, so back that folder up. `snapshot.py` writes a consistent copy of the database to `data/ftb-snapshot.db`, which is the safer file to restore from.

## Why it is the way it is

I'm a product person, and the reasoning is as much the project as the code. [The decision records](docs/decisions/README.md) cover each choice and what was turned down, with pictures of the designs that didn't make it. A good one to start with is [where unfinished albums should live](docs/decisions/0012-in-progress-in-the-library.md), which took four attempts.

It was built with [Claude Code](https://claude.com/claude-code): I direct and decide, it writes the code.

## How it works

- **Stack:** Flask + gunicorn + SQLite (`data/ftb.db`), vanilla JS front end in `static/`.
- **Lookup:** iTunes Search API first (best covers, 1000px). MusicBrainz + Cover Art Archive are
  used when iTunes has no result matching every word of the search (e.g. Frank Ocean's *Blonde*).
  Results are re-ranked by word match.
- **Spotify (optional):** add `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET` to `.env` and restart. Spotify is then
  asked alongside MusicBrainz whenever iTunes has no full match. Duplicates across catalogues are merged,
  keeping the first (better-art) copy. Searching never touches your
  Spotify account; *now playing* does, after you press Connect Spotify once.
- **Model:** `albums` (one row per record) and `listens` (one row per time you heard it, with date and
  notes). Each listen has an `outcome`: `finished` (front to back), `bailed` (tried, couldn't get
  through it, with an optional `stopped_at` track) or `listening` (in progress; `stopped_at` is the track
  you're up to, `date` is when you started). Only albums with a finished listen are in the library;
  bailed-only albums show in the "Didn't make it through" record and are avoided by Dig. In-progress
  listens (one per album) sit in the library itself: in the covers view the record is half out of its sleeve, on the shelf the case is pulled up out of the row, and in the list a red dot shows the track. Tapping one opens a panel with a record whose needle shows how far in you are; "Finished it" / "Not for me" turn the
  same listen into `finished` or `bailed`, dated the day you resolve it. The rating
  belongs to the album and is a tier: 1 Good, 2 Loved, 3 Essential. Deleting a listen is a soft delete, so Undo works.
- **Auth:** a single password (`FTB_PASSWORD` in `.env`) and a signed session cookie that lasts 180 days.
  Cookies are `Secure` by default; set `FTB_SECURE_COOKIE=0` in `.env` to sign in over plain http on the LAN.


### Dig (suggestions)

`dig.py` builds a crate of suggestions from Deezer's public API (no key), along four routes that lead
*away* from the library: **one step over** (related artist of a highly-rated one), **two steps out**
(a related artist's related artist), **before your time** (older than where the library leans) and
**off the map** (an editors' pick in a genre never logged). Each card carries its reason. The crate is
stored (`dig_batch`) and served instantly; *Dig again* builds a new one (~10s, Deezer responses cached a
week). Dismissed and already-logged albums never come back. Owner only; visitors don't see it.

### Map

A fourth library view. Library artists are nodes (cover of your latest album, size by albums logged,
ring colour by genre); they're linked when Deezer lists one as related to the other, and more faintly
("kin") when they share two or more related artists. Genres gather into labelled regions. Dashed grey
nodes are unexplored artists related to yours, ranked by how many of your artists they touch (owner
only). Layout is a small force simulation in the page; names are shown by importance and hidden when
they'd collide, until you zoom. `/api/map` builds the graph from cached Deezer data (fast once warm).

## Contributing

Bug reports and ideas are welcome as issues. It's a personal project, so I may say no to things that pull it away from what it is.

## Licence

[AGPL-3.0](LICENSE). Use it, change it and share it. If you run a changed version for other people, share your changes too.

Album covers and details belong to their owners. They come from Apple's iTunes Search API, MusicBrainz, the Cover Art Archive, Spotify and Deezer, each with its own terms, and the licence doesn't cover them.
