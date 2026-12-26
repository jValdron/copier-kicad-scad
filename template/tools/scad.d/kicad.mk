# KiCad -> OpenSCAD bridge: pcb/<board>.kicad_pcb -> scad/pcb/<board>.scad
# (+ a preview STL), so the printed parts follow the board.
#
# Managed by the copier-kicad-scad template: `copier update` overwrites this file.
# tools/scad.mk includes it (after parts.mk), in each project of a monorepo too.
#
#   make pcb          regenerate scad/pcb/ from the boards
#   make verify       also fails if a committed scad/pcb/<board>.scad is stale
#   make fab          masks and fab files for making the boards, in fab/<board>/
#   make gerber       Gerbers + drill files to order the boards, fab/<board>-gerber.zip
#   make print        print the fab sheets, asking before each one (paper to load);
#                     make print-steps / -transfer / -transparency / -assembly for one
#   make assembly     the assembly sheet alone, fab/<board>/<board>-assembly.pdf
#                     (python3 and rsvg-convert only)
#   make placement    component placement drawing(s) for the assembly guide,
#                     docs/<board>-placement.svg (committed; needs KiCad's pcbnew)
#   make docs         README images and BOM per board: schematic SVG, 3D renders,
#                     copper views, BOM CSV, placement drawing (committed)
#
# scad/pcb/<board>.scad is committed: it's plain numbers, so the parts build
# without KiCad and its diff shows what moved on the board. The STL comes from
# kicad-cli (KiCad's 3D view, with whatever 3D models are installed), is used
# only by <board>_model() for previews/assemblies, and is not committed.

