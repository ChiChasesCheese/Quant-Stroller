"""Probabilistic / Deflated Sharpe (Bailey & López de Prado)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import norm

_EULER = 0.5772156649


def probabilistic_sharpe_ratio(
    sr: float,
    n_obs: int,
    sr_benchmark: float = 0.0,
    skew: float = 0.0,
    kurt: float = 3.0,
    *,
    periods_per_year: float = 252.0,
) -> float:
    """P(true Sharpe > benchmark). ``sr``/``sr_benchmark`` are annualized by ``periods_per_year``.

    The statistic is built on the *per-observation* Sharpe, so the annualized inputs must be
    de-annualized by the SAME calendar that annualized them. Passing a ``periods_per_year`` that
    does not match the caller's bar cadence rescales ``z`` by ``sqrt(ppy_true / ppy_used)`` and
    destroys the test's calibration: at 1-minute bars (ppy 98280) the historical hardcoded 252
    turned a true P=0.56 into a reported 0.999, i.e. the multiple-testing haircut silently
    vanished for intraday cadences (qs-psrppy). Daily (252) is unchanged — that is the value the
    hardcode assumed, so every existing daily verdict is bit-identical."""
    if n_obs < 2:
        return 0.0
    srp = sr / np.sqrt(periods_per_year)  # de-annualize to per-observation
    bp = sr_benchmark / np.sqrt(periods_per_year)
    denom = np.sqrt(1.0 - skew * srp + (kurt - 1.0) / 4.0 * srp**2)
    z = (srp - bp) * np.sqrt(n_obs - 1) / denom
    return float(norm.cdf(z))


def expected_max_sharpe(n_trials: int, trials_sr_std: float) -> float:
    """Expected maximum annualized Sharpe under ``n_trials`` null trials."""
    n = max(int(n_trials), 2)
    a = (1 - _EULER) * norm.ppf(1 - 1.0 / n)
    b = _EULER * norm.ppf(1 - 1.0 / (n * np.e))
    return float(trials_sr_std * (a + b))


@dataclass(frozen=True)
class HaircutResult:
    """The outcome of a Harvey-Liu multiple-testing haircut: the Sharpe that survives the
    correction, the fraction of the observed Sharpe it removes (``haircut_ratio`` in [0, 1]),
    and the Bonferroni-adjusted p-value / t-stat behind it."""

    haircut_sharpe: float
    haircut_ratio: float
    adjusted_pvalue: float
    adjusted_tstat: float


def haircut_sharpe(
    observed_sr: float, n_obs: int, n_tests: int, *, periods_per_year: float = 252.0
) -> HaircutResult:
    """Harvey-Liu multiple-testing Sharpe haircut (Bonferroni adjustment).

    Take the observed annualized Sharpe's single-test t-stat (``t = SR·√years``), turn it into
    a one-sided p-value, Bonferroni-inflate it for ``n_tests`` simultaneous tries, and back the
    *surviving* Sharpe out of the adjusted t-stat. Unlike the Deflated Sharpe (which deflates by
    the expected maximum of ``n_tests`` null trials — an order statistic), this is the per-test
    p-value-correction view from Harvey & Liu, "…and the Cross-Section of Expected Returns".

    The headline both share: the haircut is *nonlinear* — a strong signal keeps most of its
    Sharpe, a marginal one is cut to nearly zero at the same trial count, so the folk "halve the
    Sharpe" rule is wrong. ``haircut_ratio`` is the fraction removed (0 = untouched, 1 = the
    signal does not survive the correction at all). A non-positive observed Sharpe is reported as
    fully cut. ``periods_per_year`` annualizes the t-stat by the market's real calendar."""
    if n_obs < 2:
        return HaircutResult(0.0, 1.0, 1.0, float("-inf"))
    years = n_obs / periods_per_year
    tstat = observed_sr * np.sqrt(years)
    p_single = float(norm.sf(tstat))  # one-sided P(Z > t)
    p_adj = min(max(int(n_tests), 1) * p_single, 1.0)
    t_adj = float(norm.isf(p_adj))  # back out the adjusted t-stat (-inf when p_adj == 1)
    surviving = max(t_adj / np.sqrt(years), 0.0)
    if observed_sr <= 0.0:
        return HaircutResult(0.0, 1.0, p_adj, t_adj)
    ratio = min(max(1.0 - surviving / observed_sr, 0.0), 1.0)
    return HaircutResult(float(surviving), float(ratio), p_adj, t_adj)


