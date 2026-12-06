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
  notes). The rating belongs to the album. Deleting a listen is a soft delete, so Undo works.
- **Auth:** a single password (`FTB_PASSWORD` in `.env`) and a signed session cookie that lasts 180 days.
  Cookies are `Secure` by default; set `FTB_SECURE_COOKIE=0` in `.env` to sign in over plain http on the LAN.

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

Everything lives in `data/` (database + covers).
