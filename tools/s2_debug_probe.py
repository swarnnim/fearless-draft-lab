"""S2 debugger-session probe (2026-12-07).

Plays two scripted games, then inspects the Fearless lockout entering
Game 3. Breakpoints for the session: engine.resolve_selection and
engine.pick_block_reason (line 182). Expected checkpoints:

  Game 1 resolve_selection -> blue=Alpha slot_a=Beta (holder Alpha)
  Game 2 resolve_selection -> blue=Beta  slot_a=Alpha (holder Beta)
  fearless_count_entering(3) = 20, total_unavailable_at_draft(3) = 30
  Champ006 (Game 1 pick) blocked entering Game 3  -> True
  Champ000 (Game 1 ban)  blocked entering Game 3  -> False
  pick_block_reason("Champ006", "Alpha") -> "Fearless-banned ..."
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from fearless_draft_lab.engine import SelectionMode, SeriesState  # noqa: E402

CHAMPS = [f"Champ{i:03d}" for i in range(140)]


def main() -> None:
    s = SeriesState(team_a="Alpha", team_b="Beta",
                    selection_mode=SelectionMode.FIRST_SELECTION)
    idx = 0
    for game_no, winner in [(1, "Alpha"), (2, "Beta")]:
        blue, slot_a = s.resolve_selection(("side", "blue"), ("priority", "first"))
        print(f"Game {game_no}: blue={blue} slot_a={slot_a} holder={s.priority_holder}")
        s.start_game(("side", "blue"), ("priority", "first"))
        game = s.current_game
        while not game.draft_complete:
            s.apply_action(CHAMPS[idx])
            idx += 1
        s.complete_game(winner)
        print(f"Game {game_no} done: winner={winner} "
              f"fearless_entering_next={s.fearless_count_entering(game_no + 1)} "
              f"total_unavailable_next={s.total_unavailable_at_draft(game_no + 1)}")

    print("score:", s.score)
    print("Champ006 (G1 pick) blocked:", s.fearless_blocked_for("Champ006", "Alpha"))
    print("Champ000 (G1 ban) blocked:", s.fearless_blocked_for("Champ000", "Alpha"))
    s.start_game(("side", "blue"), ("priority", "first"))
    print("pick_block_reason Champ006/Alpha:",
          s.pick_block_reason("Champ006", "Alpha"))
    print("is_pickable Champ006/Alpha:", s.is_pickable("Champ006", "Alpha"))


if __name__ == "__main__":
    main()
