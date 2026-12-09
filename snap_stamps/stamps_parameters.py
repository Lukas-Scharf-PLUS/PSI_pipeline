"""StaMPS processing parameters (``parms.mat``), written without MATLAB.

In StaMPS, ``mt_prep_snap`` calls MATLAB once (``ps_parms_initial``) only to
create ``parms.mat`` with default parameters. This pipeline has no MATLAB, so
this module writes the same file in Python: the StaMPS defaults for PS
processing (copied from StaMPS 4.1-beta ``matlab/ps_parms_default.m``, PS branch,
i.e. ``small_baseline_flag = 'n'``), the wavelength and heading read from the
reference ``rslc.par`` (as StaMPS' ``ps_load_initial_gamma`` does), and the
overrides from the config section ``stamps.parameters``.

This matters for pystamps: if ``parms.mat`` is missing, pystamps falls back to
its own built-in values, which differ from StaMPS (e.g. PERCENT instead of
DENSITY candidate selection, ``weed_neighbours`` 'y' instead of 'n').
"""

import math
from pathlib import Path

import numpy as np
from scipy.io import savemat

PARMS_FILE_NAME = "parms.mat"
SPEED_OF_LIGHT_M_S = 299_792_458.0

# StaMPS 4.1-beta defaults for single-reference PS processing (ps_parms_default.m).
# Plot-only options of StaMPS are left out: no step of this pipeline uses them.
STAMPS_PS_DEFAULTS = {
    "small_baseline_flag": "n",
    "insar_processor": "snap",
    # Step 2/3: phase model and PS selection
    "max_topo_err": 20.0,                 # maximum uncorrelated DEM error (m)
    "quick_est_gamma_flag": "y",
    "select_reest_gamma_flag": "y",
    "filter_grid_size": 50.0,             # grid (m) for the spatially correlated phase estimate
    "filter_weighting": "P-square",
    "gamma_change_convergence": 0.005,
    "gamma_max_iterations": 3.0,
    "slc_osf": 1.0,
    "clap_win": 32.0,
    "clap_low_pass_wavelength": 800.0,
    "clap_alpha": 1.0,
    "clap_beta": 0.3,
    "select_method": "DENSITY",           # 'DENSITY' or 'PERCENT'
    "density_rand": 20.0,                 # random-phase pixels per km2 accepted before weeding
    "percent_rand": 20.0,
    "gamma_stdev_reject": 0.0,
    # Step 4: weeding
    "weed_time_win": 730.0,
    "weed_max_noise": math.inf,
    "weed_standard_dev": 1.0,
    "weed_zero_elevation": "n",
    "weed_neighbours": "n",
    # Step 5: merge of patches
    "merge_resample_size": 0.0,
    "merge_standard_dev": math.inf,
    # Step 6: unwrapping
    "unwrap_method": "3D",
    "unwrap_patch_phase": "n",
    "drop_ifg_index": [],
    "unwrap_la_error_flag": "y",
    "unwrap_spatial_cost_func_flag": "n",
    "unwrap_prefilter_flag": "y",
    "unwrap_grid_size": 200.0,
    "unwrap_gold_n_win": 32.0,
    "unwrap_alpha": 8.0,
    "unwrap_time_win": 730.0,
    "unwrap_gold_alpha": 0.8,
    "unwrap_hold_good_values": "n",
    # Step 7: spatially correlated look angle (DEM) error
    "scla_method": "L2",
    "scla_deramp": "n",
    "scla_drop_index": [],
    # Step 8: spatially correlated noise
    "scn_wavelength": 100.0,
    "scn_time_win": 365.0,
    "scn_deramp_ifg": [],
    "scn_kriging_flag": "n",
    # Reference area (default: mean of all PS)
    "ref_lon": [-math.inf, math.inf],
    "ref_lat": [-math.inf, math.inf],
    "ref_centre_lonlat": [0.0, 0.0],
    "ref_radius": math.inf,
    "ref_velocity": 0.0,
    "n_cores": 1.0,
    "subtr_tropo": "n",
    "tropo_method": "a_l",
}


def read_par_value(par_file, key):
    """Return the first number after ``key:`` in a GAMMA-style ``.par`` file (as SNAP writes them).

    Raises
    ------
    KeyError
        If the key is not in the file.
    """
    for line in Path(par_file).read_text().splitlines():
        name, _, value = line.partition(":")
        if name.strip() == key and value.split():
            return float(value.split()[0])
    raise KeyError(f"'{key}' not found in {par_file}")


def geometry_from_rslc_par(par_file):
    """Return the radar wavelength (m) and heading (deg) from a ``.rslc.par`` file.

    Same as StaMPS ``ps_load_initial_gamma``: lambda = c / radar_frequency.
    """
    wavelength = SPEED_OF_LIGHT_M_S / read_par_value(par_file, "radar_frequency")
    heading = read_par_value(par_file, "heading")
    return wavelength, heading


def build_parameters(overrides, wavelength, heading):
    """Return the full parameter set: StaMPS defaults, geometry, then config overrides.

    Raises
    ------
    ValueError
        If an override is not a known StaMPS parameter (catches typos in the config).
    """
    unknown = sorted(set(overrides) - set(STAMPS_PS_DEFAULTS) - {"lambda", "heading"})
    if unknown:
        raise ValueError(
            f"Unknown StaMPS parameter(s) in stamps.parameters: {', '.join(unknown)}. "
            "Known names: see snap_stamps/stamps_parameters.py"
        )
    parameters = dict(STAMPS_PS_DEFAULTS)
    parameters["lambda"] = wavelength
    parameters["heading"] = heading
    parameters.update(overrides)
    return parameters


def _as_matlab_value(value):
    """Convert a Python value to what MATLAB would store: text stays text, numbers become double arrays."""
    if isinstance(value, str):
        return value
    array = np.asarray(value, dtype=np.float64)
    # MATLAB stores vectors as 1 x N rows; an empty list becomes a 0 x 0 matrix.
    return array.reshape(1, -1) if array.size else np.zeros((0, 0))


def write_parms_mat(stamps_dir, parameters):
    """Write ``parameters`` as ``parms.mat`` (MATLAB v5 format) into ``stamps_dir`` and return its path."""
    path = Path(stamps_dir) / PARMS_FILE_NAME
    savemat(path, {name: _as_matlab_value(value) for name, value in parameters.items()})
    return path
