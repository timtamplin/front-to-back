# 0003. Turn the sleeve over to see the tracklist

**Status:** Accepted · **Date:** 2026-12-06

## Context
Two versions each had half of it. The first had the spotlight and dark room. The second was cleaner and opened albums into their own page, but lost the room, and clicking a library album no longer put it on the stage.

![The clean version, which lost the room](../history/stage-1-clean-look.jpg)

## Decision
Clicking an album in the library puts it on the stage. Clicking the album on the stage lifts it and flips it like a record sleeve, with the tracklist, rating and listens on the back.

## Why
- Each click has one meaning: choose an album, then look closer.
- It is how a real record works, so it needs no explanation.

## Considered and rejected
- **A separate album page**: it takes you out of the room.

## Consequences
- Everything about an album lives on the back of its sleeve.
