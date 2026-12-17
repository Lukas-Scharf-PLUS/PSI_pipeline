"""Atmosphere filter: a Python port of StaMPS step 8 (``ps_scn_filt.m``).

pystamps 0.1.2 does not run StaMPS' step 8 (its step 8 only computes the mean
velocity, see README "Known issues"), so the export applies it. StaMPS
estimates for every date the "spatially correlated noise" (SCN), mostly the
atmosphere of that date plus orbit errors, as the part of the phase that is

* random in time: the phase minus its low-pass in time (Gaussian weights with
  standard deviation ``scn_time_win``, default 365 days; the reference date
  is left out of the weights), and
* smooth in space: a Gaussian low-pass in space (standard deviation
  ``scn_wavelength``, default 100 m, cut off at 4 standard deviations).

The time series minus the SCN is StaMPS' "v-dso" product of ``ps_plot``.
The parameters are read from ``parms.mat`` (``stamps.parameters`` in the config).

Differences to ``ps_scn_filt.m``, on purpose:

* StaMPS forms phase differences along the arcs of a triangle network, filters
  them in time and inverts them back to the points. The filter in time is
  linear and the network is connected, so this equals filtering every point
  directly, up to one constant per date, which the referencing removes anyway.
  The points are therefore filtered directly.
* The spatial Gaussian is computed on a grid of 1/10 of its standard deviation
  (a normalised convolution of the gridded points) instead of point by point,
  which is much faster and changes the filter by well under 1 %.
* ``scn_deramp_ifg`` (an extra plane for selected interferograms) and
  ``scn_kriging_flag`` are not supported (the config refuses them); the
  export removes a plane from every interferogram anyway.

NaN phases are set to 0 first, as in StaMPS. The phase keeps its float type
(float32 in the export, to save memory).

Side effect: deformation that is both short-lived compared with the time
window (e.g. a seasonal cycle) and smooth over several hundred metres is
removed together with the atmosphere. The mean velocity hardly changes.
"""

import numpy as np

# Grid cell of the spatial filter = standard deviation / GRID_CELLS_PER_SIGMA.
GRID_CELLS_PER_SIGMA = 10
# StaMPS uses the points within 4 standard deviations (patch_dist = 4 * scn_wavelength).
TRUNCATE_SIGMAS = 4.0


def temporal_weights(days, reference_index, time_window_days):
    """Return the matrix of temporal low-pass weights (one row per date, each row sums to 1).

    Parameters
    ----------
    days : array of float
        Acquisition dates in days (any origin).
    reference_index : int
        0-based index of the reference date; it gets weight 0, as in StaMPS.
    time_window_days : float
        Standard deviation of the Gaussian in days (``scn_time_win``).
    """
    days = np.asarray(days, dtype=float)
    difference = days[:, None] - days[None, :]
    weights = np.exp(-difference**2 / (2.0 * time_window_days**2))
    weights[:, reference_index] = 0.0
    return weights / weights.sum(axis=1, keepdims=True)


def temporal_high_pass(phase, days, reference_index, time_window_days):
    """Return ``phase`` (PS x dates) minus its Gaussian low-pass in time."""
    weights = temporal_weights(days, reference_index, time_window_days).astype(phase.dtype)
    return phase - phase @ weights.T


def spatial_low_pass(values, xy_m, sigma_m):
    """Return the Gaussian-weighted mean of ``values`` (PS x columns) around every PS.

    The PS are put on a grid of ``sigma_m / GRID_CELLS_PER_SIGMA``; the gridded
    sums and counts are smoothed with the same Gaussian and divided (normalised
    convolution), so the edges of the AOI and empty areas need no special care.
    """
    from scipy.ndimage import gaussian_filter

    cell_m = sigma_m / GRID_CELLS_PER_SIGMA
    column = np.floor((xy_m[:, 0] - xy_m[:, 0].min()) / cell_m).astype(int)
    row = np.floor((xy_m[:, 1] - xy_m[:, 1].min()) / cell_m).astype(int)
    shape = (row.max() + 1, column.max() + 1)
    flat_index = row * shape[1] + column

    def smooth(weights):
        grid = np.bincount(flat_index, weights=weights, minlength=shape[0] * shape[1]).reshape(shape)
        return gaussian_filter(grid, sigma=GRID_CELLS_PER_SIGMA, mode="constant", truncate=TRUNCATE_SIGMAS)

    # Every PS contributes to its own cell, so the smoothed count there is never zero.
    smoothed_counts = smooth(np.ones(len(xy_m)))[row, column]
    result = np.empty(values.shape, dtype=values.dtype)
    for index in range(values.shape[1]):
        result[:, index] = smooth(values[:, index])[row, column] / smoothed_counts
    return result


def estimate_scn(phase, days, reference_index, xy_m, wavelength_m, time_window_days):
    """Estimate the spatially correlated noise (atmosphere) of every PS and date.

    Parameters
    ----------
    phase : array (PS x dates)
        Unwrapped phase minus the DEM-error phase (rad), as StaMPS step 8 uses it.
    days : array of float
        Acquisition dates in days.
    reference_index : int
        0-based index of the reference date (its SCN is 0).
    xy_m : array (PS x 2)
        Metric coordinates of the PS.
    wavelength_m : float
        ``scn_wavelength``: standard deviation of the spatial Gaussian (m).
    time_window_days : float
        ``scn_time_win``: standard deviation of the temporal Gaussian (days).

    Returns
    -------
    array (PS x dates)
        The SCN in the unit of ``phase``; subtract it from the phase.
    """
    phase = np.asarray(phase)
    # One copy, as float32 or float64 like the input (the caller's array is not changed).
    phase = np.nan_to_num(phase.astype(np.result_type(phase.dtype, np.float32), copy=True), copy=False)
    high_pass = temporal_high_pass(phase, days, reference_index, time_window_days)
    scn = spatial_low_pass(high_pass, np.asarray(xy_m, dtype=float), wavelength_m)
    scn[:, reference_index] = 0.0
    return scn

