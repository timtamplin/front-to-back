# 0007. Covers, shelf, list and map

**Status:** Accepted · **Date:** 2026-12-06

## Context
With 40-odd albums on the first day, an endless grid was going to stop working. I wanted a view with some character, like CD cases on a shelf, alongside practical ones.

![The shelf](../history/shelf.jpg)

## Decision
Four views of the same library: covers, a CD shelf, a compact list and a map of how the artists connect. One "Group by" menu organises the library, and a jump bar appears once there are several groups.

## Why
- Each view answers a different question: what does it look like, what do I own, where is it, how does it fit together.
- Quirky is fine as long as the plain option is one click away.

## Considered and rejected
- **Only sorting the grid**: tidy, but still an endless scroll.

## Consequences
- New states, such as an unfinished album, need a sensible form in every view.
