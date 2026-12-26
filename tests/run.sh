#!/usr/bin/env bash
# Render the template and exercise the generated build.
#
#   tests/run.sh            (needs copier, openscad, kicad-cli, make, python3, git)
#
# First runs copier-scad's own suite against this template (a project from
# this template must still behave like a copier-scad project), then the KiCad
# bridge tests. Uses the working tree of this repo (uncommitted changes
# included), but the copier-scad submodule at its committed commit.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# copier clones a local template, and with it the copier-scad submodule:
# - over git's file transport, which git blocks for submodules by default;
# - from the submodule's relative URL (../copier-scad, its sibling on GitHub),
#   which for a local clone means a directory next to this checkout that
#   needn't exist (it doesn't in CI). Use this checkout's submodule instead.
export GIT_CONFIG_COUNT=2 \
  GIT_CONFIG_KEY_0=protocol.file.allow GIT_CONFIG_VALUE_0=always \
  GIT_CONFIG_KEY_1=submodule.copier-scad.url GIT_CONFIG_VALUE_1="$repo/copier-scad"

render() { # dest [extra copier args...]
  local dest=$1; shift
  copier copy --quiet --defaults --vcs-ref=HEAD "$@" "$repo" "$dest" 2>/dev/null \
    || copier copy --quiet --defaults "$@" "$repo" "$dest"
}
fail() { echo "FAIL: $*"; exit 1; }
openscad=${OPENSCAD:-openscad}   # CI installs an AppImage and sets $OPENSCAD

echo "==== copier-scad suite"
[ -n "${SKIP_PARENT:-}" ] || TEMPLATE=$repo "$repo/copier-scad/tests/run.sh"

echo "==== kicad2scad: golden output"
(cd "$repo/tests/fixtures" && python3 -I "$repo/template/tools/kicad2scad.py" fixture.kicad_pcb "$work/fixture.scad" --stl fixture.stl)
diff -u "$repo/tests/fixtures/fixture.scad" "$work/fixture.scad" || fail "kicad2scad output changed (regenerate tests/fixtures/fixture.scad if intended)"
test "$(python3 -I "$repo/template/tools/kicad2scad.py" --origin "$repo/tests/fixtures/fixture.kicad_pcb")" = 100x130mm
# No copper on the fixture: both sides; parts on both sides: both silkscreens
test "$(python3 -I "$repo/template/tools/kicad2scad.py" --fab-layers "$repo/tests/fixtures/fixture.kicad_pcb")" = "F.Cu B.Cu F.Mask B.Mask F.Silkscreen B.Silkscreen"
test "$(python3 -I "$repo/template/tools/kicad2scad.py" --gerber-layers "$repo/tests/fixtures/fixture.kicad_pcb")" = "F.Cu B.Cu F.Mask B.Mask F.Silkscreen B.Silkscreen F.Paste B.Paste Edge.Cuts"
# The generated module and lookup work in OpenSCAD, and an unknown ref fails
cat >"$work/use-fixture.scad" <<'EOF'
include <fixture.scad>
j1 = fixture_part("J1");
assert(j1[2] == [10, 15] && j1[3] == 90 && j1[6] == 8.5);
assert(fixture_part("J2")[4] == "bottom");
assert(len(fixture_holes) == 2 && len(fixture_cutouts) == 1);
fixture_mock();
EOF
"$openscad" --backend=manifold --hardwarnings -q -o "$work/fixture-mock.stl" "$work/use-fixture.scad"
echo 'bad = fixture_part("J9");  // an assignment: a failed assert statement after geometry does not fail the export' >>"$work/use-fixture.scad"
if "$openscad" --backend=manifold --hardwarnings -q -o "$work/x.stl" "$work/use-fixture.scad" 2>/dev/null; then fail "unknown ref should fail"; fi
echo "kicad2scad OK"

