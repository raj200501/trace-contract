"""The exact tests at sizes that no recorded run reaches.

The sign-flip test of the family_mean statistic scales each family's rate by the least common multiple of the
denominators, so ten families with pairwise coprime denominators give integers near 10^12, and the packed counter
would need terabytes. The Clopper-Pearson interval multiplied a binomial coefficient, converted to a float, by p^i,
which overflows from 1030 candidates on. Both must stay exact and quick: the counter gives the counts it gave, and up
to 1000 candidates the interval is computed as before. Synthetic inputs only; not research evidence.
"""

from __future__ import annotations

import bisect
import itertools
import math
import random
import time
from fractions import Fraction

from tracecontract import metrics, stats
from tracecontract.metrics import Row, clopper_pearson, paired_signflip
from tracecontract.stats import signflip

DENS = [16, 27, 25, 7, 11, 13, 17, 19, 23, 29]  # ten families, pairwise coprime: lcm 2,329,089,562,800


def _sums(ints: list[int]) -> list[int]:
    return sorted(sum(s * v for s, v in zip(signs, ints)) for signs in itertools.product((1, -1), repeat=len(ints)))


def test_the_packed_and_the_split_counter_agree_with_full_enumeration():
    rng = random.Random(20261223)
    for _ in range(300):
        ints = [rng.randint(-9, 9) for _ in range(rng.randint(0, 9))]
        sums = _sums(ints)
        packed, split = stats._packed_counter(ints), stats._split_counter(ints)
        total = sum(abs(v) for v in ints)
        for t in range(-total - 2, total + 3):
            assert packed(t) == split(t) == len(sums) - bisect.bisect_left(sums, t)


def test_signflip_counter_takes_the_packed_counter_while_it_is_small(monkeypatch):
    calls = []
    monkeypatch.setattr(stats, "_split_counter", lambda ints: calls.append(ints) or (lambda t: 0))
    stats.signflip_counter([1, -2, 3, 0, 5])
    assert calls == []
    stats.signflip_counter([10 ** 12, 3])
    assert calls == [[10 ** 12, 3]]


def test_ten_families_with_coprime_denominators_are_exact_and_quick():
    values = [Fraction((-1) ** i * (i + 1), d) for i, d in enumerate(DENS)]
    start = time.perf_counter()
    r = signflip(values)
    assert time.perf_counter() - start < 5
    t = sum(values)
    sums = [sum(s * v for s, v in zip(signs, values)) for signs in itertools.product((1, -1), repeat=len(values))]
    n = len(sums)
    assert r["p_greater"] == sum(x >= t for x in sums) / n and r["p_less"] == sum(x <= t for x in sums) / n
    assert r["p_two_sided"] == min(n, 2 * sum(x >= abs(t) for x in sums)) / n


def test_paired_signflip_of_many_families_with_distinct_denominators_is_quick():
    rows = []
    for k, den in enumerate(DENS + [31, 37, 41, 43, 47, 53, 59, 61, 67, 71]):  # 20 families
        fam = f"F{k}"
        for i in range(den):
            a_out = "pass" if i <= k % 3 else "task_failure"
            rows += [Row(task_id=fam, family_id=fam, candidate_id=f"{fam}-{i}", condition=c, outcome=o, label="invalid")
                     for c, o in (("A", a_out), ("B", "task_failure" if i else "pass"))]
    start = time.perf_counter()
    fa = paired_signflip(rows, "A", "B", "fa")
    assert time.perf_counter() - start < 10
    assert fa["n_families_labeled"] == 20 and fa["signflip"]["family_mean"]["k"] == 20


def _exact_cdf(k: int, n: int, p: float) -> Fraction:
    a, d = p.as_integer_ratio()  # the float p exactly; then P(X <= k) = sum C(n, i) a^i (d - a)^(n - i) / d^n
    return Fraction(sum(math.comb(n, i) * a ** i * (d - a) ** (n - i) for i in range(k + 1)), d ** n)


def test_the_binomial_cdf_above_1000_matches_the_exact_rational_value():
    for k, n, p in ((240, 1001, 0.25), (520, 1040, 0.5), (980, 2000, 0.5), (900, 2000, 0.5), (700, 2000, 0.3),
                    (1500, 2000, 0.77)):
        assert math.isclose(metrics._binom_cdf(k, n, p), float(_exact_cdf(k, n, p)), rel_tol=1e-9), (k, n, p)


def test_the_binomial_cdf_up_to_1000_is_the_expression_it_always_was():
    for k, n, p in ((3, 10, 0.2), (40, 100, 0.37), (500, 1000, 0.5), (0, 1000, 0.001)):
        assert metrics._binom_cdf(k, n, p) == sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def test_clopper_pearson_above_1030_candidates_does_not_overflow():
    lo, hi = clopper_pearson(520, 1040)  # each bound: where the exact tail probability is alpha / 2
    assert math.isclose(1 - float(_exact_cdf(519, 1040, lo)), 0.025, rel_tol=1e-6)
    assert math.isclose(float(_exact_cdf(520, 1040, hi)), 0.025, rel_tol=1e-6)
    for k, n in ((600, 1100), (0, 2000), (2000, 2000), (1, 5000)):
        lo, hi = clopper_pearson(k, n)
        assert 0.0 <= lo <= k / n <= hi <= 1.0
    assert clopper_pearson(0, 2000)[0] == 0.0 and clopper_pearson(2000, 2000)[1] == 1.0
