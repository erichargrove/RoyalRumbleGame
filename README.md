# Royal Rumble Game

A two-player scoring game for watching a Royal Rumble together. Each player is
dealt random entry numbers (5 each, or any count from 1 to 10), types in the wrestler behind each one as they
enter, and taps counters as eliminations happen. The app does the scoring,
keeps a history of every Rumble with all-time totals, and keeps the players'
shared ranking of the best Rumbles of all time.

The spec is [PLAN.md](PLAN.md). It runs on your own computer as a small local
web app (Python + FastAPI, plain JavaScript and CSS) and opens in your browser.

![The live screen](docs/screenshots/live.png)

*The live screen during a Rumble: the winner ticked on the left, and greyed-out
wrestlers that have been eliminated (the Eliminated tick never changes points).*

## Download and run (no Python needed)

Download the file for your computer from the project's GitHub **Releases**
page, unpack it and start the game. It opens in your browser; stop it with the
**Quit** button at the top of the page, or just close the tab: it stops by
itself a minute later.

- **Windows** (`RoyalRumble-<version>-windows-x64.zip`): unzip, open the
  `RoyalRumble` folder and double-click `RoyalRumble.exe`. The app isn't
  code-signed, so Windows SmartScreen may say it "protected your PC": click
  **More info**, then **Run anyway** (only needed the first time). Some
  antivirus programs are suspicious of unsigned apps too.
- **Linux** (`RoyalRumble-<version>-linux-x64.tar.gz`): unpack
  (`tar xzf RoyalRumble-*.tar.gz`) and run `RoyalRumble/RoyalRumble`. It runs
  on distributions at least as new as Ubuntu 22.04.