echo "==== assembly sheet"
python3 -I -B "$repo/template/tools/assembly.py" "$repo/tests/fixtures/fixture.kicad_pcb" "$work/asm/fixture" >/dev/null || fail "assembly.py failed"
f=$work/asm/fixture-assembly-1.svg
test ! -e "$work/asm/fixture-assembly-2.svg" || fail "assembly: more than one page"
grep -q '1. Pin headers (bottom face)' "$f" && grep -q '2. Pin headers (top face)' "$f" && grep -q 'Checks before power' "$f" \
  || fail "assembly: fixture steps"
grep -q 'BOTTOM FACE (seen from below)' "$f" || fail "assembly: no bottom view"
test ! -e "$repo/template/tools/__pycache__" || fail "assembly.py left tools/__pycache__"
# Grouping, order, polarity and checks, on made-up parts
python3 -I -B - "$repo/template/tools" <<'PY' || fail "assembly: grouping"
import sys
sys.path.insert(0, sys.argv[1])
from assembly import checklist, group_of, refs_text
def part(ref, fp, value="", side="F", smd=False, nets=("", ""), step="", note="", dnp=False):
    pads = [{"num": str(i + 1), "smd": smd, "shape": "rect" if i == 0 else "circle", "pos": (i, 0),
             "angle": 0, "size": (1, 1), "net": n} for i, n in enumerate(nets)]
    return {"ref": ref, "value": value, "footprint": fp, "side": side, "smd": smd, "pads": pads, "height": None,
            "courtyard": ((0, 0), (2, 1)), "body": [], "hole": False, "dnp": dnp, "step": step, "note": note}
assert group_of(part("D1", "Diode_THT:D_DO-41")) == "diodes"
assert group_of(part("D2", "LED_THT:LED_D5.0mm")) == "leds"
assert group_of(part("C1", "Capacitor_THT:CP_Radial_D8.0mm")) == "electrolytics"
assert group_of(part("C2", "Capacitor_SMD:C_0805")) == "capacitors"
assert group_of(part("U1", "Package_DIP:DIP-18_W7.62mm_Socket")) == "sockets"
assert group_of(part("U2", "Package_SO:SOIC-14")) == "ics"
assert group_of(part("U3", "mylib:ESP32-C3_SuperMini")) == "modules"
assert group_of(part("J1", "Connector_PinHeader_2.54mm:PinHeader_1x02")) == "headers"
assert group_of(part("J2", "Connector_JST:JST_XH")) == "connectors"
assert refs_text(["R1", "R2", "R3", "R5", "R10", "C1"]) == "C1, R1–R3, R5, R10"
parts = [
    part("J1", "Connector_JST:JST_XH", "5V in", nets=("+5V", "GND")),
    part("R2", "Resistor_SMD:R_0805", "10k", side="B", smd=True),
    part("R1", "Resistor_THT:R_Axial", "10k", note="metal film"),
    part("D1", "Diode_THT:D_DO-41", "1N5819", nets=("+5V", "Net-(D1-A)")),
    part("U1", "mylib:ESP32-C3_SuperMini", "ESP32", nets=("+5V", "GND")),
    part("R9", "Resistor_THT:R_Axial", "1k", step="connectors"),
    part("R8", "Resistor_THT:R_Axial", "1k", dnp=True),
]
items, step_of, polar = checklist(None, parts)
titles = [t for _, t, _ in items]
assert titles[:5] == ["Resistors (SMD, bottom face)", "Resistors (top face)", "Diodes (top face)",
                      "Headers for the modules (top face)", "Connectors (top face)"], titles
text = {t: [l for l, _ in ls] for _, t, ls in items}
assert text["Resistors (top face)"] == ["R1: 10k", "R1: metal film"], text
assert "D1 1N5819: pad 1 on +5V" in text["Diodes (top face)"]
assert "R9 1k" in text["Connectors (top face)"] and "J1 5V in: pad 1 on +5V" in text["Connectors (top face)"]
assert text["Checks before power"][0].startswith("Meter, no power: no short between +5V and GND."), text
assert text["Fit after the first power-up checks"] == ["U1 ESP32: pin 1 to pad 1 (+5V)"]
assert text["Not fitted (DNP)"] == ["R8"]
assert step_of["R2"] == 1 and step_of["U1"] == 4 and "D1" in polar and "R1" not in polar
PY
echo "assembly OK"