@dataclass(frozen=True)
class HonestyReport:
    """The anti-self-deception battery as one verdict on a return stream.

    ``naive_sharpe`` is the textbook annualized Sharpe; ``lo_sharpe`` corrects it for serial
    correlation (a trending strategy's naive number is inflated). ``psr`` is the Probabilistic
    Sharpe (P(true Sharpe > 0)); ``required_years`` is the Minimum Track Record Length for
    significance vs ``observed_years``. ``haircut_ratio`` / ``surviving_sharpe`` apply the
    Harvey-Liu haircut for the trial count. ``significant`` is True only when the Sharpe clears
    the confidence bar AND survives the multiple-testing haircut."""

    n_obs: int
    observed_years: float
    naive_sharpe: float
    lo_sharpe: float
    psr: float
    required_years: float
    haircut_ratio: float
    surviving_sharpe: float
    significant: bool


def honesty_report(
    returns: pd.Series,
    *,
    n_trials: int = 1,
    periods_per_year: int = 252,
    prob: float = 0.95,
) -> HonestyReport:
    """Run the whole "is this edge real?" battery on a return stream and return one verdict.

    Bundles :func:`lo_annualized_sharpe`, :func:`probabilistic_sharpe_ratio`,
    :func:`minimum_track_record_length` and :func:`haircut_sharpe` (the workflow
    ``research/grinold_pipeline_e2e.py`` runs by hand) into a :class:`HonestyReport`. ``n_trials``
    is how many configurations were tried (the multiple-testing count); ``prob`` is the confidence
    bar. ``significant`` requires the Probabilistic Sharpe to clear ``prob`` *and* the Sharpe to
    survive the Harvey-Liu haircut at ``n_trials``. A degenerate / constant series is reported as
    not significant rather than raising."""
    r = returns.dropna()
    n = len(r)
    sd = float(r.std(ddof=1)) if n >= 2 else 0.0
    years = n / periods_per_year
    if n < 2 or sd <= 0.0 or r.nunique() <= 1:
        return HonestyReport(n, years, 0.0, 0.0, 0.0, float("inf"), 1.0, 0.0, False)
    naive = float(r.mean()) / sd * np.sqrt(periods_per_year)
    psr = probabilistic_sharpe_ratio(naive, n, periods_per_year=periods_per_year)
    required = (
        minimum_track_record_length(naive, prob=prob, periods_per_year=periods_per_year)
        / periods_per_year
    )
    hc = haircut_sharpe(naive, n_obs=n, n_tests=n_trials, periods_per_year=periods_per_year)
    significant = bool(psr >= prob and hc.haircut_sharpe > 0.0)
    return HonestyReport(
        n_obs=n,
        observed_years=years,
        naive_sharpe=naive,
        lo_sharpe=lo_annualized_sharpe(r, periods_per_year),
        psr=psr,
        required_years=required,
        haircut_ratio=hc.haircut_ratio,
        surviving_sharpe=hc.haircut_sharpe,
        significant=significant,
    )


def minimum_track_record_length(
    sr: float,
    sr_benchmark: float = 0.0,
    *,
    prob: float = 0.95,
    skew: float = 0.0,
    kurt: float = 3.0,
    periods_per_year: float = 252.0,
) -> float:
    """Minimum Track Record Length (Bailey & López de Prado) — the PSR inverted for sample length.

    The number of observations a track record needs before its (annualized) Sharpe ``sr`` is
    statistically above ``sr_benchmark`` at confidence ``prob``, given the returns' ``skew`` and
    ``kurt``. The inverse of :func:`probabilistic_sharpe_ratio`: plug this length back in and the
    PSR equals ``prob`` exactly. ``sr <= sr_benchmark`` returns ``inf`` (never significant); a
    higher Sharpe needs a shorter record, while negative skew or fatter tails need a longer one.

    Distinct from :func:`minimum_backtest_length`, which is driven by the *number of trials* (a
    multiple-testing hurdle); this is single-strategy significance against a benchmark."""
    if sr <= sr_benchmark:
        return float("inf")
    # de-annualize on the caller's calendar, matching probabilistic_sharpe_ratio
    srp = sr / np.sqrt(periods_per_year)
    bp = sr_benchmark / np.sqrt(periods_per_year)
    z = float(norm.ppf(prob))
    variance_term = 1.0 - skew * srp + (kurt - 1.0) / 4.0 * srp**2
    return float(1.0 + variance_term * (z / (srp - bp)) ** 2)


