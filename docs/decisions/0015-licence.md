# 0015. AGPL-3.0 as the licence

**Status:** Accepted · **Date:** 2026-12-21

## Context
Code without a licence can be read but not legally reused, so a public repository isn't open source until it has one.

## Decision
AGPL-3.0. Anyone can run, change and share it. Anyone who runs a changed version for other people has to share their changes.

## Why
- It suits software that runs on a server: improvements come back, even when someone only hosts it.
- It leaves room for the hosted version in 0014 without someone else running a closed copy of it.
- It's the easier choice to change. The owner can move to a looser licence later; going stricter doesn't affect copies already out there.

## Considered and rejected
- **MIT:** simpler and more widely used, but anyone could run a closed version and give nothing back.

## Consequences
- Some companies avoid AGPL code. That matters little for a personal music log.
- Album covers and details aren't covered; they belong to their owners.
