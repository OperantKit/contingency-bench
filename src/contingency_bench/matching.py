"""Generalized Matching Law (GML) parameter estimation.

The GML expresses the relation between behavior allocation and reinforcement
allocation in a concurrent schedule:

.. math::

    \\log\\left(\\frac{B_1}{B_2}\\right) = a \\cdot \\log\\left(\\frac{R_1}{R_2}\\right) + \\log b

where ``a`` is sensitivity (typically 0.5-1.0; 1.0 is strict matching) and
``log b`` is bias. Logarithms are natural, so ``log b`` and any equivalence
bounds on it are in natural-log units; ``a`` does not depend on the base.

:func:`estimate_matching_intervals` adds standard errors and confidence
intervals to the fit, and its result carries out the two one-sided tests (TOST)
of equivalence (Schuirmann, 1987). Schuirmann describes the procedure for the
difference between two means; here the same t statistics are formed from a
regression coefficient and its standard error, with ``n - 2`` degrees of
freedom. Both assume independent, normally distributed residuals of constant
variance on the log-log axes.

The reinforcement ratios are treated as fixed values measured without error.
When they are obtained ratios, they depend on the subject's own choices, which
this fit does not account for. The standard errors come only from how far the
condition points lie from the fitted line: they do not depend on the number of
trials per condition and do not describe how much ``a`` varies between
repeated runs. With few conditions (the degrees of freedom are ``n - 2``) the
intervals are wide and unstable.

This module is inlined here from the v0 ``session_analyzer.analytics.matching``
module so that ``contingency-bench`` does not require ``session_analyzer`` as a
runtime dependency.

References
----------
Baum (1974). On two types of deviation from the matching law: Bias and
undermatching. Journal of the Experimental Analysis of Behavior, 22, 231-242.
https://doi.org/10.1901/jeab.1974.22-231

Davison, M. (2021). Concurrent schedules: How responses per reinforcer
affects estimates of sensitivity to reinforcement. Journal of the
Experimental Analysis of Behavior, 116(1), 114-123.
https://doi.org/10.1002/jeab.694

Schuirmann, D. J. (1987). A comparison of the two one-sided tests procedure
and the power approach for assessing the equivalence of average
bioavailability. Journal of Pharmacokinetics and Biopharmaceutics, 15(6),
657-680. https://doi.org/10.1007/BF01068419
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy import stats
from scipy.optimize import curve_fit

# A standard error needs at least one residual degree of freedom (n - 2).
_MIN_POINTS_FOR_INTERVALS = 3
# Log reinforcement ratios closer together than this differ by rounding only.
_MIN_LOG_RATIO_SPREAD = 1e-12


@dataclass(frozen=True)
class MatchingParameters:
    """Fitted GML parameters."""

    sensitivity: float  # a (slope)
    bias: float  # log b (intercept)
    r_squared: float  # goodness of fit


@dataclass(frozen=True)
class EquivalenceResult:
    """Two one-sided tests (TOST) of one GML parameter against equivalence bounds."""

    bounds: tuple[float, float]
    alpha: float  # level of each one-sided test
    t_lower: float  # (estimate - lower bound) / standard error
    t_upper: float  # (upper bound - estimate) / standard error
    p_lower: float
    p_upper: float
    ci: tuple[float, float]  # the 1 - 2 * alpha interval; inside the bounds iff equivalent

    @property
    def p_value(self) -> float:
        """The larger of the two one-sided p values."""
        return max(self.p_lower, self.p_upper)

    @property
    def equivalent(self) -> bool:
        """Whether both one-sided tests reject at ``alpha``."""
        return self.p_value <= self.alpha


@dataclass(frozen=True)
class MatchingIntervals:
    """GML estimates with standard errors and confidence intervals."""

    sensitivity: float  # a (slope)
    bias: float  # log b (intercept)
    sensitivity_stderr: float
    bias_stderr: float
    sensitivity_ci: tuple[float, float]
    bias_ci: tuple[float, float]
    confidence: float  # level of the two intervals
    n_points: int  # pairs that entered the fit

    @property
    def df(self) -> int:
        """Residual degrees of freedom."""
        return self.n_points - 2

    def sensitivity_equivalence(
        self, bounds: tuple[float, float], alpha: float = 0.05
    ) -> EquivalenceResult:
        """Test whether the sensitivity ``a`` lies inside ``bounds``."""
        return _tost(self.sensitivity, self.sensitivity_stderr, self.df, bounds, alpha)

    def bias_equivalence(
        self, bounds: tuple[float, float], alpha: float = 0.05
    ) -> EquivalenceResult:
        """Test whether the bias ``log b`` (natural log) lies inside ``bounds``."""
        return _tost(self.bias, self.bias_stderr, self.df, bounds, alpha)


_NO_FIT = MatchingParameters(sensitivity=math.nan, bias=math.nan, r_squared=math.nan)


def generalized_matching_law(
    log_reinforcement_ratio: NDArray[np.float64] | float,
    a: float,
    log_b: float,
) -> NDArray[np.float64] | float:
    """``log(B1/B2) = a * log(R1/R2) + log b``."""
    return a * log_reinforcement_ratio + log_b


def estimate_matching_parameters(
    responses_ratios: Sequence[float],
    reinforcement_ratios: Sequence[float],
) -> MatchingParameters:
    """Fit GML sensitivity and bias from per-condition ratios.

    Parameters
    ----------
    responses_ratios:
        Per-condition ``B_1 / B_2`` values.
    reinforcement_ratios:
        Per-condition ``R_1 / R_2`` values.

    Returns
    -------
    MatchingParameters
        Fitted parameters. All three are NaN when no line can be fitted: fewer
        than two pairs have both ratios positive, or the reinforcement ratio is
        the same in all of them.
    """
    valid_indices = [
        i
        for i, (b, r) in enumerate(zip(responses_ratios, reinforcement_ratios, strict=True))
        if b > 0 and r > 0
    ]

    if len(valid_indices) < 2:
        return _NO_FIT

    y = np.log(np.asarray([responses_ratios[i] for i in valid_indices], dtype=np.float64))
    x = np.log(np.asarray([reinforcement_ratios[i] for i in valid_indices], dtype=np.float64))

    if float(np.ptp(x)) <= _MIN_LOG_RATIO_SPREAD:
        return _NO_FIT

    popt, _pcov = curve_fit(generalized_matching_law, x, y, p0=[1.0, 0.0])
    a, log_b = float(popt[0]), float(popt[1])

    residuals = y - generalized_matching_law(x, a, log_b)
    ss_res = float(np.sum(residuals**2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r_squared = 1.0 - (ss_res / ss_tot) if ss_tot != 0.0 else 0.0

    return MatchingParameters(sensitivity=a, bias=log_b, r_squared=float(r_squared))


def estimate_matching_intervals(
    responses_ratios: Sequence[float],
    reinforcement_ratios: Sequence[float],
    confidence: float = 0.95,
) -> MatchingIntervals | None:
    """Fit the GML and return confidence intervals of sensitivity and bias.

    Parameters
    ----------
    responses_ratios:
        Per-condition ``B_1 / B_2`` values.
    reinforcement_ratios:
        Per-condition ``R_1 / R_2`` values.
    confidence:
        Confidence level of the intervals, between 0 and 1.

    Returns
    -------
    MatchingIntervals | None
        ``None`` if fewer than three pairs have both ratios positive, or if
        the reinforcement ratio is the same in all of them.

    Raises
    ------
    ValueError
        If ``confidence`` is not between 0 and 1, or a ratio is infinite.
    """
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence must be between 0 and 1, got {confidence}")

    pairs = [
        (b, r)
        for b, r in zip(responses_ratios, reinforcement_ratios, strict=True)
        if b > 0 and r > 0
    ]
    if any(math.isinf(b) or math.isinf(r) for b, r in pairs):
        raise ValueError("ratios must be finite")
    if len(pairs) < _MIN_POINTS_FOR_INTERVALS:
        return None

    y = np.log(np.asarray([b for b, _ in pairs], dtype=np.float64))
    x = np.log(np.asarray([r for _, r in pairs], dtype=np.float64))
    if float(np.ptp(x)) <= _MIN_LOG_RATIO_SPREAD:
        return None

    fit = stats.linregress(x, y)
    a, log_b = float(fit.slope), float(fit.intercept)
    se_a, se_b = float(fit.stderr), float(fit.intercept_stderr)
    t_crit = float(stats.t.ppf(0.5 + confidence / 2, len(pairs) - 2))

    return MatchingIntervals(
        sensitivity=a,
        bias=log_b,
        sensitivity_stderr=se_a,
        bias_stderr=se_b,
        sensitivity_ci=(a - t_crit * se_a, a + t_crit * se_a),
        bias_ci=(log_b - t_crit * se_b, log_b + t_crit * se_b),
        confidence=confidence,
        n_points=len(pairs),
    )


def _tost(
    estimate: float, stderr: float, df: int, bounds: tuple[float, float], alpha: float
) -> EquivalenceResult:
    lower, upper = bounds
    if not (math.isfinite(lower) and math.isfinite(upper) and lower < upper):
        raise ValueError(f"bounds must be finite with lower < upper, got {bounds}")
    if not 0.0 < alpha < 0.5:
        raise ValueError(f"alpha must be between 0 and 0.5, got {alpha}")

    t_lower = _t_statistic(estimate - lower, stderr)
    t_upper = _t_statistic(upper - estimate, stderr)
    half_width = float(stats.t.ppf(1 - alpha, df)) * stderr
    return EquivalenceResult(
        bounds=(lower, upper),
        alpha=alpha,
        t_lower=t_lower,
        t_upper=t_upper,
        p_lower=float(stats.t.sf(t_lower, df)),
        p_upper=float(stats.t.sf(t_upper, df)),
        ci=(estimate - half_width, estimate + half_width),
    )


def _t_statistic(distance: float, stderr: float) -> float:
    """``distance / stderr``, with the limit for a fit that has no residual error."""
    if stderr > 0.0:
        return distance / stderr
    return 0.0 if distance == 0.0 else math.copysign(math.inf, distance)