def sharpe_annualization_factor(returns: pd.Series, q: int) -> float:
    """Lo's (2002) serial-correlation-aware Sharpe annualization factor ``eta(q)``.

    ``eta(q) = q / sqrt(q + 2 * sum_{k=1}^{q-1} (q-k) rho_k)``, where ``rho_k`` are the sample
    autocorrelations of ``returns``. Multiplying a per-period Sharpe by ``eta(q)`` gives the
    annualized Sharpe *correctly* under autocorrelation — unlike the naive ``sqrt(q)``, which
    assumes i.i.d. returns. Positive autocorrelation (a persistent/trending strategy) makes
    ``eta(q) < sqrt(q)`` (the q-period variance exceeds ``q`` times the single-period variance, so
    the naive number overstates the Sharpe); negative autocorrelation makes it larger. Reduces to
    ``sqrt(q)`` for i.i.d. returns and to ``1`` at ``q = 1``. (It estimates ``q-1`` autocorrelations,
    so use a sample with ``n >> q``; for large ``q`` on a short sample the estimate is noisy.)"""
    x = returns.dropna().to_numpy(dtype=float)
    n = x.size
    if n < 2 or q < 1:
        return float("nan")
    xc = x - x.mean()
    c0 = float(xc @ xc)
    if c0 <= 0.0:
        return float("nan")
    acc = 0.0
    for k in range(1, q):
        if k >= n:
            break
        rho_k = float(xc[:-k] @ xc[k:]) / c0
        acc += (q - k) * rho_k
    denom = max(q + 2.0 * acc, 1e-12)  # = Var(q-sum)/Var(single); guard sample negativity
    return float(q / np.sqrt(denom))


def lo_annualized_sharpe(returns: pd.Series, q: int) -> float:
    """Annualized Sharpe corrected for serial correlation (Lo 2002): per-period Sharpe times
    :func:`sharpe_annualization_factor`. ``q`` is the number of periods per year (e.g. 252 for
    daily, 12 for monthly). ``NaN`` for a constant / degenerate return series."""
    x = returns.dropna()
    if len(x) < 2 or x.nunique() <= 1:  # constant series -> undefined Sharpe
        return float("nan")
    sd = float(x.std(ddof=1))
    if sd <= 0.0:
        return float("nan")
    periodic = float(x.mean()) / sd
    return periodic * sharpe_annualization_factor(x, q)


def minimum_backtest_length(n_trials: int, sr: float, *, periods_per_year: float = 1.0) -> float:
    """Minimum backtest length (Bailey & López de Prado, "Pseudo-Mathematics…", 2014).

    Given you ran ``n_trials`` configurations and the best shows annualized Sharpe ``sr``,
    the minimum record length (in years by default) before that Sharpe stops being merely
    the *expected maximum* of ``n_trials`` null strategies. Shorter than this and an
    in-sample Sharpe of ``sr`` is exactly what overfitting ``n_trials`` looks like — even
    when the true Sharpe is zero.

    Closed form: ``minBTL = (E[max SR_N] / sr)**2`` where ``E[max SR_N]`` is the expected
    maximum annualized Sharpe of ``n_trials`` unit-std null trials (:func:`expected_max_sharpe`
    with ``trials_sr_std=1``). Returns ``inf`` for a non-positive Sharpe (no finite record makes
    it non-spurious). Pass ``periods_per_year`` to get the answer in observations (e.g. 252)
    instead of years.

    **This is the 2014 paper's rule of thumb, not the length THIS repo's gate demands.** It
    assumes unit trial dispersion and never consults the PSR, so it understates
    :func:`deflated_sharpe_gate`'s actual requirement by 2.4x (386 trials) to 17x (1 trial) —
    use :func:`minimum_gate_length` when the question is "would our gate have certified this?".
    """
    if sr <= 0.0:
        return float("inf")
    benchmark = expected_max_sharpe(n_trials, 1.0)
    return float((benchmark / sr) ** 2 * periods_per_year)


