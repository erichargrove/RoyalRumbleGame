# Royal Rumble Game: plan

Status: plan agreed with Eric on 2026-12-21. Written by the Planner bot. Updated the same day with Eric's requirement of a required event name per Rumble (see "Event name").

## What it is

Two players watch a Royal Rumble together. For each Rumble, the app deals each player random, different entry numbers (5 each unless changed). While watching, they type in the wrestler behind each number and tap counters as things happen. The app does all the scoring and keeps a history of every Rumble plus all-time totals.

## Decisions

| Topic | Decision |
| --- | --- |
| Players | Exactly two. Names set once (stored), reused each Rumble. |
| Event name | Required for every Rumble: the Royal Rumble event being watched, e.g. "Royal Rumble 1997". Entered when creating the Rumble, editable afterward (even once finished). History and stats are organized by it. Cleaned like other names (trimmed, NFC, at most 60 characters, no control or invisible characters). |
| Entrants per Rumble | Configurable when creating a Rumble, default 30 (20, 40, 50 or any whole number from 10 to 60; 50 is for the Greatest Royal Rumble). Men's and women's Rumbles are simply separate Rumbles; an optional label (e.g. "Men's") is stored with each. |
| Dealing numbers | 5 unique numbers per player by default (1 to 10, see "Numbers per player"), drawn from 1..N with no overlap between players. Numbers can be re-dealt until the Rumble is started. |
| Unassigned numbers | Not tracked at all. The app only tracks the wrestlers the players own. |
| Wrestler name | Typed live per number (name field next to each number), plus a "non-roster" checkbox (celebrity, announce team, etc.). |
| Eliminations | A tally per wrestler, no victims recorded. Two buttons per wrestler: "+ Elimination" (+1 point) and "+ Elimination of opponent's wrestler" (counts as an elimination AND adds the extra point, so +2). A minus button next to each counter fixes mistakes. |
| Co-eliminations | Each credited wrestler just gets its own tap, so each earns its points. Nothing special is needed. |
| Eliminations by or of non-player wrestlers | Not tracked; players only tap for their own wrestlers. |
| Final four | A "final four" checkbox per wrestler (+5 each). |
| Winner | A "winner" checkbox per wrestler (+10). The winner is also a final-four wrestler, so a winner is worth 15 from those two bonuses. The winner is only a bonus: if neither player holds the winning wrestler, no winner is ticked and the Rumble can still be finished. Only one winner per Rumble. |
| Non-roster bonus | +2 once per non-roster wrestler (flat, not per elimination). |
| History | Every Rumble is saved. A history page lists past Rumbles with final scores, and shows all-time totals for the two players (Rumbles won, total points, average). |
| Running it | Same stack as SaltyBet: Python + FastAPI backend, vanilla JS + CSS frontend, no build step, one command to start. Desktop web app only, used on one computer by both players (no phones, no LAN); listens on 127.0.0.1 only, like SaltyBet. Data in a JSON file. |
| Themes | Same theme set and switcher as SaltyBet and ServerDash (Nord, Catppuccin, Gruvbox, Dracula, Tokyo Night). |

## Scoring (the single source of truth)

For one player in one Rumble:

- +1 per elimination by one of their wrestlers
- +1 extra per elimination of the other player's wrestler (so those eliminations are worth 2 in total)
- +5 per wrestler in the final four
- +10 if their wrestler wins the Rumble (that wrestler also has the +5, total 15)
- +2 once per non-roster wrestler

Worked example: wrestler A has 3 eliminations, one of them of the opponent's wrestler, and is in the final four: 3 + 1 + 5 = 9. If A also wins: 9 + 10 = 19. If A is a celebrity: add 2.

The app derives "elimination of opponent" points from its own counter, so the total is `eliminations + opponent_eliminations`, with `opponent_eliminations <= eliminations`.

## Data model (JSON file)

