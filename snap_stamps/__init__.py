"""SNAP -> StaMPS persistent scatterer pipeline built on ESA Phi-lab tools.

phidown (burst assembly/download) -> sarpyx (SNAP GPT: coregistration, interferograms,
StaMPS export) -> StaMPS mt_prep_snap (PS candidates) -> pystamps (StaMPS steps 1-8)
-> point export and EGMS comparison. Run with ``python -m snap_stamps run <config.yaml>``.
"""
