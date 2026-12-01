#!/usr/bin/env bash
# Install KiCad 10 (for kicad-cli) from the official PPA (CI helper, Ubuntu).
#
# Managed by the copier-kicad-scad template: `copier update` overwrites this file.
#
# Only kicad-cli is used (board STL export), so the footprint / symbol / 3D
# model libraries are skipped (--no-install-recommends). Without the 3D
# models the exported board STL has no components on it, which is fine for
# CI: it only has to exist for the assemblies to evaluate. scad/pcb/*.scad
# doesn't need KiCad at all.
set -euo pipefail

series=${KICAD_SERIES:-10.0}
sudo=$([ "$(id -u)" = 0 ] || echo sudo)
$sudo add-apt-repository -y "ppa:kicad/kicad-$series-releases" >/dev/null
$sudo apt-get update -qq
$sudo apt-get install -y -qq --no-install-recommends kicad >/dev/null
kicad-cli version