KICAD_CLI      ?= kicad-cli
PCB_DIR        ?= pcb
PCB_OUT        ?= $(SCAD_DIR)/pcb
# Boards to convert (default: every pcb/*.kicad_pcb)
PCB_BOARDS     ?= $(basename $(notdir $(wildcard $(PCB_DIR)/*.kicad_pcb)))
# Extra `kicad-cli pcb export stl` flags (e.g. --include-tracks --include-pads)
PCB_STL_FLAGS  ?= --subst-models
# `make fab` output, and extra flags for the copper masks (--negative for
# negative-working resist, e.g. dry film)
FAB_DIR        ?= fab
FAB_ETCH_FLAGS ?=
# Paper for the combined print sheets (letter or a4), and the SVG -> PDF
# converter for them (librsvg; without it the sheets stay SVG)
FAB_PAPER      ?= letter
# `make print`: printer, lp options for every sheet, and per sheet (paper type,
# input slot, resolution: `lpoptions -p <printer> -l` lists them). Override in
# parts.mk; for another printer set FAB_PRINTER (empty = lp's default printer)
# and the three per-sheet options.
# print-scaling=none keeps CUPS from shrinking the page to the printable area
# (prints come out ~96 % without it).
# Defaults: Brother HL-L2320D on the brlaser driver (Brother's own driver
# always shrinks the page to its margins), transfer paper and transparencies
# in the manual slot. It drops jobs it can't do without an error (nothing
# prints, the Ready light blinks, CUPS says completed): MediaType=TRANS and
# Resolution=1200x600dpi do that, so transparencies print as THIN, at 600 dpi.
FAB_PRINTER                 ?= Brother_HL-L2320D
FAB_PRINT_OPTS              ?= -o media=$(if $(filter a4,$(FAB_PAPER)),A4,Letter) -o print-scaling=none
FAB_PRINT_TRANSFER_OPTS     ?= -o InputSlot=Manual -o MediaType=THICK -o Resolution=600dpi -o brlaserEconomode=False
FAB_PRINT_TRANSPARENCY_OPTS ?= -o InputSlot=Manual -o MediaType=THIN -o Resolution=600dpi -o brlaserEconomode=False
FAB_PRINT_STEPS_OPTS        ?= -o InputSlot=Tray1 -o MediaType=PLAIN
FAB_PRINT_ASSEMBLY_OPTS     ?= $(FAB_PRINT_STEPS_OPTS)
LP                          ?= lp
RSVG_CONVERT   ?= rsvg-convert
# `make placement` output (docs/<board>-placement.svg, -back.svg if parts sit on
# the bottom too) and the Python that has KiCad's pcbnew module
PLACEMENT_DIR  ?= docs
KICAD_PYTHON   ?= $(PYTHON)

# `make docs` output (README images and BOM, committed)
DOCS_DIR       ?= docs

KICAD2SCAD := $(PYTHON) -I $(SCAD_TOOLS)/kicad2scad.py
FABSHEETS  := $(PYTHON) -I -B $(SCAD_TOOLS)/fabsheets.py   # -B: no __pycache__ in tools/
ASSEMBLY   := $(PYTHON) -I -B $(SCAD_TOOLS)/assembly.py
PCB_SCADS  := $(PCB_BOARDS:%=$(PCB_OUT)/%.scad)
PCB_STLS   := $(PCB_BOARDS:%=$(PCB_OUT)/%.stl)

.PHONY: pcb placement docs fab assembly gerber print print-steps print-transfer print-transparency print-assembly verify-pcb list-pcb clean-pcb

pcb: $(PCB_SCADS) $(PCB_STLS)
all: pcb
check-assemblies: pcb

# Order-only: on a fresh checkout there are no depfiles yet, so make the board
# files exist before any part. After that, OpenSCAD's depfiles rebuild exactly
# the parts that include a board that changed.
$(STLS): | $(PCB_SCADS) $(PCB_STLS)

$(PCB_OUT)/%.scad: $(PCB_DIR)/%.kicad_pcb $(SCAD_TOOLS)/kicad2scad.py | $(PCB_OUT)
	$(KICAD2SCAD) $< $@ --stl $*.stl

$(PCB_OUT)/%.stl: $(PCB_DIR)/%.kicad_pcb $(SCAD_TOOLS)/kicad2scad.py | $(PCB_OUT)
	@command -v $(KICAD_CLI) >/dev/null || { echo "WARNING: $(KICAD_CLI) not found, skipping $@ (install KiCad or set KICAD_CLI; <board>_model() needs it)"; exit 0; }; \
	echo "$(KICAD_CLI) pcb export stl ... -o $@ $<"; mkdir -p build; \
	$(KICAD_CLI) pcb export stl --force --user-origin $$($(KICAD2SCAD) --origin $<) $(PCB_STL_FLAGS) -o $@ $< >build/kicad-cli.log 2>&1 \
	  || { cat build/kicad-cli.log; exit 1; }

$(PCB_OUT):
	mkdir -p $@

# Placement drawing for docs/ASSEMBLY.md: component side in black and white,
# one label per part ("R3 10k"), white background. Committed with the guide;
# rerun after moving parts. tools/placement.py says what it tidies.
placement: $(PCB_BOARDS:%=$(PLACEMENT_DIR)/%-placement.svg)
$(PLACEMENT_DIR)/%-placement.svg: $(PCB_DIR)/%.kicad_pcb $(SCAD_TOOLS)/placement.py
	@command -v $(KICAD_CLI) >/dev/null || { echo "$(KICAD_CLI) not found (install KiCad or set KICAD_CLI)"; exit 1; }
	@mkdir -p build; echo "placement.py $< $@"; \
	$(KICAD_PYTHON) -I -B $(SCAD_TOOLS)/placement.py --kicad-cli $(KICAD_CLI) $< $@ >/dev/null 2>build/placement.log \
	  || { cat build/placement.log; exit 1; }

# README images and BOM, per board (tools/docs.py says what each file is):
# <board>-schematic.svg, -3d.png, -top.png, -bottom.png, -copper-top.svg /
# -copper-bottom.svg (sides with copper), -bom.csv, plus the placement
# drawing. Committed: rerun and commit them with every board or schematic
# change, so the README shows the board as it is.
DOCS_STAMPS := $(PCB_BOARDS:%=$(DOCS_DIR)/%-bom.csv)
docs: placement $(DOCS_STAMPS)
$(DOCS_DIR)/%-bom.csv: $(PCB_DIR)/%.kicad_pcb $(wildcard $(PCB_DIR)/*.kicad_sch) $(SCAD_TOOLS)/docs.py
	@command -v $(KICAD_CLI) >/dev/null || { echo "$(KICAD_CLI) not found (install KiCad or set KICAD_CLI)"; exit 1; }
	$(PYTHON) -I -B $(SCAD_TOOLS)/docs.py --kicad-cli $(KICAD_CLI) $< $(DOCS_DIR)

# Masks for making the board at home, plus the files for a CNC or a fab house.
# Not committed (fab/ is ignored): they're plots of the board, made on demand.
#
#   <board>-B_Cu.pdf, -F_Cu.pdf    etch masks, black = copper, holes marked
#                                  small as drill guides
#   <board>-B_Mask.pdf, ...        UV solder mask: black = pad openings (kept
#                                  uncured, washed out)
#   <board>-F_Silkscreen.pdf, ...  silkscreen (toner transfer)
#   <board>-outline.svg            Edge.Cuts only, for cutting the board out
#   <board>-drl_map.pdf, .drl      drill sizes for hand drilling, Excellon
#   *.g*                           Gerbers (isolation milling, fab houses)
#   <board>-transfer.pdf           print sheets, the same layers laid out
#   <board>-transparency.pdf       together (tools/fabsheets.py): copper +
#                                  silkscreen + cut template on one page of
#                                  toner transfer paper, solder masks + drill
#                                  map (a symbol per size) on one transparency
#   <board>-steps.pdf              the making-it checklist for this board
#   <board>-assembly.pdf           where each part goes, in soldering order
#                                  (tools/assembly.py; also `make assembly`)
#
# Each PDF is 1:1 and includes the outline, for lining the layers up: print
# at actual size. Each is drawn to be laid printed side down on its own face
# of the board (toner transfer or UV film): bottom layers as seen from the
# top, top layers mirrored. Only the sides that carry copper / parts are
# plotted (kicad2scad.py --fab-layers).
fab: $(PCB_BOARDS:%=fab-%)
fab-%: $(PCB_DIR)/%.kicad_pcb
	@command -v $(KICAD_CLI) >/dev/null || { echo "$(KICAD_CLI) not found (install KiCad or set KICAD_CLI)"; exit 1; }
	@set -e; out=$(FAB_DIR)/$*; svgs=build/fab/$*; rm -rf $$out $$svgs; mkdir -p $$out $$svgs; log=build/kicad-cli.log; : >$$log; \
	layers=$$($(KICAD2SCAD) --fab-layers $<); \
	plot() { $(KICAD_CLI) pcb export "$$@" >>$$log 2>&1 || { cat $$log; exit 1; }; }; \
	for l in $$layers; do \
	  case $$l in F.*) mirror=--mirror;; *) mirror=;; esac; \
	  case $$l in *.Cu) opts="--drill-shape-opt 1 --check-zones $(FAB_ETCH_FLAGS)";; \
	              *.Mask) opts="--drill-shape-opt 0";; *) opts="--drill-shape-opt 0 --exclude-value";; esac; \
	  f=$$out/$*-$$(echo $$l | tr . _).pdf; echo "$$f"; \
	  plot pdf --mode-single --black-and-white $$mirror $$opts -l $$l,Edge.Cuts -o $$f $<; \
	  plot svg --mode-single --black-and-white --exclude-drawing-sheet $$mirror $$(echo "$$opts" | sed 's/ *--exclude-value//') -l $$l,Edge.Cuts -o $$svgs/$$(echo $$l | tr . _).svg $<; \
	done; \
	echo "$$out/$*-outline.svg"; plot svg --mode-single --black-and-white --exclude-drawing-sheet --fit-page-to-board -l Edge.Cuts -o $$out/$*-outline.svg $<; \
	echo "$$out/$*.drl, $$out/$*-drl_map.pdf"; plot drill --format excellon --generate-map --map-format pdf -o $$out/ $<; \
	echo "$$out/ (Gerbers)"; plot gerbers --check-zones -l $$(echo $$layers | tr ' ' ,),Edge.Cuts -o $$out/ $<; \
	$(FABSHEETS) --paper $(FAB_PAPER) $< $$svgs $$out/$*.drl $$out/$* >/dev/null; \
	$(ASSEMBLY) --paper $(FAB_PAPER) $< $$out/$* >/dev/null; \
	if command -v $(RSVG_CONVERT) >/dev/null; then \
	  for k in transfer transparency steps assembly; do \
	    pages=$$(ls $$out/$*-$$k-*.svg 2>/dev/null | sort -V); [ -n "$$pages" ] || continue; \
	    echo "$$out/$*-$$k.pdf"; $(RSVG_CONVERT) -f pdf -o $$out/$*-$$k.pdf $$pages; rm $$pages; \
	  done; \
	else ls $$out/$*-transfer-*.svg $$out/$*-transparency-*.svg $$out/$*-steps-*.svg $$out/$*-assembly-*.svg 2>/dev/null; \
	  echo "WARNING: $(RSVG_CONVERT) not found: print sheets left as SVG (install librsvg for PDFs; print SVGs at 100 %)"; fi

# The assembly sheet alone (part of `make fab` too): needs no kicad-cli.
assembly: $(PCB_BOARDS:%=assembly-%)
assembly-%: $(PCB_DIR)/%.kicad_pcb
	@set -e; out=$(FAB_DIR)/$*; mkdir -p $$out; rm -f $$out/$*-assembly.pdf; \
	$(ASSEMBLY) --paper $(FAB_PAPER) $< $$out/$* >/dev/null; \
	pages=$$(ls $$out/$*-assembly-*.svg | sort -V); \
	if command -v $(RSVG_CONVERT) >/dev/null; then \
	  echo "$$out/$*-assembly.pdf"; $(RSVG_CONVERT) -f pdf -o $$out/$*-assembly.pdf $$pages; rm $$pages; \
	else echo "$$pages"; echo "WARNING: $(RSVG_CONVERT) not found: sheet left as SVG (install librsvg for a PDF)"; fi

# Gerbers and drill files to order a board from a fab house, zipped:
# fab/<board>-gerber.zip (the files are in fab/<board>-gerber/ too). The
# settings most fab houses ask for: Protel extensions (.gbl, .gts, .gm1, ...),
# no X2 attributes or netlist, mask subtracted from silkscreen, zones refilled,
# Excellon in mm with plated and non-plated holes in separate files, oval holes
# as slots. Copper: the sides `make fab` plots (a single-sided board stays one
# layer) plus inner layers; mask, silkscreen and paste on both sides.
# Runs DRC first (errors only, with the board's own rules) and stops on a
# violation: GERBER_DRC=0 skips it.
GERBER_DRC ?= 1
gerber: $(PCB_BOARDS:%=gerber-%)
gerber-%: $(PCB_DIR)/%.kicad_pcb
	@command -v $(KICAD_CLI) >/dev/null || { echo "$(KICAD_CLI) not found (install KiCad or set KICAD_CLI)"; exit 1; }
	@set -e; out=$(FAB_DIR)/$*-gerber; rm -rf $$out $$out.zip; mkdir -p $$out build; log=build/kicad-cli.log; : >$$log; \
	plot() { $(KICAD_CLI) pcb "$$@" >>$$log 2>&1 || { cat $$log; exit 1; }; }; \
	if [ "$(GERBER_DRC)" != 0 ]; then \
	  $(KICAD_CLI) pcb drc --severity-error --exit-code-violations -o build/$*-drc.rpt $< >>$$log 2>&1 \
	    || { cat build/$*-drc.rpt; echo "$*: DRC errors (above, build/$*-drc.rpt): fix them, or GERBER_DRC=0 to plot anyway"; exit 1; }; \
	fi; \
	plot export gerbers --no-x2 --no-netlist --subtract-soldermask --check-zones --precision 6 \
	  -l $$($(KICAD2SCAD) --gerber-layers $< | tr ' ' ,) -o $$out/ $<; \
	plot export drill --format excellon --excellon-units mm --excellon-zeros-format decimal \
	  --excellon-oval-format alternate --drill-origin absolute --excellon-separate-th -o $$out/ $<; \
	(cd $$out && $(PYTHON) -I -m zipfile -c ../$*-gerber.zip *); \
	echo "$$out.zip: $$(cd $$out && ls | tr '\n' ' ')"

# Rebuild the sheets, then print them: one with print-steps / print-transfer /
# print-transparency / print-assembly, all four with print. Each asks first, so the right
# paper can be loaded (Enter = print, s = skip, q = stop); FAB_PRINT_YES=1
# doesn't ask.
FAB_SHEETS := steps transfer transparency assembly
define FAB_PRINT_SH
ask() { [ -z "$(FAB_PRINT_YES)" ] || return 0; printf '\n%s\n  [Enter] print, [s] skip, [q] quit: ' "$$1"; \
  read a </dev/tty || exit 1; case "$$a" in q*) exit 0;; s*) return 1;; esac; }; \
sheet() { for b in $(PCB_BOARDS); do \
  f=$(FAB_DIR)/$$b/$$b-$$1.pdf; \
  [ -s $$f ] || { echo "$$b-$$1: no PDF (needs $(RSVG_CONVERT)), skipped"; continue; }; \
  case $$1 in \
    steps)        n=1; opts="$(FAB_PRINT_STEPS_OPTS)"; msg="checklist: plain paper";; \
    transfer)     n=1; opts="$(FAB_PRINT_TRANSFER_OPTS)"; msg="TONER TRANSFER sheet: load transfer paper (label backing: the shiny side is printed)";; \
    transparency) n=1; opts="$(FAB_PRINT_TRANSPARENCY_OPTS)"; msg="TRANSPARENCY sheet: load a laser transparency";; \
    assembly)     n=1; opts="$(FAB_PRINT_ASSEMBLY_OPTS)"; msg="assembly sheet: plain paper";; \
  esac; \
  if ask "$$b, $$msg"; then \
    echo "$(LP) $(if $(FAB_PRINTER),-d $(FAB_PRINTER) )-n $$n $(FAB_PRINT_OPTS) $$opts $$f"; \
    $(LP) $(if $(FAB_PRINTER),-d $(FAB_PRINTER)) -n $$n $(FAB_PRINT_OPTS) $$opts $$f; \
  fi; \
done; }
endef

print: fab
	@set -e; $(FAB_PRINT_SH); for k in $(FAB_SHEETS); do sheet $$k; done

$(FAB_SHEETS:%=print-%): print-%: fab
	@set -e; $(FAB_PRINT_SH); sheet $*

# Same idea as `verify` for STLs: regenerate and compare with what's on disk
# (in CI, the commit). The .scad output is deterministic, so compare bytes.
verify: verify-pcb
verify-pcb:
	@set -e; [ -z "$(PCB_BOARDS)" ] && exit 0; \
	rm -rf build/committed-pcb; mkdir -p build/committed-pcb; \
	for f in $(PCB_SCADS); do [ ! -e $$f ] || cp $$f build/committed-pcb/; done; \
	$(MAKE) --no-print-directory -f $(SCAD_MK) -B $(PCB_SCADS); \
	failed=; for b in $(PCB_BOARDS); do \
	  if cmp -s build/committed-pcb/$$b.scad $(PCB_OUT)/$$b.scad; then echo "$(PCB_OUT)/$$b.scad: ok"; \
	  else echo "$(PCB_OUT)/$$b.scad: STALE (regenerated from $(PCB_DIR)/$$b.kicad_pcb; commit it)"; failed=1; fi; \
	done; [ -z "$$failed" ]

list: list-pcb
list-pcb:
	@echo "boards:     $(PCB_BOARDS)"

clean: clean-pcb
clean-pcb:
	rm -f $(PCB_SCADS) $(PCB_STLS)
	rm -rf $(FAB_DIR)
