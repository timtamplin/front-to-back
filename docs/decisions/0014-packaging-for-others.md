# 0014. Give people their own copy: a Docker image, in stages

**Status:** Proposed · **Date:** 2026-12-21

## Context
The idea: anyone with a server can download Front to Back and have their own. Dropit has a four-stage plan (private development, a small private beta, a commercial identity, then a public release). This asks how much of it applies here.

## Decision
Follow the same order, without the commercial stage:

1. **Make it installable.** One container, one data folder, setup in the browser.
2. **Small beta.** A few friends who run their own servers install it from the README alone.
3. **Public release.** Source, image, licence, screenshots and my live library as the demo.

See the [roadmap](../roadmap.md).

## Why
- Dropit's plan protects a product that may be sold. Front to Back is a gift and a portfolio piece, so there is no head start to protect and little reason to wait once it installs cleanly.
- It leans on free music catalogues and cover art that isn't mine. Running that as a paid service is a different matter from people running their own copy.
- It is smaller than Dropit and could go public first, which would test the release process at low risk.

## Considered and rejected
- **Publishing today**: it is tied to my server and has no tests.
- **A hosted version**: means accounts and other people's data (0008).

## Consequences
- Open questions: which licence, who the beta testers are, and whether it goes public before Dropit.
