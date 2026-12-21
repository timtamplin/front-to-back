# Roadmap

The goal: someone with a server downloads Front to Back and has their own. The reasoning is in [decision 0014](decisions/0014-packaging-for-others.md), which is still a proposal.

## 1. Make it installable

What ties it to one server today, found by reading the code:

- [ ] A Dockerfile and `docker-compose.yml`, with `data/` as the only volume.
- [ ] First-run setup: choose a password in the browser. Today the app won't start without `FTB_PASSWORD` and `FTB_SECRET` in a file.
- [ ] No built-in address. The public URL and Spotify callback default to my domain; they should come from settings.
- [ ] Sign-in that works on a home network. Cookies need HTTPS by default, so a plain `http://` install looks like a wrong password.
- [ ] Limit password guesses. Today there is only a one-second delay.
- [ ] A private default for new installs. Today the library is public until you turn it off.
- [ ] A library that looks good when empty.
- [ ] Export and import, so nobody's log is locked in.
- [ ] Fonts served by the app instead of Google.
- [ ] Basic tests: log, edit, finish, bail, and visitors can't write.
- [ ] A README for someone who has never seen it, with screenshots.

## 2. Small beta

A few friends with their own servers install it using only the README.

- [ ] Did they get it running without asking me anything?
- [ ] Are they still logging albums after a month?
- [ ] What did they miss first?

## 3. Public release

- [ ] Choose a licence.
- [ ] Final check for secrets and personal details across the whole history.
- [ ] Publish the image and make the repository public.

## Parked

Good ideas, not being worked on: a weekly crate, digging from the album on stage, a "from memory" marker for albums first heard long ago, accounts for friends, a desktop app.
