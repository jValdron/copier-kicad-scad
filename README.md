# copier-kicad-scad

A [Copier](https://copier.readthedocs.io/) template for projects with a circuit board: the board in KiCad (`pcb/`) and the 3D-printed parts around it in OpenSCAD (`scad/` → `models/`). It extends [copier-scad](https://github.com/jValdron/copier-scad), so a project gets the same Makefile, STL verification, slicer tooling and CI, plus a **KiCad → OpenSCAD bridge**: `make` turns `pcb/<board>.kicad_pcb` into `scad/pcb/<board>.scad` (outline, thickness, mounting holes, every footprint's position and courtyard) so the enclosure follows the board.

Layouts are copier-scad's (`single`, `monorepo`); in a monorepo a project's board goes in `<project>/pcb/`.

## Use it

```sh
copier copy gh:jValdron/copier-kicad-scad my-project    # or a local checkout path
cd my-project && git init && make check
```

`copier update` from inside a project pulls later changes from this template, and through it from copier-scad.

## What a project gets

Everything a [copier-scad project gets](https://github.com/jValdron/copier-scad#what-a-project-gets), plus:

| Path | Owner | What it is |
|---|---|---|
| `tools/kicad2scad.py` | template | `.kicad_pcb` → `.scad` (python3 stdlib, no KiCad needed) |
| `tools/assembly.py` | template | The assembly sheet: the board with each part's step number, and the soldering checklist in order, with polarity and the checks before power (python3 stdlib) |
| `tools/fabsheets.py` | template | `make fab` print sheets: the home-fab layers laid out 1:1 on letter / A4 pages, and a making-it checklist (python3 stdlib) |
| `tools/scad.d/kicad.mk` | template | Bridge rules, included by `tools/scad.mk`: `make pcb`, board files before parts, `verify` also checks `scad/pcb/`, `list` shows boards, `make fab` plots etch / solder mask / silkscreen masks, outline, drill files and Gerbers into `fab/<board>/`, plus print sheets laying them out together (`tools/fabsheets.py`) and the assembly sheet (`tools/assembly.py`, also `make assembly`); `make gerber` zips fab-house Gerbers and drill files per board into `fab/<board>-gerber.zip`, after DRC; `make print` prints those with `lp`, asking before each (defaults: Brother HL-L2320D on brlaser) |
| `tools/install-kicad.sh` | template | Installs `kicad-cli` from the KiCad 10 PPA (CI) |
| `pcb/CLAUDE.md` / `KICAD.md` | template | KiCad conventions and how to use the generated board file (single / monorepo) |
| `pcb/<board>.kicad_{pro,sch,pcb,dru}` | project | Optional starter (`include_example`): 60 × 40 mm board, 4 M3 holes, home-fab design rules, single-sided DRC rule (`copper_layers`) |
| `scad/enclosure.scad`, `scad/assembly.scad` | project | Starter tray sized from the board, and an assembly with the board in it |
| `scad/pcb/<board>.scad` | generated | Committed; `make verify` fails when it is stale |
| `scad/pcb/<board>.stl` | generated | KiCad's 3D view of the board for previews (`<board>_model()`); not committed |

## How it extends copier-scad

- `copier-scad/` is a git submodule (relative URL, so it resolves to the sibling repo on GitHub and locally). Copier checks out submodules when it clones a template.
- Files reused unchanged are **symlinks** into `copier-scad/template/` (and `partials/openscad.md.jinja` into `copier-scad/partials/`). Copier follows them and copies the target. Copier takes exec bits from the git index, where a symlink has none, so symlinked scripts arrive non-executable: run them with `bash` / `python3`, as the Makefile and CI do.
- The only hooks copier-scad needs: `tools/scad.mk` includes `tools/scad.d/*.mk`, and `tests/run.sh` accepts `TEMPLATE=<path>`.
- `copier.yml` repeats copier-scad's questions (same names, so its templates render) and adds `board_name`, `copper_layers` and `fab`.

To pick up copier-scad changes: tag a release there, then `git -C copier-scad fetch --tags && git -C copier-scad checkout vX.Y.Z`, commit the submodule bump here, run the tests, and tag a release here.

## Developing the template

```sh
tests/run.sh                 # copier-scad's suite against this template, then the KiCad bridge tests
SKIP_PARENT=1 tests/run.sh   # only the KiCad tests
```

Needs copier, OpenSCAD (nightly), KiCad 10 (`kicad-cli`), make, python3 and git. The tests render the working tree but the copier-scad submodule at its committed commit. `tests/fixtures/make-boards.py` regenerates the starter board and the test fixture with KiCad's `pcbnew` module.

Tag releases (`git tag v0.1.0`) so projects can `copier update` to them.