```
{
  "players": ["Eric", "Friend"],
  "rumbles": [
    {
      "id": 1,
      "event": "Royal Rumble 1997",
      "label": "Men's",
      "created": "2026-01-31T01:00:00Z",
      "entrants": 30,
      "status": "setup" | "live" | "finished",
      "winner": null | {"player": 0, "number": 17},
      "wrestlers": [
        {
          "player": 0,
          "number": 4,
          "name": "",
          "non_roster": false,
          "eliminations": 0,
          "opponent_eliminations": 0,
          "final_four": false,
          "winner": false,
          "out": false
        }
      ]
    }
  ]
}
```

`out` is the Eliminated tick (added in 0.2.0): it only greys the wrestler out on the page and is never part of any score. Files from older versions, without it, load as `false`.

Scores are always computed from this data and never stored, so fixing a mistake never leaves a stale total. The JSON file uses the same safety rules as SaltyBet: atomic save, `.bak` backup, corrupt-file copy, and a lock file so only one copy runs.

## Event name

Each Rumble is labeled with the event being watched ("Royal Rumble 1997"), so history and stats show how each player did at each Rumble event. It is required, because it is what the stats are organized by. The optional label stays: a 1997 men's Rumble and a 1997 women's Rumble are separate Rumbles under the same event name. Event names that differ only in upper/lower case count as one event.

## Screens

1. **Home**: start a new Rumble (since 0.3.0 by spinning for it, see "Next Rumble picker"), continue the live one, link to history. First run asks for the two player names.
2. **Setup**: shows each player's dealt numbers and how many each gets (5 at first, see "Numbers per player"), with a "Re-deal" button. "Start Rumble" locks the numbers.
3. **Live**: shows the event name (editable) and label, then two player panels side by side with a running total each. Each wrestler card shows its number, name field, non-roster checkbox, the two plus buttons with minus buttons and counts, final-four and winner checkboxes, and its points. Layout is designed for a desktop browser window; large, easy-to-click buttons.
4. **History**: all-time totals, then past Rumbles grouped by event name, which is the main identifier: each event shows each player's score for that event, and each of its Rumbles (by label) with its scores; open one to see its final card (read-only unless "reopen" is pressed). The event name and label can be corrected there.

## API (FastAPI)

- `GET /api/state`: players, current Rumble, history summary.
- `POST /api/players`: set the two player names.
- `POST /api/rumbles`: create (event, required; entrants; label), dealing numbers.
- `PATCH /api/rumbles/{id}`: change event or label (any time), or entrants or numbers per player (setup only).
- `POST /api/rumbles/{id}/redeal`: only while status is `setup`.
- `POST /api/rumbles/{id}/start`, `.../finish`, `.../reopen`.
- `PATCH /api/rumbles/{id}/wrestlers/{player}/{number}`: name, non_roster, final_four, winner.
- `POST .../eliminations` with `{kind: "plain" | "opponent", delta: +1 | -1}`; the backend refuses to go below zero or to let `opponent_eliminations` exceed `eliminations`.
- `GET /api/history`: past Rumbles, the same grouped by event with each player's score per event, and all-time totals.
- All scoring lives in one Python module with unit tests; the routes stay thin.

## Phases (suggested PRs)

1. **Core and tests**: scoring module, data model, JSON storage with the SaltyBet safety rules, dealing logic (unique, no overlap, reproducible with a seeded RNG for tests).
2. **API**: routes above plus API tests (validation, undo bounds, one winner, winner implies final four, re-deal only in setup).
3. **Frontend**: Home, Setup, Live and History screens, themes, desktop layout (no phone layout needed).
4. **Launch**: one command to start the local server and open the browser (as SaltyBet does), README.
5. **Polish** (optional): reopen/finished flow, export history, small celebration for the winner.

## Things to settle while building

