#!/usr/bin/env python3
"""Basketball - Dartmouth College Basketball.

Modern Python port of the 1971 Creative Computing BASIC program
``basketball.bas`` (attributed to Charles R. Bacheller, Dartmouth College),
preserved at:

    https://github.com/GReaperEx/bcg/blob/master/basketball.bas

The game logic, probability tables, and quirky play-call sequences are
faithfully reproduced from the original BASIC source. Everything else has
been rewritten from scratch with type hints, dataclasses, structured
control flow, input validation, end-of-game box-score statistics, optional
ANSI color, deterministic RNG seeding, and a non-interactive auto-play
mode useful for testing and demos.

Run ``python basketball.py --help`` for command-line options.
"""

from __future__ import annotations

import argparse
import dataclasses
import enum
import os
import random
import sys
import textwrap
from collections import Counter
from typing import Callable, Iterable

# ---------------------------------------------------------------------------
# Domain model
# ---------------------------------------------------------------------------


class Team(enum.IntEnum):
    """Identifies the two teams.

    The integer values match the ``S(0)`` / ``S(1)`` array indices used in
    the original BASIC source so that score bookkeeping reads identically.
    """

    OPPONENT = 0
    DARTMOUTH = 1

    @property
    def other(self) -> "Team":
        return Team.DARTMOUTH if self is Team.OPPONENT else Team.OPPONENT


class Shot(enum.Enum):
    """Player-callable shot types."""

    LONG_JUMP = (1, "Long (30 ft.) jump shot")
    SHORT_JUMP = (2, "Short (15 ft.) jump shot")
    LAY_UP = (3, "Lay up")
    SET_SHOT = (4, "Set shot")

    def __new__(cls, code: int, label: str) -> "Shot":
        obj = object.__new__(cls)
        obj._value_ = code
        obj.label = label  # type: ignore[attr-defined]
        return obj

    @property
    def is_jump(self) -> bool:
        return self in (Shot.LONG_JUMP, Shot.SHORT_JUMP)


class Defense(enum.Enum):
    """Defensive alignments.

    The numeric value is the ``D`` parameter that scales every shot
    probability formula in the original BASIC source. Smaller numbers
    represent more aggressive defenses (which depress shooting percentages
    for *both* teams).
    """

    PRESS = (6.0, "Press")
    MAN_TO_MAN = (6.5, "Man-to-man")
    ZONE = (7.0, "Zone")
    NONE = (7.5, "None")

    def __new__(cls, value: float, label: str) -> "Defense":
        obj = object.__new__(cls)
        obj._value_ = value
        obj.label = label  # type: ignore[attr-defined]
        return obj

    @classmethod
    def from_value(cls, raw: float) -> "Defense | None":
        for d in cls:
            if d.value == raw:
                return d
        return None


@dataclasses.dataclass
class TeamStats:
    """Box-score-style statistics tracked per team."""

    attempts: Counter = dataclasses.field(default_factory=Counter)
    makes: Counter = dataclasses.field(default_factory=Counter)
    rebounds: int = 0
    turnovers: int = 0
    steals: int = 0
    blocks: int = 0
    fouls_drawn: int = 0
    free_throws_attempted: int = 0
    free_throws_made: int = 0

    def attempt(self, label: str) -> None:
        self.attempts[label] += 1

    def make(self, label: str) -> None:
        self.makes[label] += 1

    @property
    def field_goal_attempts(self) -> int:
        return sum(self.attempts.values())

    @property
    def field_goals_made(self) -> int:
        return sum(self.makes.values())

    @property
    def fg_pct(self) -> float:
        att = self.field_goal_attempts
        return 100.0 * self.field_goals_made / att if att else 0.0

    @property
    def ft_pct(self) -> float:
        att = self.free_throws_attempted
        return 100.0 * self.free_throws_made / att if att else 0.0


@dataclasses.dataclass
class GameState:
    """Mutable per-game state."""

    opponent_name: str
    defense: Defense
    rng: random.Random
    io: "GameIO"
    score: dict[Team, int] = dataclasses.field(
        default_factory=lambda: {Team.DARTMOUTH: 0, Team.OPPONENT: 0}
    )
    time: int = 0
    in_overtime: bool = False
    halftime_done: bool = False
    two_minute_warning_done: bool = False
    stats: dict[Team, TeamStats] = dataclasses.field(
        default_factory=lambda: {
            Team.DARTMOUTH: TeamStats(),
            Team.OPPONENT: TeamStats(),
        }
    )

    @property
    def d(self) -> float:
        """Defense parameter as used by the original probability formulas."""
        return self.defense.value

    def add_points(self, team: Team, pts: int) -> None:
        self.score[team] += pts

    def name(self, team: Team) -> str:
        return "Dartmouth" if team is Team.DARTMOUTH else self.opponent_name