echo "==== placement drawing"
if python3 -c 'import pcbnew' 2>/dev/null; then
  python3 -I -B "$repo/template/tools/placement.py" "$repo/tests/fixtures/fixture.kicad_pcb" "$work/place/fixture-placement.svg" >/dev/null 2>&1 \
    || fail "placement.py failed"
  # parts on both sides: a back drawing too; white background, pixel size
  for f in fixture-placement.svg fixture-placement-back.svg; do
    grep -q 'fill="#ffffff"' "$work/place/$f" || fail "$f: no background"
    grep -q 'width="800"' "$work/place/$f" || fail "$f: not 800 px wide"
  done
  # copper (tracks, vias, a filled zone, on both sides) doesn't show: same drawings
  python3 -I -B - "$repo/tests/fixtures/fixture.kicad_pcb" "$work/copper/fixture.kicad_pcb" <<'PY' >/dev/null 2>&1 || fail "placement: copper test board"
import os, sys
import pcbnew
src, dst = sys.argv[1:]
os.makedirs(os.path.dirname(dst))
b = pcbnew.LoadBoard(src)
box = b.GetBoardEdgesBoundingBox()
a, c = box.GetPosition(), box.GetEnd()
for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(a); t.SetEnd(c); t.SetLayer(layer); t.SetWidth(pcbnew.FromMM(1)); b.Add(t)
    z = pcbnew.ZONE(b)
    z.SetLayer(layer)
    o = z.Outline(); o.NewOutline()
    for x, y in ((a.x, a.y), (c.x, a.y), (c.x, c.y), (a.x, c.y)):
        o.Append(x, y)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
    b.Add(z)
v = pcbnew.PCB_VIA(b)
v.SetPosition(box.GetCenter()); v.SetWidth(pcbnew.FromMM(1)); v.SetDrill(pcbnew.FromMM(0.5)); b.Add(v)
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
assert all(z.GetFilledArea() > 0 for z in b.Zones())
pcbnew.SaveBoard(dst, b)
PY
  python3 -I -B "$repo/template/tools/placement.py" "$work/copper/fixture.kicad_pcb" "$work/copper/fixture-placement.svg" >/dev/null 2>&1 \
    || fail "placement.py failed on a board with copper"
  for f in fixture-placement.svg fixture-placement-back.svg; do
    cmp -s "$work/place/$f" "$work/copper/$f" || fail "$f: tracks or zones in the placement drawing"
  done
  echo "placement OK"
else
  echo "placement: skipped (no pcbnew module)"
fi

echo "==== single layout with starter board"
p=$work/demo-board
render "$p"
cd "$p"
git init -q
test -f pcb/demo-board.kicad_pro && test -f pcb/demo-board.kicad_dru && test -f pcb/CLAUDE.md
grep -q '@pcb/CLAUDE.md' CLAUDE.md
# The starter project loads in KiCad without errors (library warnings are fine)
kicad-cli pcb drc --severity-error --exit-code-violations -o "$work/drc.rpt" pcb/demo-board.kicad_pcb >/dev/null 2>&1 \
  || { cat "$work/drc.rpt"; fail "starter board has DRC errors"; }
kicad-cli sch erc --severity-error --exit-code-violations -o "$work/erc.rpt" pcb/demo-board.kicad_sch >/dev/null 2>&1 \
  || { cat "$work/erc.rpt"; fail "starter schematic has ERC errors"; }
list_out=$(make -s list); grep -q '^boards: *demo-board$' <<<"$list_out"
make check
make verify
test -s scad/pcb/demo-board.scad && test -s scad/pcb/demo-board.stl && test -s models/enclosure.stl
grep -q '^demo_board_holes = ' scad/pcb/demo-board.scad
git check-ignore -q scad/pcb/demo-board.stl || fail "board STL should be ignored"
! git check-ignore -q scad/pcb/demo-board.scad || fail "board .scad should be committed"

