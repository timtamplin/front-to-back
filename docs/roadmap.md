# Roadmap

The goal: someone with a server downloads Front to Back and has their own. The repository is public and it runs from a clone today; the next step is making that easy. The reasoning is in [decision 0014](decisions/0014-packaging-for-others.md).

## Next: easy to install

What still ties it to one server, found by reading the code:

- [ ] A Dockerfile and `docker-compose.yml`, with `data/` as the only volume.
- [ ] First-run setup: choose a password in the browser. Today the app needs `FTB_PASSWORD` and `FTB_SECRET` in a file, and an empty password lets anyone in.
- [ ] No built-in address. The public URL and Spotify callback default to my domain; `.env.example` overrides them, but they shouldn't be there.
- [ ] Sign-in that works on a home network. Cookies need HTTPS by default, so a plain `http://` install looks like a wrong password.
- [ ] Limit password guesses. Today there is only a one-second delay.
- [ ] A private default for new installs. Today the library is public until you turn it off.
- [ ] A library that looks good when empty.
- [ ] Export and import, so nobody's log is locked in.
- [ ] Fonts served by the app instead of Google.
- [ ] Basic tests: log, edit, finish, bail, and visitors can't write.
- [x] A README for someone who has never seen it, with screenshots.

## Then: watch a few people use it

- [ ] Did they get it running using only the README?
- [ ] Are they still logging albums after a month?
- [ ] What did they miss first?

## Parked

Good ideas, not being worked on: a hosted version with accounts and an optional "buy me a coffee", a weekly crate, digging from the album on stage, a "from memory" marker for albums first heard long ago, a desktop app.
