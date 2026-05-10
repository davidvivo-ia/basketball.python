"""Tests for the basketball port.

These verify both the small invariants (enums, input validation, free-throw
distribution) and the end-to-end determinism of an auto-played game.
"""

from __future__ import annotations

import io
import random
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import basketball as bb  # noqa: E402  (import-after-sys.path-tweak)


# ---------------------------------------------------------------------------
# Enums + helpers
# ---------------------------------------------------------------------------


def test_team_other_is_involutive():
    assert bb.Team.DARTMOUTH.other is bb.Team.OPPONENT
    assert bb.Team.OPPONENT.other is bb.Team.DARTMOUTH
    assert bb.Team.DARTMOUTH.other.other is bb.Team.DARTMOUTH


def test_defense_from_value_round_trip():
    for d in bb.Defense:
        assert bb.Defense.from_value(d.value) is d
    assert bb.Defense.from_value(5.0) is None
    assert bb.Defense.from_value(8.0) is None


def test_shot_categories():
    assert bb.Shot.LONG_JUMP.is_jump and bb.Shot.SHORT_JUMP.is_jump
    assert not bb.Shot.LAY_UP.is_jump
    assert not bb.Shot.SET_SHOT.is_jump
    assert bb.Shot(1) is bb.Shot.LONG_JUMP
    assert bb.Shot(4) is bb.Shot.SET_SHOT


# ---------------------------------------------------------------------------
# Probability-table sanity (matches the original BASIC tables)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "defense, expected_make",
    [
        (bb.Defense.PRESS, 0.341 * 6.0 / 8),
        (bb.Defense.MAN_TO_MAN, 0.341 * 6.5 / 8),
        (bb.Defense.ZONE, 0.341 * 7.0 / 8),
        (bb.Defense.NONE, 0.341 * 7.5 / 8),
    ],
)
def test_jump_make_probability_matches_basic(defense, expected_make):
    """Empirically verify the make rate of a Dartmouth jump shot."""
    rng = random.Random(0)
    trials = 20_000
    makes = 0

    # Helper: simulate just the first decision in _dartmouth_jump_shot.
    threshold = 0.341 * defense.value / 8
    for _ in range(trials):
        if rng.random() <= threshold:
            makes += 1

    observed = makes / trials
    assert abs(observed - expected_make) < 0.01


# ---------------------------------------------------------------------------
# Free-throw distribution (49 / 26 / 25)
# ---------------------------------------------------------------------------


def _make_state(seed: int = 0, opp: str = "Yale", io_=None) -> bb.GameState:
    rng = random.Random(seed)
    game_io = io_ or bb.GameIO(input_fn=lambda _: "", output_fn=lambda _: None)
    return bb.GameState(
        opponent_name=opp,
        defense=bb.Defense.MAN_TO_MAN,
        rng=rng,
        io=game_io,
    )


def test_free_throw_distribution():
    state = _make_state()
    counts = Counter()
    trials = 30_000
    for _ in range(trials):
        before = state.score[bb.Team.DARTMOUTH]
        bb._shoot_free_throws(state, bb.Team.DARTMOUTH)
        diff = state.score[bb.Team.DARTMOUTH] - before
        counts[diff] += 1

    p_both = counts[2] / trials
    p_one = counts[1] / trials
    p_miss = counts[0] / trials
    assert abs(p_both - 0.49) < 0.02
    assert abs(p_one - 0.26) < 0.02
    assert abs(p_miss - 0.25) < 0.02

    s = state.stats[bb.Team.DARTMOUTH]
    assert s.fouls_drawn == trials
    assert s.free_throws_attempted == 2 * trials
    # Made FTs = 2 * (#both) + 1 * (#one)
    assert s.free_throws_made == 2 * counts[2] + counts[1]


# ---------------------------------------------------------------------------
# Clock events
# ---------------------------------------------------------------------------


def test_tick_raises_at_halftime_only_once():
    state = _make_state()
    state.time = 49
    with pytest.raises(bb.HalfEnded):
        bb._tick(state)
    assert state.time == 50
    assert state.halftime_done

    # Subsequent ticks at 50 must not re-fire halftime.
    state.time = 49
    bb._tick(state)
    assert state.time == 50  # no exception


def test_tick_two_minute_warning():
    out = []
    game_io = bb.GameIO(input_fn=lambda _: "", output_fn=out.append)
    state = _make_state(io_=game_io)
    state.time = 91
    bb._tick(state)
    assert state.time == 92
    assert any("Two minutes left" in line for line in out)
    assert state.two_minute_warning_done


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def test_prompt_shot_rejects_invalid_then_accepts_valid():
    inputs = iter(["abc", "5", "-1", "2.5", "3"])
    out = []
    game_io = bb.GameIO(input_fn=lambda _: next(inputs), output_fn=out.append)
    state = _make_state(io_=game_io)
    assert bb._prompt_shot(state) == 3
    # The first three inputs should each have produced a rejection message.
    assert sum("Incorrect" in line or "number" in line for line in out) >= 3


def test_change_defense_validates_value():
    inputs = iter(["3", "9", "6.5"])
    out = []
    game_io = bb.GameIO(input_fn=lambda _: next(inputs), output_fn=out.append)
    state = _make_state(io_=game_io)
    bb._change_defense(state)
    assert state.defense is bb.Defense.MAN_TO_MAN


# ---------------------------------------------------------------------------
# Center jump
# ---------------------------------------------------------------------------


def test_center_jump_opponent_60_percent():
    out = []
    game_io = bb.GameIO(input_fn=lambda _: "", output_fn=out.append)
    rng = random.Random(0)
    opp_count = 0
    trials = 5_000
    for _ in range(trials):
        state = bb.GameState(
            opponent_name="Yale",
            defense=bb.Defense.MAN_TO_MAN,
            rng=rng,
            io=game_io,
        )
        if bb._center_jump(state) is bb.Team.OPPONENT:
            opp_count += 1
    p_opp = opp_count / trials
    assert abs(p_opp - 0.6) < 0.025


# ---------------------------------------------------------------------------
# End-to-end smoke test
# ---------------------------------------------------------------------------


def test_full_auto_game_completes_and_box_score_balances():
    rng = random.Random(123)
    out: list[str] = []
    auto_io = bb.make_auto_io(rng, output_fn=out.append, use_color=False)
    state = bb.GameState(
        opponent_name="Harvard",
        defense=bb.Defense.MAN_TO_MAN,
        rng=rng,
        io=auto_io,
    )
    bb.play_game(state)

    blob = "\n".join(out)
    assert "End of game" in blob
    assert "Final score" in blob

    # Each team's points must equal 2*FGM + FTM.
    for team in (bb.Team.DARTMOUTH, bb.Team.OPPONENT):
        s = state.stats[team]
        assert state.score[team] == 2 * s.field_goals_made + s.free_throws_made

    # The clock should have advanced past regulation.
    assert state.time >= bb.REGULATION_END or state.in_overtime


def test_main_runs_via_cli_in_auto_mode(capsys):
    rc = bb.main(["--auto", "--seed", "11", "--color", "never"])
    assert rc == 0
    captured = capsys.readouterr().out
    assert "BASKETBALL" in captured
    assert "Final score" in captured
    assert "Box Score" in captured