- **Local only.** Reuse SaltyBet's localhost-only protections (127.0.0.1 binding, host and cross-site write checks, single-instance lock, a second launch just opens the running copy).
- **Winner implies final four.** Setting winner should automatically tick final four; clearing final four should refuse while winner is set.
- **Entry number range** follows the entrant count; numbers must stay within it, and changing the count is only allowed in setup.
- **Counters use +1/-1 steps** (not "set to"), so a double-click or a quick correction never overwrites a count.
- **Python version.** Match SaltyBet (3.11+).

## Out of scope for now

Recording who eliminated whom, tracking non-player wrestlers or unassigned numbers, more than two players, accounts or logins, phone or LAN access, automatic wrestler lookups, and internet hosting.

## Ranking (added 2026-12-22, planned for 0.2.0)

Eric and Adam keep one shared, numbered list of the Rumbles they watch, to find the best Rumble of all time. Decisions agreed with Eric on 2026-12-22 (the plan was written by the Planner bot). Built for 0.2.0; see "Decisions made while building" at the end of this section.

### Decisions

| Topic | Decision |
| --- | --- |
| One list | A single shared ranking for both players, position 1 is the best. |
| What an entry is | An event name plus an optional Men's/Women's label (the same event/label rules as Rumbles: trimmed, NFC, case-insensitive match). Each event+label pair can appear only once. An entry is linked to a saved Rumble when one exists. Entries for Rumbles never played in the app are allowed and added by typing the event and label on the ranking page. |
| Linking | An entry stores the id of its linked Rumble. A finished Rumble with the same event and label (case-insensitive) is linked automatically when the entry has no link; if several match, the most recent finished one is used. |
| Placing | Pick a position number; the Rumble is inserted there and the rest move down. Every row has up/down buttons to reorder later and a remove button. No drag and drop at first; added later at Eric's request (see "Decisions made while building"). |
| Getting there | A **Rank this Rumble** button on the finished result card opens the ranking page with that Rumble waiting to be placed (it shows **View ranking** instead when it is already ranked). A **Ranking** tab in the main navigation is always available to browse, reorder, remove, or add an unplayed Rumble. Ranking later from History is not included. |
| Row contents | Position, event, label. Linked finished Rumbles also show the winner and both players' scores and open the result card when clicked; unlinked entries show "not played in app". No notes and no dates. |
| Edits | Renaming the event or label of a linked Rumble updates its ranking entry (the link is by id). Reopening a Rumble changes nothing. Discarding a Rumble keeps the entry as a plain event+label with no link; Eric can remove it by hand. |
| Bundled ranking | Ships with the app next to the bundled history (`royalrumble/data/ranking.json`). Seeded only when the data file has no `ranking` key at all, so a ranking that is empty because it was cleared stays empty, and a later release never reorders or changes Eric's list. |
| Bundled list (best first) | 1. Royal Rumble 2025 (Men's); 2. Royal Rumble 1992; 3. Royal Rumble 2004; 4. Royal Rumble 1997; 5. Royal Rumble 1990; 6. Royal Rumble 2024 (Women's). Only 2025 and 2024 have a label; the others have none. Royal Rumble 1990 is already in the bundled history and is linked on first start. |
| Exports | The ranking is stored in the data file and included in `/api/export.json`. A separate **Ranking CSV** button on the ranking page downloads it. The existing Rumbles CSV is unchanged. |
| Release | One PR with tests, README and PLAN updates and a version bump to 0.2.0, then the usual release. |

### Data model

A new top-level key in the data file:

```
"ranking": [
  {"id": 1, "event": "Royal Rumble 2025", "label": "Men's", "rumble_id": null},
  {"id": 2, "event": "Royal Rumble 1990", "label": "", "rumble_id": 5}
]
```

The list order is the ranking; `id` is a stable counter that never gets reused; `rumble_id` is null when no saved Rumble is linked. Winner and scores are read from the linked Rumble, never copied, so a corrected Rumble can never leave stale numbers in the ranking.

### API