Keep the whole unpacked folder together: the program needs the files next to
it. The downloaded app uses the same data file as running from source (see
[Data storage](#data-storage)), so history carries over between versions.

## Setup and running (from source)

Needs Python 3.11 or newer.

```sh
python3 -m venv .venv
.venv/bin/pip install -e .          # Windows: .venv\Scripts\pip install -e .
.venv/bin/royalrumble               # Windows: .venv\Scripts\royalrumble
```

(or `.venv/bin/python -m royalrumble`). This starts a local server on
`127.0.0.1` (port 8766, next to SaltyBet's 8765) and opens the game in your
default browser. Stop it with the **Quit** button at the top of the page (it
asks first) or Ctrl+C in the terminal. Everything is saved as you go.

Closing the page works too: the app stops by itself one minute after the last
open tab or window of it is closed. Each open page holds a connection to the
app, so a tab left open in the background keeps it running, and reloading the
page or opening a second tab within the minute cancels the countdown. Nothing
happens before the page has opened once, so with `--no-browser` it waits for
you however long it takes.

Options:

- `--no-browser`: don't open a browser; open the printed URL yourself.
- `--port N`: use another port (1 to 65535, or 0 for any free port). If the
  port is taken, a free one is picked and printed.

Only one copy can use a data file at a time: the running server holds
`royalrumble.json.lock` until it stops. Starting the game again while it runs
just opens the running copy in the browser (it notes where it listens in
`royalrumble.json.url`, so this works even if it had to pick another port). If
another copy holds the lock in some other way, the page says so and offers
**Try again** once that copy is closed (once it works, this copy notes where
it listens too).

The server only listens on this computer (`127.0.0.1`), refuses requests for
other host names and writes sent from other web pages, and can't be shown in a
frame by other sites. There is no phone or network access.

Without a console (for example started with `pythonw`), messages go to
`royalrumble.log` next to the data file, trimmed when it gets over about 1 MB.

## Screens

It is a desktop web page for one computer that both players share (no phone
layout). The theme picker at the top has the same themes as SaltyBet (Nord,
Catppuccin, Gruvbox, Dracula, Tokyo Night); the choice is remembered.

- **First run** already has the players and Rumbles that ship with the app (see
  [Bundled Rumbles](#bundled-rumbles)). The players can be renamed later on
  the Home screen.
- **Home** picks the next Rumble from the pool of those you still want to
  watch, with a **Wheel** or a **Slot machine** (the last one used is
  remembered). A spin takes about 7 seconds; every Rumble in the pool is
  equally likely, and the pick is made before the animation starts. If your
  system asks for reduced motion, the pick shows straight away. Then **Start
  this Rumble** deals the numbers for it with that event's entrant count (30;
  20 for 1988, 40 for 2011, 50 for the Greatest Royal Rumble), or **Spin again** picks anew; spins change nothing and are
  not kept. You can add a [spin sound](#spin-sound). **Manage pool** unfolds the list, to add a Rumble (event and
  optional label) or remove one. **Pick** on a row makes that one your next
  Rumble without a spin; from there it is the same as a spin that landed on it. A Rumble leaves the pool by itself when you
  finish it or rank it; reopening it or removing it from the ranking doesn't
  put it back. With an empty pool, add a
  Rumble first.
- **Setup** shows each player's dealt numbers. Choose how many **numbers per
  player** (1 to 10, the same for both; every new Rumble starts at 5), change
  the entrant count, re-deal as often as you like, or discard. Changing either
  count deals again. The two players never share a number, so at most half the
  entrants can be chosen: with 10 entrants, 5 each. Fewer entrants lower the
  count if it no longer fits. **Start Rumble** locks all of it.
- **Live** shows the event name and label (both editable at the top) and has
  a panel per player with the running total, and a card per
  wrestler: entry number, name (type it when they come out; it saves as you
  type), the **+ Elimination** and **+ (opponent)'s wrestler** buttons with a
  **−** to take one back, and the Final four, Winner and Non-roster ticks.
  The **❌ Eliminated** tick greys a wrestler out once they're thrown out of
  the match, to see at a glance who you still have in the ring. It never
  changes any points, and the greyed-out card still works if a count needs
  fixing.
  Hover over a wrestler's points to see where they come from. **Finish
  Rumble** works with or without a winner ticked (the Rumble may be won by
  a wrestler neither of you has). With no winner ticked it asks first, so a
  stray tap doesn't end the match. It shows the final card with
  the result (and a little confetti, unless your system asks for reduced
  motion), and a **Rank this Rumble** button that opens the ranking with
  that Rumble waiting to be placed (**View ranking** when it is ranked
  already).
- **History** shows all-time totals per player (Rumbles won, total points,
  average, and how often their wrestler won the Rumble), then the finished
  Rumbles grouped by event: each event with both players' points for it (and
  who is ahead), then each of its Rumbles (e.g. Men's and Women's) with their
  scores, entrants and numbers per player. The all-time totals count every
  Rumble the same, however many numbers it had. Click one to see its final card, read-only; its event name and
  label can still be corrected there, and **Reopen…** makes it live again to
  fix a mistake.
  **⬇ CSV** downloads one row per wrestler of every finished Rumble (for
  spreadsheets; `date` is the local date shown in History, `created_utc` the
  stored time); **⬇ JSON** downloads everything with scores and totals.
- **Ranking** is the one list both players share of the best Rumbles of all
  time, #1 the best. Each row is an event and its optional label; a Rumble
  played in the app also shows its Rumble winner and both players' scores,
  and clicking it opens its final card. Others say "not played in app".
  When placing a Rumble, a dashed "goes here" row shows where it will go:
  drag that row to its place, or type its position (or **Top**/**Bottom**).
  The Position box and **Place at #N** follow the drag; nothing is saved
  until you press **Place at #N** (**Cancel** drops it). It goes in there
  and the rest move down; the other rows can't be dragged while placing. Drag a row by
  its **⠿** handle (or anywhere on it) and drop it where it belongs: a line
  shows where it will land, and dropping it where it was changes nothing.
  **▲**/**▼** move a row one place, **✕** removes it (after asking). **Add a Rumble** adds one you
  watched outside the app, at a position or last. **⬇ Ranking CSV**
  downloads the list.

Clicks are sent one at a time in order, so quick taps on a counter all count.
If the data file can't be loaded, or another copy of the app is already using
it, the page says so and offers what can be done (start over, try again).

| Setup | History |
| --- | --- |
| ![Setup](docs/screenshots/setup.png) | ![History](docs/screenshots/history.png) |

| Next Rumble: the wheel | Next Rumble: the slot machine, with Manage pool open |
| --- | --- |
| ![The wheel](docs/screenshots/picker-wheel.png) | ![The slot machine](docs/screenshots/picker-slot.png) |

![The ranking](docs/screenshots/ranking.png)

## Spin sound

The wheel and the slot machine can play a sound of your own while they spin.
The app doesn't come with one. Put an MP3 named exactly `spin.mp3` in a
`sounds` folder next to the data file (create the folder if it isn't there):

- Linux: `~/.local/share/royalrumble/sounds/spin.mp3` (or
  `$XDG_DATA_HOME/royalrumble/sounds/spin.mp3`)
- Windows: `%APPDATA%\RoyalRumbleGame\sounds\spin.mp3`
- With `ROYALRUMBLE_DATA_FILE` set: `sounds/spin.mp3` next to that file

Then reload the page. Files with another name, or over 10 MB, are ignored. The folder is
outside the app, so a new version keeps your sound, and the downloaded app and
one run from source share it.

A spin takes 7 seconds, so a clip of about that length fits best. It starts
with the spin and starts over with **Spin again**; it stops when you start the
Rumble, go to History or Ranking, switch to another browser tab or reload. The speaker button (🔊) at the top of the
picker mutes it, and the browser remembers that. Without a `spin.mp3` there is
no button and no sound. There is no spin, so no sound, if your system asks for
reduced motion.

## Scoring

For one player in one Rumble:

| What | Points |
| --- | --- |
| Elimination by one of their wrestlers | +1 |
| Elimination of the other player's wrestler | +1 extra (2 in total) |
| Wrestler in the final four | +5 |
| Their wrestler wins | +10 (the winner is also in the final four: 15) |
| Non-roster wrestler (celebrity, announce team...) | +2, once |

Scores are always worked out from the saved data and never stored, so fixing a
mistake never leaves a stale total. All of it lives in
[`royalrumble/scoring.py`](royalrumble/scoring.py).

## Rules the app enforces

- Exactly two players, with different names (up to 30 characters).
- Every Rumble has an event name, e.g. "Royal Rumble 1997" (required, up to
  60 characters); history and stats are organized by it. An optional label
  (up to 40 characters, e.g. "Men's") tells apart Rumbles of the same event.
  Both can be changed any time, even after the Rumble is finished.
- A Rumble has 10 to 60 entrants (default 30). Each player gets 5 different
  numbers from 1 to that count, or any other amount from 1 to 10 that is at
  most half the entrants; both players get the same amount, and never the same
  number. Numbers can be re-dealt, and the two counts changed, only before the
  Rumble starts.
- Only one Rumble is in setup or live at a time.
- Wrestlers can only be edited while the Rumble is live. A finished Rumble is
  read-only until it is reopened.
- Eliminations go up and down one at a time. A counter never goes below zero,
  eliminations of the opponent's wrestlers are always counted in the
  eliminations too, and no wrestler eliminates more than `entrants - 1`, or
  more than the wrestlers the other player owns (the numbers per player).
- Ticking winner also ticks final four; final four can't be unticked while
  winner is ticked. One winner per Rumble, at most four in the final four.
- A Rumble can be finished without a winner: the winner tick is only for
  the +10 bonus when one of your wrestlers wins.
- The ranking has each event+label pair once (case doesn't matter), with the
  same name rules as Rumbles. Only a finished Rumble can be ranked from its
  result card; positions run from 1 to one past the last.
- A ranking entry is linked to its Rumble by id, and winner and scores are
  read from the Rumble, never copied. An entry without a link is linked
  automatically to a finished Rumble with the same event and label (the most
  recent one if several match), e.g. when you finish a Rumble that is
  already on the list. Renaming a ranked Rumble renames its entry (refused
  if another entry already has the new name); reopening it changes nothing;
  an entry whose Rumble is gone keeps its event and label without a link.
- The pool has each event+label pair once (case doesn't matter), with the
  same name rules. Finishing a Rumble removes the entry with its event and
  label, in the same save. So does ranking one, whether from its result card,
  typed on the Ranking tab, or by renaming or automatic linking. You can still
  add a ranked Rumble to the pool by hand, to watch it again.

## API

A FastAPI app in [`royalrumble/app.py`](royalrumble/app.py); the routes only
call the game, all rules stay in `game.py` and `scoring.py`. Every change
replies with `{"state": ..., "saved": true|false, "rumble": ...}`;
`saved: false` comes with `save_error` (the change is kept in memory and
saved with the next one). Refused changes answer 400 (404 for an unknown
Rumble or wrestler) with a `detail` message meant for the players.

| Method and path | What it does |
| --- | --- |
| `GET /api/state` | Players, the current Rumble (with points), all-time totals, limits, status of the data file, `ranked_rumbles` (ids of the Rumbles in the ranking), `spin_sound` (whether there is a [spin sound](#spin-sound)) |
| `POST /api/players` | `{"names": [a, b]}`: set or rename the two players |
| `POST /api/rumbles` | `{"event": "Royal Rumble 1997", "entrants": 30, "label": ""}`: create a Rumble and deal the numbers (`event` required, the others optional) |
| `GET /api/rumbles/{id}` | One Rumble with its points |
| `PATCH /api/rumbles/{id}` | `{"event"?, "label"?, "entrants"?, "numbers_per_player"?}`: event and label any time, the other two only in setup (re-deals). Fewer entrants lower the numbers per player if needed |
| `DELETE /api/rumbles/{id}` | Discard a Rumble that is still in setup |
| `POST /api/rumbles/{id}/redeal` | Deal new numbers (setup only) |
| `POST /api/rumbles/{id}/start`, `/finish`, `/reopen` | setup → live → finished (winner optional) → live again |
| `PATCH /api/rumbles/{id}/wrestlers/{player}/{number}` | `{"name"?, "non_roster"?, "final_four"?, "winner"?, "out"?}` (`out`: the Eliminated tick, display only) |
| `POST /api/rumbles/{id}/wrestlers/{player}/{number}/eliminations` | `{"kind": "plain" \| "opponent", "delta": 1 \| -1}` |
| `GET /api/history` | Finished Rumbles with scores, newest first; the same grouped by event (`events`: each player's points and wins per event); all-time totals |
| `GET /api/export.csv`, `/api/export.json` | Download the finished Rumbles (CSV: one row per wrestler, with the event name; JSON: also the per-event totals, the ranking and the pool) |
| `GET /api/ranking` | The ranking, best first: `position`, `id`, `event`, `label`, `rumble_id` and, for a linked Rumble, `rumble` (status, scores, leader, winner) |
| `POST /api/ranking` | `{"event"?, "label"?, "position"?, "rumble_id"?}`: add an entry at `position` (default last). With `rumble_id` (a finished Rumble) its own event and label are used; otherwise `event` is required. Replies with `ranking`, the new `entry` and the `pool` too (a ranked Rumble leaves it) |
| `POST /api/ranking/{id}/move` | `{"position": n}` (drag and drop) or `{"direction": "up" \| "down"}` (the arrows) |
| `DELETE /api/ranking/{id}` | Remove an entry (its Rumble stays in History) |
| `GET /api/ranking.csv` | Download the ranking: position, event, label, played in app, Rumble winner, both players' points, who won |
| `GET /api/pool` | The pool: `id`, `event`, `label`, `entrants` (the event's own count) |
| `POST /api/pool` | `{"event": "Royal Rumble 1999", "label"?, "entrants"?}`: add an entry; a duplicate is refused. Replies with `pool` and the new `entry` too |
| `DELETE /api/pool/{id}` | Remove an entry |
| `POST /api/pool/spin` | Pick a random `entry` (also replies with the `pool` it came from); changes nothing. `409` when the pool is empty |
| `GET /api/spin-sound` | The players' own [spin sound](#spin-sound) (`audio/mpeg`); `404` when there is none (or it is over 10 MB) |
| `POST /api/session/retry` | Try to open the data file again (after another copy closed) |
| `POST /api/session/start-over` | `{"confirm": true}`: after a corrupt data file, start empty |
| `POST /api/quit` | Stop the server (only when started by the launcher) |
| `GET /api/presence` | Held open by each page (event stream); the server stops a minute after the last one closes. `204` when not started by the launcher |

`player` is 0 or 1 (the order of `players`). The server only answers requests
for `127.0.0.1` or `localhost` and refuses writes sent from other web pages
(checked with the `Origin` and `Sec-Fetch-Site` headers); no page may frame it.

## Data storage

Everything is in one JSON file:

- Linux: `~/.local/share/royalrumble/royalrumble.json` (or under
  `$XDG_DATA_HOME`)
- Windows: `%APPDATA%\RoyalRumbleGame\royalrumble.json`

Set `ROYALRUMBLE_DATA_FILE` to use another file. The file is handled the same
way as SaltyBet's:

- Saves are atomic (temp file, fsync, rename) and the previous version is kept
  as `royalrumble.json.bak`.
- A file that can't be read or fails validation is copied to
  `royalrumble.json.corrupt-<timestamp>` and nothing is saved until you choose
  to start over (only offered once that copy exists).
- Starting over never touches the last good `royalrumble.json.bak`: it is
  first copied to `royalrumble.json.bak.before-start-over-<timestamp>`, and
  the first save afterwards does not refresh it.
- A symlinked data file is written through, keeping the link; an existing
  file keeps its permissions.
- `royalrumble.json.lock` makes sure only one copy of the app uses the file.

A Rumble with another count than 5 numbers per player has it in
`numbers_per_player`; without that key the count is 5, and a count of 5 is
never written. Versions up to 0.3.1 refuse a file with that key, so you can go
back to one of them only as long as no Rumble in the file has another count.

### Bundled Rumbles

`royalrumble/data/history.json` holds past Rumbles that ship with every
release, in the same format as the data file. Each start adds the ones your
data file doesn't have yet (for those it has, only the date is corrected). A Rumble
is recognised by its dealt numbers, so it is never added twice. If your data
file has other player names than the bundled ones, nothing is added.

To ship newer Rumbles, copy the finished ones from the `rumbles` list of your
`royalrumble.json` into it before releasing a new version.

### Bundled ranking

`royalrumble/data/ranking.json` is the ranking that ships with the app
(`{"ranking": [{"event": ..., "label": ...}, ...]}`, best first). It is added
only to a data file that has no `ranking` key at all (a new install, or a
data file from 0.1.x), after the bundled Rumbles, so Royal Rumble 1990 is
linked straight away. A ranking you emptied stays empty, and a later release
never reorders or changes your list.

The data file keeps the ranking in its `ranking` list (the order is the
ranking) and `ranking_next_id`, so an entry's id is never used again. A data
file with a ranking can't be opened by 0.1.x versions of the app.

### Bundled pool

`royalrumble/data/pool.json` is the pool that ships with the app: 38 Rumbles
(`{"pool": [{"event": ..., "label": ..., "entrants": null}, ...]}`; null
means the event's usual count, see `EVENT_ENTRANTS` in `game.py`). It is
added only to a data file that has no `pool` key (a new install, a data file
from 0.2.x or older, or after starting over), leaving out any Rumble you have
already finished or ranked. A pool you emptied stays empty, and a later
release never changes your list.

The data file keeps it in `pool` and `pool_next_id`. A data file with a pool
can't be opened by 0.2.x or older versions of the app.

## Development

```sh
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m unittest discover tests
```

The tests only ever use temporary folders, never your real data file. They
run on Linux and Windows with Python 3.11 and 3.13 in GitHub Actions.

The spin sound, Setup and picking from the pool also have tests in a real
browser, skipped unless Playwright and a browser for it are installed:

```sh
.venv/bin/pip install -e ".[dev,browser]"
.venv/bin/playwright install chromium-headless-shell
```

To try changes without touching your real data, point the app at a scratch
file:

```sh
ROYALRUMBLE_DATA_FILE=/tmp/rumble-test.json .venv/bin/royalrumble
```

## Building the app

The downloads are built with [PyInstaller](https://pyinstaller.org), which
can't build for another OS, so each one is built on its own OS:

```sh
.venv/bin/pip install -e ".[dev,package]"
.venv/bin/python packaging/build.py
```

This builds `dist/RoyalRumble/`, runs `packaging/smoke_test.py` on the built
program (it starts it without a console on a temporary data file, checks the
page, static files, the bundled history, ranking and pool, saving, a second launch,
Quit and the lock), then packs it
as `dist/RoyalRumble-<version>-<os>-<arch>.zip` (Windows) or `.tar.gz`
(Linux). `--no-test` skips the smoke test. It stops if an audio file got into
the build: user-supplied audio ([spin sound](#spin-sound)) is never bundled.

GitHub Actions (`.github/workflows/build.yml`) runs the tests, then builds and
smoke tests on Windows and Linux for pull requests that touch the app.
Pushing a version tag also publishes both downloads and their SHA-256
checksums as a GitHub Release:

```sh
git tag v0.1.0 && git push origin v0.1.0
```

For a new version, bump `__version__` in `royalrumble/__init__.py` and
`version` in `pyproject.toml` first: the release fails if either does not
match the tag. Re-running a release job replaces its downloads. The builds are
not code-signed (see the SmartScreen note above).