echo "== make fab: masks for the single-sided starter"
make fab >/dev/null
f=fab/demo-board/demo-board
for x in -B_Cu.pdf -B_Mask.pdf -F_Silkscreen.pdf -outline.svg .drl -drl_map.pdf -B_Cu.gbl -Edge_Cuts.gm1; do
  test -s "$f$x" || fail "make fab: missing $f$x"
done
test ! -e "$f-F_Cu.pdf" || fail "make fab: single-sided board got an F.Cu mask"
# Print sheets: PDFs with librsvg, else the SVG pages
if command -v rsvg-convert >/dev/null; then sheets="$f-transfer.pdf $f-transparency.pdf $f-steps.pdf $f-assembly.pdf"; else sheets="$f-transfer-1.svg $f-transparency-1.svg $f-steps-1.svg $f-assembly-1.svg"; fi
for x in $sheets; do test -s "$x" || fail "make fab: missing $x"; done
make fab RSVG_CONVERT=no-such-rsvg-convert >/dev/null
test ! -e tools/__pycache__ || fail "make fab left tools/__pycache__"
test -s "$f-transfer-1.svg" && test -s "$f-transparency-1.svg" || fail "make fab: no SVG sheets without rsvg-convert"
grep -q 'COPPER (bottom face)' "$f-transfer-1.svg" && grep -q 'CUT TEMPLATE' "$f-transfer-1.svg" || fail "transfer sheet: missing pieces"
grep -q 'SOLDER MASK (bottom face) 2/2' "$f-transparency-1.svg" && grep -q '3.20 mm  x 4  (mounting)' "$f-transparency-1.svg" || fail "transparency sheet: missing pieces"
! grep -q 'top face' "$f-transparency-1.svg" || fail "single-sided board got a top mask"
grep -q 'demo-board: ASSEMBLY' "$f-assembly-1.svg" || fail "make fab: no assembly sheet"
grep -q 'demo-board-assembly.pdf' "$f-steps-1.svg" || fail "steps: no pointer to the assembly sheet"
grep -q 'MAKING THE BOARD' "$f-steps-1.svg" && grep -q 'Copper on the bottom face' "$f-steps-1.svg" && test ! -e "$f-steps-2.svg" || fail "steps: missing checklist"
if command -v rsvg-convert >/dev/null; then
  out=$(make print FAB_PRINT_YES=1 LP=echo FAB_PRINTER=demo FAB_PRINT_TRANSFER_OPTS='-o MediaType=THICK')
  grep -q -- '-d demo -n 1 -o media=Letter -o print-scaling=none -o MediaType=THICK fab/demo-board/demo-board-transfer.pdf' <<<"$out" || { printf '%s\n' "$out"; fail "make print: transfer"; }
  grep -q -- '-n 1 .*demo-board-transparency.pdf' <<<"$out" && grep -q 'demo-board-steps.pdf' <<<"$out" || { printf '%s\n' "$out"; fail "make print: sheets"; }
  grep -q -- 'MediaType=PLAIN fab/demo-board/demo-board-assembly.pdf' <<<"$out" || { printf '%s\n' "$out"; fail "make print: assembly"; }
  out=$(make print-transparency FAB_PRINT_YES=1 LP=echo)
  grep -q -- '-d Brother_HL-L2320D -n 1 .*MediaType=THIN -o Resolution=600dpi' <<<"$out" || { printf '%s\n' "$out"; fail "make print: Brother defaults"; }
  lp_lines=$(grep -- 'print-scaling=none' <<<"$out")
  grep -q 'transparency.pdf' <<<"$lp_lines" && ! grep -q 'transfer.pdf\|steps.pdf' <<<"$lp_lines" || { printf '%s\n' "$out"; fail "make print-transparency"; }
fi
git check-ignore -q "$f-B_Cu.pdf" || fail "fab/ should be ignored"
rm -rf fab
out=$(make assembly RSVG_CONVERT=no-such-rsvg-convert 2>&1)
test -s "$f-assembly-1.svg" && test ! -e "$f-B_Cu.pdf" || { printf '%s\n' "$out"; fail "make assembly"; }
if command -v rsvg-convert >/dev/null; then make assembly >/dev/null && test -s "$f-assembly.pdf" && test ! -e "$f-assembly-1.svg" || fail "make assembly: PDF"; fi

