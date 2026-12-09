#!/usr/bin/env bash
# Build the original StaMPS programs that the 'prep' step needs, without MATLAB.
#
# StaMPS' mt_prep_snap (csh script) selects persistent scatterer candidates from
# the SNAP export. It calls the small C++ programs calamp, selpsc_patch,
# psclonlat, pscdem and pscphase. This script downloads StaMPS at a fixed commit
# into third_party/StaMPS and compiles these programs into third_party/StaMPS/bin,
# next to the csh scripts. The pipeline puts that folder on PATH by itself.
#
# Needs: git, make, a C++ compiler (g++), and later tcsh + gawk to run the scripts
# (all in environment.yml, g++/make are also fine from the system).
#
# Usage:  bash scripts/install_stamps_tools.sh

set -euo pipefail

# StaMPS 4.1-beta, last commit on master (2019-09-12). Pinned so every build is the same.
STAMPS_REPOSITORY="https://github.com/dbekaert/StaMPS.git"
STAMPS_COMMIT="c159eb81b16c446e0e8fdef7dd435eb22e0240ed"
# Only the programs mt_prep_snap / mt_extract_cands use (no X11 viewer 'dismph').
PROGRAMS="calamp selpsc_patch selsbc_patch cpxsum pscphase psclonlat pscdem"

REPOSITORY_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="${REPOSITORY_ROOT}/third_party/StaMPS"

if [ ! -d "${TARGET}/.git" ]; then
    mkdir -p "${TARGET}"
    git -C "${TARGET}" init --quiet
    git -C "${TARGET}" remote add origin "${STAMPS_REPOSITORY}"
fi
git -C "${TARGET}" fetch --quiet --depth 1 origin "${STAMPS_COMMIT}"
git -C "${TARGET}" checkout --quiet --force FETCH_HEAD

# StaMPS declares its byte-swap helpers (cfloatswap, floatswap, ...) as 'int' but
# never returns a value. In C++ that is undefined behaviour, and modern GCC at -O3
# compiles them so that the swap silently does not happen: calamp then reports
# "Mean amplitude = inf" for SNAP's big-endian SLCs and selpsc_patch crashes.
# Their return value is never used, so declaring them 'void' is the minimal fix.
SWAP_SOURCES="calamp.c selpsc_patch.c selsbc_patch.c"
for source in ${SWAP_SOURCES}; do
    sed -i -E 's/^int ((c?short|c?float|long)swap)\(/void \1(/' "${TARGET}/src/${source}"
    if grep -Eq '^int (c?short|c?float|long)swap\(' "${TARGET}/src/${source}"; then
        echo "ERROR: could not fix the swap functions in ${source}" >&2
        exit 1
    fi
done

# 'install' copies the programs into ../bin (= third_party/StaMPS/bin) and cleans up.
make -C "${TARGET}/src" PROGS="${PROGRAMS}" install

# The csh scripts start with '#!/bin/csh -f', which only exists if the system
# package 'tcsh' is installed (needs sudo). Point the two scripts the pipeline
# runs at the tcsh found on PATH instead (the conda environment provides it).
for script in mt_prep_snap mt_extract_cands; do
    sed -i '1s|^#!/bin/csh -f$|#!/usr/bin/env -S tcsh -f|' "${TARGET}/bin/${script}"
done

for program in ${PROGRAMS}; do
    if [ ! -x "${TARGET}/bin/${program}" ]; then
        echo "ERROR: ${program} was not built" >&2
        exit 1
    fi
done
echo "StaMPS tools ready in ${TARGET}/bin (commit ${STAMPS_COMMIT})"
