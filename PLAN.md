# Royal Rumble Game: plan

Status: plan agreed with Eric on 2026-12-21. Written by the Planner bot. Updated the same day with Eric's requirement of a required event name per Rumble (see "Event name").

## What it is

Two players watch a Royal Rumble together. For each Rumble, the app deals each player 5 random, different entry numbers. While watching, they type in the wrestler behind each number and tap counters as things happen. The app does all the scoring and keeps a history of every Rumble plus all-time totals.

## Decisions

| Topic | Decision |
| --- | --- |
| Players | Exactly two. Names set once (stored), reused each Rumble. |
| Event name | Required for every Rumble: the Royal Rumble event being watched, e.g. "Royal Rumble 1997". Entered when creating the Rumble, editable afterward (even once finished). History and stats are organized by it. Cleaned like other names (trimmed, NFC, at most 60 characters, no control or invisible characters). |
| Entrants per Rumble | Configurable when creating a Rumble, default 30 (20, 40, 50 or any whole number from 10 to 60; 50 is for the Greatest Royal Rumble). Men's and women's Rumbles are simply separate Rumbles; an optional label (e.g. "Men's") is stored with each. |
| Dealing numbers | 5 unique numbers per player, drawn from 1..N with no overlap between players. Numbers can be re-dealt until the Rumble is started. |
| Unassigned numbers | Not tracked at all. The app only tracks the 10 wrestlers the players own. |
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

1. **Home**: start a new Rumble (event name, required; entrant count; optional label), continue the live one, link to history. First run asks for the two player names.
2. **Setup**: shows each player's 5 dealt numbers, with a "Re-deal" button. "Start Rumble" locks the numbers.
3. **Live**: shows the event name (editable) and label, then two player panels side by side with a running total each. Each wrestler card shows its number, name field, non-roster checkbox, the two plus buttons with minus buttons and counts, final-four and winner checkboxes, and its points. Layout is designed for a desktop browser window; large, easy-to-click buttons.
4. **History**: all-time totals, then past Rumbles grouped by event name, which is the main identifier: each event shows each player's score for that event, and each of its Rumbles (by label) with its scores; open one to see its final card (read-only unless "reopen" is pressed). The event name and label can be corrected there.

## API (FastAPI)

- `GET /api/state`: players, current Rumble, history summary.
- `POST /api/players`: set the two player names.
- `POST /api/rumbles`: create (event, required; entrants; label), dealing numbers.
- `PATCH /api/rumbles/{id}`: change event or label (any time) or entrants (setup only).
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