- `GET /api/ranking`: the ordered list with, for linked finished Rumbles, the winner and both scores.
- `POST /api/ranking`: add an entry `{event, label?, position?, rumble_id?}`; rejects a duplicate event+label, a position outside 1..N+1, or a Rumble that is not finished.
- `POST /api/ranking/{id}/move`: `{position}` or `{direction: "up" | "down"}`.
- `DELETE /api/ranking/{id}`.
- `GET /api/ranking.csv`: position, event, label, winner, both scores.
- `GET /api/state` tells whether each finished Rumble is ranked, so the result card can show the right button.

### Rules the app should enforce

- Only a finished Rumble can be ranked from the result card; unplayed entries are added from the ranking page.
- Names go through the same cleaning as event names (length, control characters).
- Moving, adding, and removing are saved atomically with the same safety rules as the rest of the data file, and an invalid `ranking` section in a data file is treated like any other invalid data (copy kept, nothing saved until Eric chooses to start over).
- Rename, discard and reopen behave as in the Edits row above.

### Tests and checks

Seeding on a file with no ranking, with an empty ranking, and with a ranking that has changes; the auto-link of 1990; duplicate and out-of-range positions; move up/down at the ends; rename following; discard unlinking; reopen not changing the list; ranking CSV and JSON export; the result card showing Rank vs View ranking. Check the ranking tab and the placing flow in a real browser with screenshots, in a few themes.

### Out of scope

Separate per-player rankings, ranking from History, notes, event dates, ranking in the existing Rumbles CSV, and per-Rumble history of ranking changes.

### Decisions made while building