# ---------------------------------------------------------------------------
# Game-flow control via exceptions (replaces the original GOTO spaghetti)
# ---------------------------------------------------------------------------


class PossessionChange(Exception):
    """Raised to hand the ball to the other team for the next possession."""

    def __init__(self, next_team: Team):
        self.next_team = next_team


class HalfEnded(Exception):
    """Raised at T==50 to break out into the halftime banner."""


class GameOver(Exception):
    """Raised when regulation/overtime ends with a winner."""


# ---------------------------------------------------------------------------
# I/O abstraction: lets us drive the game from prompts, scripts, or tests
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class GameIO:
    """Abstracts user input + output so the game is testable and scriptable."""

    input_fn: Callable[[str], str] = input
    output_fn: Callable[[str], None] = print
    use_color: bool = False

    # ANSI helpers --------------------------------------------------------
    def _wrap(self, code: str, text: str) -> str:
        if not self.use_color:
            return text
        return f"\033[{code}m{text}\033[0m"

    def bold(self, text: str) -> str:
        return self._wrap("1", text)

    def cyan(self, text: str) -> str:
        return self._wrap("36", text)

    def yellow(self, text: str) -> str:
        return self._wrap("33", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def red(self, text: str) -> str:
        return self._wrap("31", text)

    # Output --------------------------------------------------------------
    def say(self, text: str = "") -> None:
        self.output_fn(text)

    def banner(self, text: str) -> None:
        line = "*" * (len(text) + 8)
        self.say()
        self.say(self.bold(self.yellow(line)))
        self.say(self.bold(self.yellow(f"*** {text} ***")))
        self.say(self.bold(self.yellow(line)))
        self.say()

    # Input ---------------------------------------------------------------
    def ask_float(self, prompt: str) -> float:
        while True:
            raw = self.input_fn(f"{prompt}? ").strip()
            try:
                return float(raw)
            except ValueError:
                self.say("Please enter a number.")

    def ask_text(self, prompt: str) -> str:
        while True:
            raw = self.input_fn(f"{prompt}? ").strip()
            if raw:
                return raw
            self.say("Please enter a name.")


# ---------------------------------------------------------------------------
# Helpers shared by every play
# ---------------------------------------------------------------------------


REGULATION_END = 100
HALFTIME_TICK = 50
TWO_MINUTE_TICK = 92
OVERTIME_START_TICK = 93


def _tick(state: GameState) -> None:
    """Advance the game clock by one play and fire half/2-minute events."""
    state.time += 1
    if state.time == HALFTIME_TICK and not state.halftime_done:
        state.halftime_done = True
        raise HalfEnded
    if state.time == TWO_MINUTE_TICK and not state.two_minute_warning_done:
        state.two_minute_warning_done = True
        state.io.say()
        state.io.say(state.io.yellow("   *** Two minutes left in the game ***"))
        state.io.say()


def _add_basket(state: GameState, team: Team, shot_label: str) -> None:
    """Score a made field goal and print the running score."""
    state.add_points(team, 2)
    state.stats[team].make(shot_label)
    _print_score(state)


def _print_score(state: GameState) -> None:
    d = state.score[Team.DARTMOUTH]
    o = state.score[Team.OPPONENT]
    state.io.say(f"Score: Dartmouth {d}  {state.opponent_name} {o}")


def _shoot_free_throws(state: GameState, fouled: Team) -> None:
    """Two free throws using the original 49 / 26 / 25 distribution."""
    state.stats[fouled].fouls_drawn += 1
    state.stats[fouled].free_throws_attempted += 2
    r = state.rng.random()
    if r <= 0.49:
        state.io.say("Shooter makes both shots.")
        state.add_points(fouled, 2)
        state.stats[fouled].free_throws_made += 2
    elif r <= 0.75:
        state.io.say("Shooter makes one shot and misses one.")
        state.add_points(fouled, 1)
        state.stats[fouled].free_throws_made += 1
    else:
        state.io.say("Both shots missed.")
    _print_score(state)


# ---------------------------------------------------------------------------
# Dartmouth offense
# ---------------------------------------------------------------------------


def _prompt_shot(state: GameState) -> int:
    """Ask for a shot call. Returns 0..4 (0 = change defense)."""
    while True:
        raw = state.io.ask_float("Your shot")
        if raw != int(raw) or raw < 0 or raw > 4:
            state.io.say("Incorrect answer. Retype it.")
            continue
        return int(raw)


def _change_defense(state: GameState) -> None:
    while True:
        raw = state.io.ask_float("Your new defensive alignment is")
        if raw < 6 or raw > 7.5:
            continue
        d = Defense.from_value(raw)
        if d is None:
            continue
        state.defense = d
        state.io.say(f"Defense set to {d.label}.")
        return


def _dartmouth_jump_shot(state: GameState, shot: Shot) -> None:
    """Original lines 1040..1280."""
    rng = state.rng
    label = shot.label
    state.stats[Team.DARTMOUTH].attempt(label)
    _tick(state)
    state.io.say(f"{label}.")

    d = state.d
    # 1060 — make?
    if rng.random() <= 0.341 * d / 8:
        state.io.say(state.io.green("Shot is good."))
        _add_basket(state, Team.DARTMOUTH, label)
        raise PossessionChange(Team.OPPONENT)

    # 1090 — off target?
    if rng.random() <= 0.682 * d / 8:
        state.io.say("Shot is off target.")
        if d / 6 * rng.random() > 0.45:
            state.io.say(f"Rebound to {state.opponent_name}.")
            state.stats[Team.OPPONENT].rebounds += 1
            raise PossessionChange(Team.OPPONENT)

        state.io.say("Dartmouth controls the rebound.")
        state.stats[Team.DARTMOUTH].rebounds += 1
        # 1145 — 60% put back, 40% reset / press steal check
        if rng.random() <= 0.4:
            # NOTE: The original BASIC routes the put-back through the
            # lay-up/set-shot subroutine at line 1300 even after a missed
            # *jump* shot. We faithfully replicate that quirk by attempting
            # a lay-up/set-shot follow with the same Z value.
            _dartmouth_layup_or_set(state, shot if not shot.is_jump else Shot.LAY_UP)
            return
        if state.defense is Defense.PRESS:
            _press_steal_check(state)
            return
        state.io.say("Ball passed back to you.")
        return  # caller will re-prompt

    # 1200 — blocked?
    if rng.random() <= 0.782 * d / 8:
        if rng.random() <= 0.5:
            state.io.say("Shot is blocked. Ball controlled by Dartmouth.")
            state.stats[Team.OPPONENT].blocks += 1
            return  # re-prompt
        state.io.say(f"Shot is blocked. Ball controlled by {state.opponent_name}.")
        state.stats[Team.OPPONENT].blocks += 1
        raise PossessionChange(Team.OPPONENT)

    # 1250 — fouled or charging?
    if rng.random() <= 0.843 * d / 8:
        state.io.say("Shooter is fouled. Two shots.")
        _shoot_free_throws(state, Team.DARTMOUTH)
        raise PossessionChange(Team.OPPONENT)

    state.io.say("Charging foul. Dartmouth loses ball.")
    state.stats[Team.DARTMOUTH].turnovers += 1
    raise PossessionChange(Team.OPPONENT)


def _press_steal_check(state: GameState) -> None:
    """Original line 5100: under press, sometimes the pass back is stolen."""
    if state.rng.random() > 0.6:
        state.io.say(
            f"Pass stolen by {state.opponent_name}; easy lay up."
        )
        state.stats[Team.OPPONENT].steals += 1
        state.stats[Team.DARTMOUTH].turnovers += 1
        _add_basket(state, Team.OPPONENT, "Easy lay up (steal)")
        return  # re-prompt
    state.io.say("Ball passed back to you.")
    return


def _dartmouth_layup_or_set(state: GameState, shot: Shot) -> None:
    """Original lines 1300..1640 / 1700-1710."""
    rng = state.rng
    label = shot.label
    state.stats[Team.DARTMOUTH].attempt(label)
    _tick(state)
    state.io.say(f"{label}.")

    d = state.d
    if 7 / d * rng.random() <= 0.4:
        state.io.say(state.io.green("Shot is good. Two points."))
        _add_basket(state, Team.DARTMOUTH, label)
        raise PossessionChange(Team.OPPONENT)

    if 7 / d * rng.random() <= 0.7:
        state.io.say("Shot is off the rim.")
        if rng.random() <= 2 / 3:
            state.io.say(f"{state.opponent_name} controls the rebound.")
            state.stats[Team.OPPONENT].rebounds += 1
            raise PossessionChange(Team.OPPONENT)
        state.io.say("Dartmouth controls the rebound.")
        state.stats[Team.DARTMOUTH].rebounds += 1
        if rng.random() <= 0.4:
            _dartmouth_layup_or_set(state, shot)
            return
        state.io.say("Ball passed back to you.")
        return

    if 7 / d * rng.random() <= 0.875:
        state.io.say("Shooter fouled. Two shots.")
        _shoot_free_throws(state, Team.DARTMOUTH)
        raise PossessionChange(Team.OPPONENT)

    if 7 / d * rng.random() <= 0.925:
        state.io.say(f"Shot blocked. {state.opponent_name}'s ball.")
        state.stats[Team.OPPONENT].blocks += 1
        raise PossessionChange(Team.OPPONENT)

    state.io.say("Charging foul. Dartmouth loses the ball.")
    state.stats[Team.DARTMOUTH].turnovers += 1
    raise PossessionChange(Team.OPPONENT)


def dartmouth_possession(state: GameState) -> None:
    """One Dartmouth possession; loops on rebounds/blocks where appropriate."""
    while True:
        z = _prompt_shot(state)
        if z == 0:
            _change_defense(state)
            continue

        # Match the original line 460/480 end-of-regulation gate:
        # only ~half the possessions actually check the clock.
        if state.rng.random() >= 0.5 and state.time >= REGULATION_END:
            _check_end_of_regulation(state)

        shot = Shot(z)
        if shot.is_jump:
            _dartmouth_jump_shot(state, shot)
        else:
            _dartmouth_layup_or_set(state, shot)
        # If we get here, the possession continued (e.g. ball passed back).


# ---------------------------------------------------------------------------
# Opponent offense
# ---------------------------------------------------------------------------


def _opp_offensive_rebound_followup(state: GameState, z1: float) -> None:
    """Replicates the BASIC GOTO 3160/3165/3175 chain after an opp rebound.

    Under the press, Dartmouth steals 25 % of the time. Otherwise, half the
    time the opponent re-attacks immediately reusing the original ``Z1``
    (which means a put-back of the same kind of shot, with NO clock tick),
    and half the time it's a "pass back to the guard" → fresh possession
    (which DOES tick the clock, mirroring ``GOTO 3000``).
    """
    rng = state.rng
    if state.defense is Defense.PRESS:
        if rng.random() > 0.75:
            state.io.say("Ball stolen. Easy lay up for Dartmouth.")
            state.stats[Team.DARTMOUTH].steals += 1
            state.stats[Team.OPPONENT].turnovers += 1
            _add_basket(state, Team.DARTMOUTH, "Easy lay up (steal)")
            raise PossessionChange(Team.OPPONENT)
    if rng.random() > 0.5:
        # Put-back attempt — same Z1, no tick (BASIC: GOTO 3500).
        _execute_opp_shot(state, z1)
        return
    state.io.say(f"Pass back to {state.opponent_name} guard.")
    opponent_possession(state, fresh=True)


def _opponent_jump_shot(state: GameState, z1: float) -> None:
    """Original lines 3040..3320."""
    rng = state.rng
    label = "Jump shot"
    state.stats[Team.OPPONENT].attempt(label)
    state.io.say(f"{state.opponent_name} jump shot.")

    d = state.d
    if 8 / d * rng.random() <= 0.35:
        state.io.say(state.io.red("Shot is good."))
        _add_basket(state, Team.OPPONENT, label)
        raise PossessionChange(Team.DARTMOUTH)

    if 8 / d * rng.random() <= 0.75:
        state.io.say("Shot is off rim.")
        if d / 6 * rng.random() <= 0.5:
            state.io.say("Dartmouth controls the rebound.")
            state.stats[Team.DARTMOUTH].rebounds += 1
            raise PossessionChange(Team.DARTMOUTH)
        state.io.say(f"{state.opponent_name} controls the rebound.")
        state.stats[Team.OPPONENT].rebounds += 1
        _opp_offensive_rebound_followup(state, z1)
        return

    if 8 / d * rng.random() <= 0.9:
        state.io.say("Player fouled. Two shots.")
        _shoot_free_throws(state, Team.OPPONENT)
        raise PossessionChange(Team.DARTMOUTH)

    state.io.say("Offensive foul. Dartmouth's ball.")
    state.stats[Team.OPPONENT].turnovers += 1
    raise PossessionChange(Team.DARTMOUTH)


def _opponent_inside_shot(state: GameState, z1: float, *, set_shot: bool) -> None:
    """Original lines 3500..3810."""
    rng = state.rng
    label = "Set shot" if set_shot else "Lay up"
    state.stats[Team.OPPONENT].attempt(label)
    state.io.say(f"{state.opponent_name} {label.lower()}.")

    d = state.d
    if 7 / d * rng.random() <= 0.413:
        state.io.say(state.io.red("Shot is good."))
        _add_basket(state, Team.OPPONENT, label)
        raise PossessionChange(Team.DARTMOUTH)

    state.io.say("Shot is missed.")
    # Original GOTO 3110: same off-rim rebound logic as the jump shot.
    if d / 6 * rng.random() <= 0.5:
        state.io.say("Dartmouth controls the rebound.")
        state.stats[Team.DARTMOUTH].rebounds += 1
        raise PossessionChange(Team.DARTMOUTH)
    state.io.say(f"{state.opponent_name} controls the rebound.")
    state.stats[Team.OPPONENT].rebounds += 1
    _opp_offensive_rebound_followup(state, z1)


def _execute_opp_shot(state: GameState, z1: float) -> None:
    """Dispatches to the right opponent shot routine using the BASIC's Z1."""
    if z1 <= 2:
        _opponent_jump_shot(state, z1)
    elif z1 <= 3:
        _opponent_inside_shot(state, z1, set_shot=False)
    else:
        _opponent_inside_shot(state, z1, set_shot=True)


def opponent_possession(state: GameState, *, fresh: bool = True) -> None:
    """One opponent possession (line 3000 in the original).

    ``fresh=True`` ticks the clock to start a brand-new possession;
    ``fresh=False`` is reserved for the put-back chain which reuses the
    previous tick (mirroring the original GOTO 3500 fallthrough).
    """
    if fresh:
        _tick(state)
    state.io.say()
    z1 = 10 / 4 * state.rng.random() + 1  # 1.0 .. 3.5
    _execute_opp_shot(state, z1)


# ---------------------------------------------------------------------------
# End-of-period bookkeeping
# ---------------------------------------------------------------------------


def _check_end_of_regulation(state: GameState) -> None:
    if state.score[Team.DARTMOUTH] != state.score[Team.OPPONENT]:
        raise GameOver

    state.io.banner("End of second half")
    state.io.say("Score at end of regulation time:")
    state.io.say(
        f"        Dartmouth: {state.score[Team.DARTMOUTH]}   "
        f"{state.opponent_name}: {state.score[Team.OPPONENT]}"
    )
    state.io.say()
    state.io.say(state.io.bold("Begin two minute overtime period."))
    state.in_overtime = True
    state.time = OVERTIME_START_TICK
    state.two_minute_warning_done = True  # avoid re-firing during OT


# ---------------------------------------------------------------------------
# Top-level game driver
# ---------------------------------------------------------------------------


INTRO = """\
This is Dartmouth College Basketball. You will be Dartmouth captain and
playmaker. Call shots as follows:
    1. Long (30 ft.) jump shot
    2. Short (15 ft.) jump shot
    3. Lay up
    4. Set shot

Both teams will use the same defense. Call defense as follows:
    6.   Press
    6.5  Man-to-man
    7.   Zone
    7.5  None

To change defense, just type 0 as your next shot.
"""


def _print_intro(io: GameIO) -> None:
    io.say()
    io.say(io.bold("                              BASKETBALL"))
    io.say("              Creative Computing  Morristown, New Jersey")
    io.say()
    io.say()
    io.say(INTRO)


def _ask_starting_defense(io: GameIO) -> Defense:
    while True:
        raw = io.ask_float("Your starting defense will be")
        d = Defense.from_value(raw)
        if d is not None:
            return d
        io.say("Defense must be one of: 6, 6.5, 7, 7.5.")


def _center_jump(state: GameState) -> Team:
    state.io.say()
    state.io.say(state.io.cyan("Center jump."))
    if state.rng.random() > 3 / 5:
        state.io.say("Dartmouth controls the tap.")
        return Team.DARTMOUTH
    state.io.say(f"{state.opponent_name} controls the tap.")
    return Team.OPPONENT


def _print_box_score(state: GameState) -> None:
    io = state.io
    io.say()
    io.say(io.bold("================ Box Score ================"))
    for team in (Team.DARTMOUTH, Team.OPPONENT):
        s = state.stats[team]
        io.say()
        io.say(io.bold(f"  {state.name(team)}: {state.score[team]} pts"))
        io.say(
            f"    FG: {s.field_goals_made}/{s.field_goal_attempts}"
            f" ({s.fg_pct:5.1f}%)   "
            f"FT: {s.free_throws_made}/{s.free_throws_attempted}"
            f" ({s.ft_pct:5.1f}%)"
        )
        io.say(
            f"    Rebounds: {s.rebounds}   Steals: {s.steals}   "
            f"Blocks: {s.blocks}   Turnovers: {s.turnovers}   "
            f"Fouls drawn: {s.fouls_drawn}"
        )
        if s.attempts:
            io.say("    Shot chart:")
            for label, att in s.attempts.most_common():
                made = s.makes.get(label, 0)
                pct = 100.0 * made / att if att else 0.0
                io.say(f"      {label:30s}  {made:>2}/{att:<2}  ({pct:4.1f}%)")
    io.say()


def play_game(state: GameState) -> None:
    """Run a full game on the given state. Returns when the game ends."""
    next_team: Team = _center_jump(state)
    try:
        while True:
            try:
                if next_team is Team.DARTMOUTH:
                    state.io.say()
                    dartmouth_possession(state)
                else:
                    opponent_possession(state)
            except PossessionChange as change:
                next_team = change.next_team
            except HalfEnded:
                state.io.banner("End of first half")
                state.io.say(
                    f"Score: Dartmouth: {state.score[Team.DARTMOUTH]}   "
                    f"{state.opponent_name}: {state.score[Team.OPPONENT]}"
                )
                state.io.say()
                next_team = _center_jump(state)
    except GameOver:
        pass

    state.io.banner("End of game")
    d = state.score[Team.DARTMOUTH]
    o = state.score[Team.OPPONENT]
    state.io.say(
        f"Final score: Dartmouth: {d}   {state.opponent_name}: {o}"
    )
    if d > o:
        state.io.say(state.io.green(state.io.bold("Dartmouth wins!")))
    elif o > d:
        state.io.say(
            state.io.red(state.io.bold(f"{state.opponent_name} wins!"))
        )
    else:
        state.io.say(state.io.yellow("Tied at the buzzer."))
    _print_box_score(state)


# ---------------------------------------------------------------------------
# Auto-play (for demo / smoke testing)
# ---------------------------------------------------------------------------


def make_auto_io(rng: random.Random, *, output_fn=print, use_color: bool = False) -> GameIO:
    """Return a :class:`GameIO` that picks plausible random inputs."""

    def auto_input(prompt: str) -> str:
        p = prompt.lower()
        if "opponent" in p:
            return rng.choice(
                ["Harvard", "Yale", "Princeton", "Cornell", "Penn", "Brown", "Columbia"]
            )
        if "starting defense" in p or "defensive" in p:
            return rng.choice(["6", "6.5", "7", "7.5"])
        if "your shot" in p:
            return str(rng.choice([1, 2, 3, 4]))
        return "1"

    return GameIO(input_fn=auto_input, output_fn=output_fn, use_color=use_color)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="basketball",
        description="Dartmouth College Basketball (1971) — modern Python port.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(
            """\
            Examples:
              python basketball.py                  # play interactively
              python basketball.py --auto --seed 7  # watch a deterministic demo
            """
        ),
    )
    p.add_argument("--seed", type=int, default=None, help="Seed the RNG for reproducible games.")
    p.add_argument(
        "--auto",
        action="store_true",
        help="Auto-play: random shots/defense and a random opponent name.",
    )
    p.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default="auto",
        help="When to emit ANSI color (default: auto).",
    )
    return p


def _resolve_color(choice: str) -> bool:
    if choice == "always":
        return True
    if choice == "never":
        return False
    return sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def main(argv: Iterable[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(list(argv) if argv is not None else None)
    use_color = _resolve_color(args.color)
    rng = random.Random(args.seed)

    if args.auto:
        io = make_auto_io(rng, use_color=use_color)
    else:
        io = GameIO(use_color=use_color)

    _print_intro(io)
    defense = _ask_starting_defense(io)
    opponent = io.ask_text("Choose your opponent")
    state = GameState(opponent_name=opponent, defense=defense, rng=rng, io=io)
    try:
        play_game(state)
    except (KeyboardInterrupt, EOFError):
        io.say()
        io.say("Game aborted.")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
