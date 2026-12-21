# 0008. Share a read-only library; accounts can wait

**Status:** Accepted · **Date:** 2026-12-06

## Context
I wanted to show it to everyone. That could mean a public view, accounts for friends, or giving people the app to run themselves.

## Decision
The address shows a read-only public view. The owner chooses whether visitors see notes, now playing, unfinished albums and albums in progress. No accounts.

## Why
- It is the smallest thing that lets people see it.
- Hosting other people's libraries means looking after their data, which is a different job.

## Considered and rejected
- **Accounts on my server**: parked until someone asks.
- **Packaging it for others**: put off then, picked up in 0014.

## Consequences
- Every write is refused by the server for visitors, not only hidden in the page.
