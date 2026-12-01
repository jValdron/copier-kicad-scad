# KiCad -> OpenSCAD bridge: pcb/<board>.kicad_pcb -> scad/pcb/<board>.scad
# (+ a preview STL), so the printed parts follow the board.
#
# Managed by the copier-kicad-scad template: `copier update` overwrites this file.
# tools/scad.mk includes it (after parts.mk), in each project of a monorepo too.
#
#   make pcb          regenerate scad/pcb/ from the boards
#   make verify       also fails if a committed scad/pcb/<board>.scad is stale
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

KICAD2SCAD := $(PYTHON) -I $(SCAD_TOOLS)/kicad2scad.py
PCB_SCADS  := $(PCB_BOARDS:%=$(PCB_OUT)/%.scad)
PCB_STLS   := $(PCB_BOARDS:%=$(PCB_OUT)/%.stl)

.PHONY: pcb verify-pcb list-pcb clean-pcb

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
	echo "$(KICAD_CLI) pcb export stl ... -o $@ $<"; \
	$(KICAD_CLI) pcb export stl --force --user-origin $$($(KICAD2SCAD) --origin $<) $(PCB_STL_FLAGS) -o $@ $< >build/kicad-cli.log 2>&1 \
	  || { cat build/kicad-cli.log; exit 1; }

$(PCB_OUT):
	mkdir -p $@ build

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
