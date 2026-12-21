# 0014. Open source now, no commercial phase

**Status:** Accepted · **Date:** 2026-12-21

## Context
The idea: anyone with a server can have their own Front to Back. Dropit has a four-stage plan (private development, a private beta, a commercial identity, then a public release). This asks how much of it applies here.

## Decision
Make the repository public now and keep improving it in the open. No commercial phase. A Docker image comes later.

## Why
- It isn't something I'd charge for. Dropit's plan protects a head start; there isn't one to protect here.
- It already works, every day, for its first user. It can improve in public as well as in private.
- It leans on free music catalogues and cover art that isn't mine, which makes a paid service awkward.

## Considered and rejected
- **Docker image and private beta first**, then public. Safer for first impressions, but it delays sharing something that already works. The README says plainly that it's early.
- **A paid service**, like Letterboxd for albums. Not something I want to charge for.

## Consequences
- The README has to work for a stranger: what it is, pictures, and steps that run from a fresh clone.
- Everything from here is public as it's pushed: no secrets, internal addresses or personal details.
- **Parked:** a hosted version where people sign in to their own account, paid for by an optional "buy me a coffee". It would mean accounts and looking after other people's data (0008), so it waits until people ask.