echo "== make gerber: fab-house zip"
make gerber >/dev/null
z=fab/demo-board-gerber.zip
test -s "$z" || fail "make gerber: missing $z"
names=$(python3 -I -m zipfile -l "$z")
for x in -B_Cu.gbl -B_Mask.gbs -F_Mask.gts -F_Silkscreen.gto -B_Paste.gbp -Edge_Cuts.gm1 -PTH.drl -NPTH.drl; do
  grep -q "demo-board$x" <<<"$names" || { printf '%s\n' "$names"; fail "make gerber: zip lacks demo-board$x"; }
done
! grep -q 'F_Cu' <<<"$names" || fail "make gerber: single-sided board got F.Cu"
! grep -q '/' <<<"$(sed 1d <<<"$names" | awk '{print $1}')" || fail "make gerber: files not at the zip root"
! grep -q '%TF\.' fab/demo-board-gerber/demo-board-B_Cu.gbl || fail "make gerber: X2 attributes in the Gerbers"
grep -q 'METRIC' fab/demo-board-gerber/demo-board-PTH.drl || fail "make gerber: drill file not in mm"
git check-ignore -q "$z" || fail "gerber zip should be ignored"
# A DRC error stops it, GERBER_DRC=0 plots anyway
cp pcb/demo-board.kicad_pcb "$work/board.bak"
python3 - pcb/demo-board.kicad_pcb <<'EOF'
import sys
p = sys.argv[1]; s = open(p).read()
i = s.rindex(")")
open(p, "w").write(s[:i] + '\t(segment (start 100 100) (end 101 100) (width 0.1) (layer "B.Cu") (net 0) (uuid "00000000-0000-0000-0000-00000000beef"))\n' + s[i:])
EOF
out=$(make gerber 2>&1) && { printf '%s\n' "$out"; fail "make gerber should stop on DRC errors"; }
grep -q 'demo-board: DRC errors' <<<"$out" || { printf '%s\n' "$out"; fail "make gerber: DRC failure not reported"; }
test ! -e "$z" || fail "make gerber: left a zip after a DRC failure"
make gerber GERBER_DRC=0 >/dev/null && test -s "$z" || fail "make gerber GERBER_DRC=0"
cp "$work/board.bak" pcb/demo-board.kicad_pcb

echo "== make docs: README images and BOM"
if python3 -c 'import pcbnew' 2>/dev/null; then
  make docs >/dev/null || fail "make docs failed"
  for x in -schematic.svg -3d.png -top.png -bottom.png -copper-bottom.svg -bom.csv -placement.svg; do
    test -s "docs/demo-board$x" || fail "make docs: missing docs/demo-board$x"
  done
  test ! -e docs/demo-board-copper-top.svg || fail "make docs: single-sided board got a top copper view"
  grep -q 'docs-background' docs/demo-board-schematic.svg || fail "make docs: schematic without a white background"
  head -1 docs/demo-board-bom.csv | grep -q '^Refs,Value,Footprint,Qty,DNP$' || fail "make docs: BOM header"
  ! grep -q '^"\?H[0-9]' docs/demo-board-bom.csv || fail "make docs: mounting holes in the BOM"
  grep -q 'docs/demo-board-3d.png' README.md || fail "README doesn't show the board"
  test ! -e tools/__pycache__ || fail "make docs left tools/__pycache__"
  echo "docs OK"
else
  echo "docs: skipped (no pcbnew module, needed for the placement drawing)"
fi

