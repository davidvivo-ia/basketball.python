# Basketball

A modern Python port of **Basketball**, the 1971 Creative Computing BASIC game
attributed to Charles R. Bacheller (Dartmouth College). The original BASIC
source we ported from is preserved at:

<https://github.com/GReaperEx/bcg/blob/master/basketball.bas>

You play the captain and playmaker of Dartmouth, calling shots and the team's
defensive scheme as the clock ticks down.

## Quick start

```bash
python basketball.py                     # play interactively
python basketball.py --auto --seed 7     # watch a deterministic demo
python basketball.py --color always      # force ANSI color output
python -m pytest                         # run the test suite
```

The game has no dependencies beyond the Python 3.10+ standard library;
`pytest` is only needed to run the tests.

## How to play

Each Dartmouth possession you choose a shot:

| Code | Shot                         |
|------|------------------------------|
| 1    | Long (30 ft.) jump shot      |
| 2    | Short (15 ft.) jump shot     |
| 3    | Lay up                       |
| 4    | Set shot                     |
| 0    | Change defensive alignment   |

Both teams use the *same* defense; pick yours from:

| Value | Defense       |
|-------|---------------|
| 6     | Press         |
| 6.5   | Man-to-man    |
| 7     | Zone          |
| 7.5   | None          |

A more aggressive defense (smaller number) hurts shooting percentages for
**both** teams — pressing while you're cold can backfire spectacularly.

The game runs roughly 100 "ticks" of the clock (50 per half), with a
two-minute warning at tick 92 and a two-minute overtime period if the score
is tied at the end of regulation.

## What changed vs. the BASIC original

The numerical model (every probability constant, every clock event, the
foul-shot 49 / 26 / 25 distribution, the press steal odds, the center-jump
60/40, the BASIC quirk that turns a missed jump-shot put-back into a lay-up)
is preserved verbatim. Everything around it has been rewritten:

- **Structure** — `Team`, `Shot`, `Defense` enums, `GameState` and
  `TeamStats` dataclasses replace globals (`S(0)`, `S(1)`, `D`, `P`, `T`,
  `Z`, `Z1`, `O$`).
- **Control flow** — `GOTO` / `GOSUB` replaced with functions and three
  narrow exceptions (`PossessionChange`, `HalfEnded`, `GameOver`) so the
  flow reads top-to-bottom.
- **I/O abstraction** — a tiny `GameIO` wrapper makes the game testable and
  scriptable; the same interface drives interactive play, the auto-play
  demo, and the unit tests.
- **Input validation** — non-numeric, out-of-range, and non-integer shot
  calls get rejected with a friendly message instead of crashing.
- **Stats** — an end-of-game **box score** with FG / FT splits per team,
  shot chart, rebounds, steals, blocks, turnovers, and fouls drawn.
- **Reproducibility** — `--seed N` makes any auto-play run deterministic,
  which is what the test suite relies on.
- **Auto-play / demo mode** — `--auto` plays a full game with random shot
  calls so you can verify the game loop end-to-end without any input.
- **Optional ANSI color** — auto-detects TTY, honours `NO_COLOR`, and
  exposes `--color {auto,always,never}`.
- **Tests** — 15 pytest cases cover enums, input validation, the foul-shot
  distribution, the halftime / two-minute clock events, the center-jump
  60/40 split, an end-to-end auto-game with a balanced box score, and the
  CLI entry point.

## Layout

```
basketball.python/
├── basketball.py             # game module + CLI
├── tests/
│   └── test_basketball.py    # pytest suite
├── README.md
└── LICENSE
```

## License

The original BASIC program is in the public domain (Creative Computing,
1971). This port is released under the MIT License — see `LICENSE`.
