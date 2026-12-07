# S3 — PyCharm inspections, 2026-12-07

Run: PyCharm 2025.3 headless inspections (`inspect.sh`, Project Default
profile, committed at `.idea/inspectionProfiles/Project_Default.xml`) over
the whole project. Raw XML results were reviewed finding by finding;
genuine code findings were fixed, style noise was recorded, not churned.

## Findings by inspection (project-wide)

| Inspection | Count | Disposition |
|---|---|---|
| SpellChecking | 2,321 | Noise — domain terms (champion names, LoL vocabulary) in docs/data; not churned |
| PyTypeHints | 35 | Reviewed — style-level suggestions |
| PyInterpreter | 25 | Batch-mode artifact — project SDK is Python 3.12 (`.idea/misc.xml`); the GUI session shows it configured |
| PyShadowingNames | 19 | Reviewed — intentional local shadowing in tests/tools |
| PyPep8Naming | 17 | Reviewed — established naming kept |
| Grazie (style+grammar) | 26 | Prose suggestions in docs; not churned |
| DuplicatedCode | 7 | Reviewed — test-fixture repetition, acceptable |
| PyClassHasNoInit | 6 | Not applicable — all six are `@dataclass` classes (engine ×3, planner ×2, champions ×1) |
| PyUnusedLocal | 4 | **Fixed 1 genuine** (see below); 2 in tools/smoke_interactive.py reviewed, 1 parameter fixed |
| PyRedundantParentheses | 4 | **Fixed** |
| PyMethodMayBeStatic | 4 | **Fixed 2 in src/**; 2 test helpers left (unittest style) |
| PyUnusedImports | 2 | **Fixed** |
| PyInconsistentReturns | 1 | tools/smoke_interactive.py — reviewed, script-only path |

## Fixes applied (suite stayed green: 101 tests OK)

1. `cli.py` — removed unused imports `FearlessMode`, `SelectionMode`.
2. `backtest.py` — removed dead local `t1` (superseded by `g4_blue`); comment updated.
3. `planner.py` — `role_depths()` dropped its unused `catalog` parameter;
   callers updated (1 in src, 2 in tests).
4. `engine.py` — `fearless_count_entering` is now `@staticmethod`
   (it never used `self`); call sites unchanged.
5. `interactive.py` — `_choice_tuple` is now `@staticmethod`.
6. `tendencies.py`, `interactive.py` — redundant parentheses removed (4).

## Cross-check

`ruff` (pre-run) independently flagged the same unused imports (F401 ×2).
Remaining ruff items are style-level (import sort, implicit concatenation,
quoted annotations) and were left for a dedicated style pass rather than
mixed into this session.
