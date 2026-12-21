# 0013. Rebuild the history rather than start from today

**Status:** Accepted · **Date:** 2026-12-21

## Context
The app was built over two days without version control. The decisions, dead ends and earlier designs existed only in the session log.

## Decision
Replay every recorded edit from that log and commit one step per round of feedback, dated when the work happened. Each of those commits says it was reconstructed. From here on, work is committed as it lands and decisions are written down when they're made.

## Why
- The route is as useful as the result: what was tried, and why it changed.
- The replay ends in exactly the code that was running, so the steps are the real ones.

## Considered and rejected
- **One "initial commit"**: honest, but it loses the story.
- **Inventing branches and pull requests** for work that never had them.

## Consequences
- One edit was made to the past: my home server's internal address in the README was masked, because it's hard to remove later.
- The screenshots in `docs/history` are those old versions running with today's library, so the albums in them are newer than the designs.
- Work follows Dropit's model: `feat/` branches into `staging`, then releases to `main`.
