# 0002. A self-hosted app that fills in the details itself

**Status:** Accepted · **Date:** 2026-12-06

## Context
The first prototype was a claude.ai artifact. Its sandbox can't reach outside services, so it couldn't fetch cover art or album details, and every field had to be typed in.

## Decision
A small Flask and SQLite app on my own server. You type an album name, pick the match and add notes. The server fetches the year, genre, tracklist and cover, and keeps its own copy.

## Why
- If logging takes effort, it stops happening.
- Covers and data stay put even if a catalogue changes or disappears.
- One process and one data folder make it easy to run and back up.

## Considered and rejected
- **Staying on the artifact** and entering details by hand.

## Consequences
- It needs a server, which makes easy installation the main question if others are to use it (0014).
