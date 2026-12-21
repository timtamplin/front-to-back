# Front to Back

A log of albums heard from the first track to the last. Flask + SQLite, one hand-written page (`static/index.html`), no build step. The README covers how it works; `docs/decisions/` covers why.

## Working on it

- `main` is prod, `staging` is where finished work is tried. Each feature gets `feat/<name>` (fixes `fix/<name>`, docs `docs/<name>`) cut from `staging`, then a pull request into `staging`. Merge only when the owner is happy; release `staging` to `main` on their say-so. Merge commits, not squash.
- Write each settled decision to `docs/decisions/` as it's made, on the branch where the work happens, and add it to the index. Keep rejected designs too, with a screenshot in `docs/history/`.
- **The running app serves this folder.** `static/` changes are live at once; Python changes need `systemctl --user restart front-to-back`. Switching branches changes the live site.
- `data/` and `.env` are never committed. Test against a copy of `data/`, never the real one: earlier test runs changed real listens.
- The repository is meant to go public: no secrets, internal addresses or personal details in code, docs or commit messages.

## Settled design rules

- One album on the stage. Nothing else competes with it.
- Things in progress live inside the library, not in a new region (0012).
- Colour comes from the covers. The red dot is the one recurring signal; gold means Essential.
- The library holds only albums heard to the end, plus those in progress.

## Pitfall

All CSS is in one file, so class names collide easily (`.step`, `.bar`, `.prog`, `.ghead` and `.spin` are taken). Search before adding a class.