def breakeven_sharpe(
    n_trials: int, n_obs: int, *, min_prob: float = 0.95, periods_per_year: int = 252
) -> float:
    """The raw annualized Sharpe a strategy needs to CLEAR the Deflated Sharpe gate at this
    `n_trials` / `n_obs`. The inverse of the gate: 'how much signal would it have taken?'."""
    if n_obs < 2:
        return float("inf")
    trials_sr_std = float(np.sqrt(periods_per_year / n_obs))
    benchmark = expected_max_sharpe(n_trials, trials_sr_std)
    # PSR is monotonic in sr: 0.5 at sr==benchmark, -> 1 above. Bracket and solve.
    ppy = float(periods_per_year)
    # The bracket must scale with the calendar: at intraday cadences the annualized Sharpe that
    # clears the gate can sit far above benchmark+10 (a 1-minute benchmark is already ~1.1).
    hi = benchmark + 10.0 * max(1.0, np.sqrt(ppy / 252.0))
    if probabilistic_sharpe_ratio(hi, n_obs, benchmark, periods_per_year=ppy) < min_prob:
        # PSR saturates below min_prob at this sample length (e.g. n_obs == 2): no finite
        # Sharpe clears the gate, so the breakeven is unreachable rather than a bracket error.
        return float("inf")
    f = lambda sr: (  # noqa: E731
        probabilistic_sharpe_ratio(sr, n_obs, benchmark, periods_per_year=ppy) - min_prob
    )
    return float(brentq(f, benchmark, hi))


def minimum_gate_length(
    n_trials: int,
    sr: float,
    *,
    min_prob: float = 0.95,
    periods_per_year: int = 252,
    skew: float = 0.0,
    kurt: float = 3.0,
    max_years: float = 500.0,
) -> float:
    """Observations of track record this Sharpe needs to CLEAR :func:`deflated_sharpe_gate`.

    The exact inverse of the gate for sample length, and the third leg of the triangle whose
    other two are :func:`max_trials` (solves for N) and :func:`breakeven_sharpe` (solves for SR).
    Unlike :func:`minimum_backtest_length` — the 2014 closed form, which assumes unit trial
    dispersion and never evaluates the PSR — this solves the gate's own condition, including the
    feedback that makes it a fixed point rather than a formula: the expected-max benchmark is
    built from ``sqrt(periods_per_year / n_obs)``, so lengthening the record lowers the bar at the
    same time as it sharpens the estimate. Lengthening a record therefore buys evidence twice.

    Why this number is the one that matters for research planning: it prices **search discipline
    in years of data**. At Sharpe 0.85 the gate wants ~6.5 years for a single pre-registered
    hypothesis, ~15 years at 12 trials, ~19 at 30, and ~30 at 386 — so a wide battery can demand
    more history than the asset class *has*, and its REJECTs then say nothing about the signal.
    ``inf`` when no record within ``max_years`` suffices (including any ``sr <= 0``).

    Negative skew and fat tails lengthen the requirement; positive skew shortens it, which is why
    a trend-following payoff shape clears this gate on less data than a premium-selling one.

    The contract is the *smallest* whole number of observations that clears the gate: this many
    pass, one fewer does not. The condition is a step function (the PSR counts whole observations)
    and monotone in length, so it is solved by integer bisection — a continuous root-finder lands
    inside a flat step and rounds to the wrong side of the crossing.
    """
    if sr <= 0.0:
        return float("inf")
    ppy = float(periods_per_year)

    def prob_at(n_obs: int) -> float:
        benchmark = expected_max_sharpe(n_trials, float(np.sqrt(ppy / n_obs)))
        return probabilistic_sharpe_ratio(sr, n_obs, benchmark, skew, kurt, periods_per_year=ppy)

    lo, hi = 30, int(max_years * ppy)
    if prob_at(hi) < min_prob:
        return float("inf")
    if prob_at(lo) >= min_prob:
        return float(lo)
    while hi - lo > 1:  # invariant: prob_at(lo) < min_prob <= prob_at(hi)
        mid = (lo + hi) // 2
        if prob_at(mid) >= min_prob:
            hi = mid
        else:
            lo = mid
    return float(hi)


def max_trials(
    sr: float,
    n_obs: int,
    *,
    min_prob: float = 0.95,
    periods_per_year: int = 252,
    cap: int = 100_000,
) -> int:
    """The most trials a Sharpe of `sr` can survive and still clear the gate — i.e. how much
    searching this signal can afford. 0 means it fails even one honest look."""
    if n_obs < 2:
        return 0
    trials_sr_std = float(np.sqrt(periods_per_year / n_obs))
    n = 0
    while n < cap:
        benchmark = expected_max_sharpe(n + 1, trials_sr_std)
        if (
            probabilistic_sharpe_ratio(sr, n_obs, benchmark, periods_per_year=periods_per_year)
            < min_prob
        ):
            return n
        n += 1
    return n