- **Ids never reused.** Next to `ranking`, the data file keeps `ranking_next_id`, so a removed entry's id is never given out again. Both keys are optional: a file without `ranking` is seeded, and `ranking_next_id` is only valid with a ranking. The data file version stays 1; a file with a ranking can't be opened by 0.1.x (it has keys they don't know).
- **Linking runs on every change.** After any change the ranking is brought in step: a link to a Rumble that no longer exists is dropped, a linked entry takes its Rumble's event and label, and an unlinked entry is linked to the finished Rumble with the same event and label (highest id if several) that no other entry has. So finishing a Rumble that is already on the list links it, and its result card shows **View ranking** straight away; renaming an unranked Rumble onto an unplayed entry links it too.
- **Renaming a ranked Rumble onto another entry** (same event and label as another entry) is refused with a message, rather than merging the two entries.
- **Discard** only applies to Rumbles in setup, which are never ranked, so the "discard unlinks" rule is a safety net; it is tested by linking one by hand.
- **Adding with `rumble_id`** uses the Rumble's own event and label; an `event` or `label` sent with it must match (case-insensitive). A typed entry that matches a finished Rumble is linked to it.
- **Move up at the top / down at the bottom** is refused (400); the page disables those buttons.
- **A reopened (live) linked Rumble** shows "reopened, not finished yet" in its row and has blank results in the ranking CSV.
- **Ranking CSV columns:** `position, event, label, played_in_app, rumble_winner, rumble_winner_player, <player 1> points, <player 2> points, won_by`.
- **Drag and drop** (added at Eric's request after he tried 0.2.0, so it is no longer out of scope): drag a row on the Ranking tab and drop it in the gap where it belongs. A line shows the gap; the drop sends one move with the new `position`, and a drop that changes nothing sends nothing. The arrows stay. Mouse only (desktop app); not offered while a Rumble is being placed or a removal is being confirmed.
- **The JSON export** leaves out a reopened (live) Rumble's result (`rumble` is null; the link stays), like the rest of the export, which only has finished Rumbles.
- **Placing** defaults to the last position, with Top and Bottom shortcuts; a dashed row shows where the Rumble will go and the rows below show their new numbers. At Eric's request the dashed row can be dragged among the ranked rows (same drop line); the Position box and "Place at #N" follow the drag, nothing is saved until "Place at #N", and Cancel discards. The other rows can't be dragged while placing.

## Next Rumble picker (added 2026-12-28, built for 0.3.0)

Eric and Adam currently spin a wheel on another website to choose the next Rumble. This builds it into the game.

### Decisions
- **Two pickers, one switch:** a **Wheel** and a **Slot machine**, with a switch on the page (remember the last choice in the browser). Both draw from the same pool and give the same result. Spin is about 5 seconds, uniform random chosen by the server-side or JS random draw *before* the animation starts, so the animation only reveals it. No sound. With `prefers-reduced-motion` the result shows instantly with no animation.
- **Where (updated 2026-12-28):** the picker **replaces the typed event/label step on Home**. Starting a Rumble now means spinning, confirming the pick, then the usual entrants and number draw with the event and label already set. There is **no typed event form** and **no separate tab**: every Rumble they still want to watch is in the pool, and the ones not in it were already watched elsewhere. The event name is still required per Rumble (it comes from the pool entry). Pool management is a collapsible "Manage pool" list under the picker on Home (add by typing event + label, remove by hand), which is also how a missing Rumble gets started if ever needed. The ranking tab's typed entries are unchanged.
- **Pool:** a list of events (event + optional label), bundled with the app and seeded **once**, only when the data file has no `pool` key at all (an empty pool stays empty; later releases never change Eric's list). Same approach as the bundled ranking. Add by typing event + label (each pair once, case-insensitive) and remove by hand.
- **Auto-removal:** when a Rumble with the same event + label is **finished** in the app, its pool entry is removed. Matching is case-insensitive. The same happens whenever a Rumble is **ranked** (added at Eric's request), matched the same way: typed on the Ranking tab, from **Rank this Rumble**, or by automatic linking. Reopening, discarding or removing it from the ranking does not put it back (can be re-added by hand).
- **Result:** shows the pick large, with **Start this Rumble** (goes straight to the entrants and number draw with event, label and entrant count already set; the Greatest Royal Rumble uses 50, the rest the default 30) and **Spin again**. Spinning again does not remove the earlier pick from the pool. Spins are not saved, no log.
- **Empty pool:** Home says so and shows the add box, so a Rumble can still be started by adding it to the pool first.

### Bundled pool (38)
Parsed from Eric's file (`rumble.txt`). Fix "Woman's" to "Women's". Split into event + label:
- Labelled (Men's/Women's), 2018 onward: 2026 Men's and Women's, 2025 Women's, 2024 Men's, 2023 Men's, 2022 Men's, 2021 Men's and Women's, 2020 Men's and Women's, 2019 Men's and Women's, 2018 Men's and Women's (event "Royal Rumble <year>").
- No label: 1988, 1989, 1991, 1993, 1994, 1995, 1996, 1998, 2000 to 2003 and 2005 to 2015 (2004 is already ranked), each as "Royal Rumble <year>".
- **Greatest Royal Rumble:** event "Greatest Royal Rumble", no label, entrants prefill 50.
- Not included on purpose (watched elsewhere or skipped): 1999, 2016, 2017, 2022 Women's, 2023 Women's. Also already in History/Ranking and not in the pool: 1990, 1992, 1997, 2004, 2024 Women's, 2025 Men's.
- The builder must check the final count is 38 and that no pool entry duplicates a ranked or finished Rumble.
- Where the file has a year with no men/women split before 2018, label is empty. Never use "Woman's" anywhere.

### Data model
Add to the data file: `"pool": [{"id": 1, "event": "Royal Rumble 2018", "label": "Men's", "entrants": null|int}]`. `id` is a stable counter. `entrants` is only set for the Greatest Royal Rumble (50). Bundled list lives in `royalrumble/data/pool.json`.

### API
- `GET /api/pool`, `POST /api/pool` (event, optional label, optional entrants; reject duplicates), `DELETE /api/pool/{id}`, `POST /api/pool/spin` (returns a uniformly random entry or 409 when empty; does not change the pool).
- Finishing a Rumble removes the matching pool entry in the same save.
- Pool is part of the data file and `/api/export.json`. No CSV for it.

### Tests and shipping
- Tests: seeding once (no key vs empty list), duplicate rejection, spin uniformity over many draws, empty pool 409, auto-removal on finish with label and case matching, reopen/discard leave it alone, Greatest prefills 50, data file round trip and export.
- README and PLAN updated, version bump to **0.3.0**, one PR, release as the last features. Eric tests on temp data before the PR is opened.

### Out of scope
Sound, spin history, weighted odds, per-player pools, pools beyond Royal Rumbles, a drumroll style (can be added later as a third picker).

### Decisions made while building
- **The draw is made by the server** (`POST /api/pool/spin`), before the animation starts. The reply includes the pool it was drawn from, so the page animates exactly that list.
- **The wheel's pointer is on the right**, where the winning name reads level. Slices show short names ("2018 Men's"); the confirm screen shows the full event. The slot machine is one wide reel showing the full event name and its label (at Eric's request; three reels showing the same name looked odd). The winner is marked for a moment (0.9 s) after the spin, then the confirm screen shows.
- **Weight** (at Eric's request): both pickers build up speed over the first 0.75 seconds, then run down to a slow stop, rather than starting at full speed. A spin takes 7 seconds instead of 5: the last few names creep past, so the pick isn't obvious early, and the wheel sometimes stops close to an edge.
- **While spinning**, the picker switch and adding to or removing from the pool wait. Going to another tab and back doesn't disturb a spin or a pick.
- **Seeding leaves out Rumbles already finished or ranked** in that data file (case-insensitive), so nothing already watched is in the pool.
- **After starting over** from a data file that couldn't be loaded, the pool is added straight away, as it is the only way to start a Rumble.
- **`pool_next_id`** is kept next to `pool`, like `ranking_next_id`, so ids are never reused. The data file version stays 1; a file with a pool can't be opened by 0.2.x or older.
- **Ranking removes from the pool** only what a change newly ranks (an entry added or renamed, or linked to a Rumble), in the same save. So a ranked Rumble can still be added to the pool by hand to watch it again, and it stays there while the ranking is reordered. Ranking replies include the pool, so the page is up to date without a reload.
- **Entrant counts** (at Eric's request): every pool entry shows and starts with its event's own count, also when added by hand: 20 for 1988, 40 for 2011, 50 for the Greatest Royal Rumble, 30 for the rest. An entry stored with `entrants: null` gets it from the table in `game.py`. The count can still be changed in Setup, as before.
- **Removing an entry** asks first, like the ranking.
- **`last_event`** is gone from `/api/state`: it only fed the "Same as last" shortcut of the typed form.

## Spin sound (added 2026-12-28, built for 0.3.1)

Eric wants a sound when the wheel or slot machine spins. This reverses the 0.3.0 "no sound" decision for the picker only.

### Decisions
- **The file is Eric's own and is never committed or bundled.** It is Eric's own MP3, kept outside the repo, which is public. The app plays a file the user drops in a `sounds/` folder next to the data file, named `spin.mp3`. `sounds/` is git-ignored and not in PyInstaller builds or releases.
- **No file means no sound, no error.** The page asks `GET /api/spin-sound` (404 if the file is missing, otherwise streams it with `audio/mpeg`). If it is 404 the speaker button is hidden.
- **Playback:** starts when a spin starts (wheel or slot machine). A clip of about the length of the spin (7 s) lines up with it; do not stretch or cut either. **Spin again** stops the old clip and restarts from the beginning (no overlapping). With `prefers-reduced-motion` there is no spin, so no sound. Browsers block audio before the first click; the spin button click counts, so this is fine.
- **Control:** one speaker/mute toggle near the picker. The choice is remembered in the browser (localStorage), default unmuted. No volume slider.
- **Spin stops early or the tab is hidden:** pause the clip when the page is left (switching tabs or reloading) and when a new spin begins.
- **Version:** bump to **0.3.1**. README gets a short "Spin sound" section (where to put the file) and PLAN is updated.

### Tests
- `/api/spin-sound`: 404 without a file, 200 with `audio/mpeg` when `sounds/spin.mp3` exists, path cannot be changed by the client.
- The page hides the speaker button when the file is missing (UI test or static check as the repo does for other UI).
- Make sure `sounds/` is in `.gitignore` and not in the PyInstaller spec or the smoke test.

### Out of scope
Bundled sound, volume slider, sound on other screens (confetti, results), choosing a different file in the UI.

### Where the file goes (confirmed 2026-12-28)
The name is fixed: exactly `spin.mp3` (Eric chose this over "any mp3 in the folder"; a differently named file is ignored). The `sounds/` folder sits next to the data file, so the downloaded app and a source run share it: Linux `~/.local/share/royalrumble/sounds/spin.mp3` (or under `$XDG_DATA_HOME`), Windows `%APPDATA%\RoyalRumbleGame\sounds\spin.mp3`, or next to the file named by `ROYALRUMBLE_DATA_FILE`. It lives outside the app, so updates keep it. The page checks for it on load, so after adding it reload the page. The README must spell these paths out.

### Decisions made while building
- **The clip is loaded into memory when the page loads**, so it starts together with the spin. A file the browser can't play counts as no file (no button).
- **Muting only silences the clip**, so unmuting during a spin is still in step with it.
- **"Leaving the page"** means another browser tab, a minimised window, a reload or closing it; the clip then stays off for the rest of that spin. The same goes for starting the Rumble and for the app's own tabs (History, Ranking), as the mute button is only in the picker: where it can't be muted, it doesn't play. Quitting stops it.
- **An unreadable `spin.mp3`**, or a folder with that name, is a 404 like a missing one. So is one over 10 MB, which is also logged once.
- **`/api/state` says whether there is a sound** (`spin_sound`), and the page only asks for the file then, so a missing one is no error in the browser's console either.
- **Other sites can't find out about the file**: `Cross-Origin-Resource-Policy: same-origin` on both the file and the 404.
- **`packaging/build.py` stops** if an audio file, or anything named `sounds`, ends up in the built program. `.gitignore` covers the same names, in any case.

## Numbers per player and picking a Rumble (added 2026-12-30)

Two features that ship together in one release.

### Numbers per player
- **Chosen in Setup**, from 1 to 10, the same for both players. Every new Rumble starts at 5.
- **At most half the entrants**, as the two players never share a number: a 10-entrant Rumble allows 5. Changing the entrants lowers the count if it no longer fits (it isn't raised again afterwards).
- **Changing the count or the entrants deals again.** Starting the Rumble locks both.
- **The cap on eliminations of the other player's wrestlers** is the Rumble's own count.
- **Each Rumble shows its count** (Live, its final card, History and both exports). All-time totals are unchanged: they add up every Rumble the same way.
- **Saved data:** `"numbers_per_player": 8` in a Rumble, **only when it isn't 5**; a missing count means 5. Versions up to 0.3.1 refuse keys they don't know, so they still open the data file until a Rumble with another count is saved. The data file version stays 1.

### Pick from the pool
- Every row of **Manage pool** has a **Pick** button. It leads to the same confirm screen as a spin that landed on that Rumble, with **Start this Rumble** and **Spin again**.
- Picking sends and saves nothing. The entry leaves the pool when the Rumble is finished or ranked, as before.

### Decisions made while building
- **The count is a row of buttons 1 to 10**; one click deals again. Those that don't fit the entrants are disabled.
- **The API sets the count with `PATCH /api/rumbles/{id}`** (`numbers_per_player`); creating a Rumble always gives 5. A count sent together with too few entrants is refused; entrants on their own lower it.
- **A 5 typed into the data file by hand** is accepted and dropped at the next save.
- **`numbers_per_player` is the last column of the Rumbles CSV**, so the other columns stay where they were.
- **Pick waits while a spin is going on**, like adding and removing, and the page scrolls up to the pick.
- **Bundled Rumbles are still recognised by their dealt numbers and entrants**, unchanged.
