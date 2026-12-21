# Front to Back

A log of albums listened to from the first track to the last. You type an album name, pick the match,
and add notes. The server fetches the metadata (year, genre, tracklist, runtime) and downloads the
cover into `data/covers/`, then serves both itself.

- **Stack:** Flask + gunicorn + SQLite (`data/ftb.db`), vanilla JS front end in `static/`.
- **Lookup:** iTunes Search API first (best covers, 1000px). MusicBrainz + Cover Art Archive are
  used when iTunes has no result matching every word of the search (e.g. Frank Ocean's *Blonde*).
  Results are re-ranked by word match.
- **Spotify (optional):** add `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET` to `.env` and restart. Spotify is then
  asked alongside MusicBrainz whenever iTunes has no full match. Duplicates across catalogues are merged,
  keeping the first (better-art) copy. Uses the client-credentials flow, so it never sees your Spotify account.
- **Model:** `albums` (one row per record) and `listens` (one row per time you heard it, with date and
  notes). Each listen has an `outcome`: `finished` (front to back), `bailed` (tried, couldn't get
  through it, with an optional `stopped_at` track) or `listening` (in progress; `stopped_at` is the track
  you're up to, `date` is when you started). Only albums with a finished listen are in the library;
  bailed-only albums show in the "Didn't make it through" record and are avoided by Dig. In-progress
  listens (one per album) sit in the library itself: in the covers view the record is half out of its sleeve, on the shelf the case is pulled up out of the row, and in the list a red dot shows the track. Tapping one opens a panel with a record whose needle shows how far in you are; "Finished it" / "Not for me" turn the
  same listen into `finished` or `bailed`, dated the day you resolve it. The rating
  belongs to the album and is a tier: 1 Good, 2 Loved, 3 Essential (converted from five stars once, on
  2026-12-06; pre-conversion copy at `data/ftb-before-tiers.db`). Deleting a listen is a soft delete, so Undo works.
- **Auth:** a single password (`FTB_PASSWORD` in `.env`) and a signed session cookie that lasts 180 days.
  Cookies are `Secure` by default; set `FTB_SECURE_COOKIE=0` in `.env` to sign in over plain http on the LAN.

Why it works this way, including the designs that didn't make it: [docs/decisions](docs/decisions/README.md). What's next: [docs/roadmap.md](docs/roadmap.md).

## Dig (suggestions)

`dig.py` builds a crate of suggestions from Deezer's public API (no key), along four routes that lead
*away* from the library: **one step over** (related artist of a highly-rated one), **two steps out**
(a related artist's related artist), **before your time** (older than where the library leans) and
**off the map** (an editors' pick in a genre never logged). Each card carries its reason. The crate is
stored (`dig_batch`) and served instantly; *Dig again* builds a new one (~10s, Deezer responses cached a
week). Dismissed and already-logged albums never come back. Owner only; visitors don't see it.

## Map

A fourth library view. Library artists are nodes (cover of your latest album, size by albums logged,
ring colour by genre); they're linked when Deezer lists one as related to the other, and more faintly
("kin") when they share two or more related artists. Genres gather into labelled regions. Dashed grey
nodes are unexplored artists related to yours, ranked by how many of your artists they touch (owner
only). Layout is a small force simulation in the page; names are shown by importance and hidden when
they'd collide, until you zoom. `/api/map` builds the graph from cached Deezer data (fast once warm).

## Sharing

The root URL is a read-only public view while sharing is on (default). Settings live in the `settings`
table and in the footer's Sharing panel: public, show notes, show albums not finished, show what you're listening through, show now playing, display name.

## Run

```
systemctl --user restart front-to-back      # service: ~/.config/systemd/user/front-to-back.service
journalctl --user -u front-to-back -f       # logs
```
Listens on `0.0.0.0:5020`. Dev: `.venv/bin/python app.py`.

## Public URL

The VPS Caddy (reached over WireGuard, home server = <home-server>) needs:

```
music.brkovic.duckdns.org {
    reverse_proxy <home-server>:5020
}
```

## Backup

Everything lives in `data/` (database + covers), and the nightly system restic run (03:00 UTC, whole `/`)
picks it up. A user timer, `ftb-snapshot.timer`, runs `snapshot.py` at 02:50 to write
`data/ftb-snapshot.db`, a consistent copy made with sqlite's backup API. **Restore from that file**,
not from `ftb.db`, which may have been copied mid-write.
