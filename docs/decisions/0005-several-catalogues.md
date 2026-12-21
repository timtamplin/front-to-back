# 0005. Several catalogues, one result

**Status:** Accepted · **Date:** 2026-12-06

## Context
No single catalogue has everything. Frank Ocean's *Blonde* wasn't found on iTunes, and the search confidently offered a different album instead.

## Decision
Ask iTunes first for its covers. If nothing matches every word, ask Spotify (when configured) and MusicBrainz too. Merge duplicates and keep the copy with the better cover. Entering an album by hand always works.

## Why
- A wrong match is worse than no match in a personal record.
- Spotify stays optional, so the app works with no keys at all.

## Considered and rejected
- **Spotify as the main source**: it needs credentials, and it returns no genres for this app.

## Consequences
- Missing genres are filled in from Apple's catalogue. The Docker version can start with no API keys.