echo "== a board change rebuilds only the parts that include it"
mtimes() { stat -c '%y' scad/pcb/demo-board.scad models/enclosure.stl models/example.stl; }
before=($(mtimes | tr ' ' '_'))
sed -i 's/(at 156 104)/(at 150 104)/' pcb/demo-board.kicad_pcb
make >/dev/null
after=($(mtimes | tr ' ' '_'))
[ "${before[0]}" != "${after[0]}" ] && [ "${before[1]}" != "${after[1]}" ] || fail "enclosure not rebuilt"
[ "${before[2]}" = "${after[2]}" ] || fail "example rebuilt for no reason"
grep -q '\[50, 36, 3.2, "H2"\]' scad/pcb/demo-board.scad || fail "moved hole not in scad/pcb"

echo "== stale scad/pcb fails verify"
sed -i 's/(at 150 104)/(at 152 104)/' pcb/demo-board.kicad_pcb
cp scad/pcb/demo-board.scad "$work/stale.scad"
make >/dev/null
cp "$work/stale.scad" scad/pcb/demo-board.scad
out=$(make verify 2>&1) && fail "verify should fail on a stale scad/pcb"
printf '%s\n' "$out" | grep -q 'demo-board.scad: STALE' || { printf '%s\n' "$out"; fail "stale board not reported"; }
make verify >/dev/null
echo "verify failed as expected"

echo "== no kicad-cli: board .scad still builds"
rm scad/pcb/demo-board.*
out=$(make KICAD_CLI=no-such-kicad-cli pcb 2>&1)
test -s scad/pcb/demo-board.scad && test ! -e scad/pcb/demo-board.stl
printf '%s\n' "$out" | grep -q 'WARNING: no-such-kicad-cli not found' || fail "missing kicad-cli not reported"

echo "== options: 2 layers, no example"
p=$work/two-layer
render "$p" -d copper_layers=2
test -f "$p/pcb/two-layer.kicad_pcb" && test ! -e "$p/pcb/two-layer.kicad_dru"
p=$work/bare
render "$p" -d include_example=false -d license=none
cd "$p"
test -f pcb/CLAUDE.md && test -z "$(ls pcb/*.kicad_* 2>/dev/null)" && test ! -e scad/enclosure.scad
make check
make verify

echo "== recopy: project pcb files kept, template files restored"
p=$work/recopy
render "$p"
cd "$p"
for f in pcb/recopy.kicad_pcb pcb/recopy.kicad_pro scad/enclosure.scad; do echo "# local edit" >>"$f"; done
for f in tools/scad.d/kicad.mk tools/kicad2scad.py pcb/CLAUDE.md; do echo "# local edit" >>"$f"; done
copier recopy --quiet --defaults --overwrite --vcs-ref=HEAD 2>/dev/null
for f in pcb/recopy.kicad_pcb pcb/recopy.kicad_pro scad/enclosure.scad; do
  tail -1 "$f" | grep -q '# local edit' || fail "$f: project edit was overwritten"
done
for f in tools/scad.d/kicad.mk tools/kicad2scad.py pcb/CLAUDE.md; do
  ! tail -1 "$f" | grep -q '# local edit' || fail "$f: template file was not restored"
done

echo "==== monorepo"
m=$work/mono
render "$m" -d layout=monorepo -d license=none
cd "$m"
test -f KICAD.md && test -f OPENSCAD.md && test ! -e pcb && test ! -e scad
grep -q '@KICAD.md' CLAUDE.md
# A project with a board, and one without
mkdir -p gadget/pcb gadget/scad plain/scad
cp "$repo/tests/fixtures/fixture.kicad_pcb" gadget/pcb/
cat >gadget/scad/tray.scad <<'EOF'
include <pcb/fixture.scad>
linear_extrude(2) offset(r = 2) fixture_outline_2d();
EOF
cat >gadget/scad/assembly.scad <<'EOF'
include <pcb/fixture.scad>
fixture_model();
EOF
echo 'cube(10);' >plain/scad/cube.scad
test "$(make -s projects | tr '\n' ' ')" = "gadget plain "
make
test -s gadget/scad/pcb/fixture.scad && test -s gadget/scad/pcb/fixture.stl && test -s gadget/models/tray.stl && test -s plain/models/cube.stl
make check
make verify
list_out=$(make -s list); grep -q '^boards: *fixture$' <<<"$list_out"
echo "monorepo OK"

echo "ALL OK"
