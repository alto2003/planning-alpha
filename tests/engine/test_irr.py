from datetime import date

import pytest

from planning_alpha.engine.irr import annualise, irr, npv, xirr


def test_simple_irr() -> None:
    assert irr([-100, 110]).rate == pytest.approx(0.10, abs=1e-10)


def test_irr_zeroes_npv() -> None:
    cf = [-1000, 200, 300, 400, 500]
    rate = irr(cf).rate
    assert rate is not None
    assert npv(rate, cf) == pytest.approx(0, abs=1e-6)


def test_no_sign_change_gives_none() -> None:
    result = irr([100, 50, 25])
    assert result.rate is None
    assert "sign" in result.reason


def test_all_negative_gives_none() -> None:
    assert irr([-100, -50]).rate is None


def test_two_roots_are_flagged() -> None:
    # -100 + 230/(1+r) - 132/(1+r)^2 = 0 has roots r = 10% and r = 20%.
    result = irr([-100, 230, -132])
    assert not result.unique
    assert result.rate == pytest.approx(0.10, abs=1e-9)  # nearest zero


def test_large_loss_is_found() -> None:
    assert irr([-100, 5]).rate == pytest.approx(-0.95, abs=1e-6)


def test_annualise() -> None:
    assert annualise(0.01, 12) == pytest.approx(1.01**12 - 1)
    assert annualise(None, 12) is None


def test_xirr_one_year() -> None:
    result = xirr([date(2025, 1, 1), date(2026, 1, 1)], [-100, 110])
    assert result.rate == pytest.approx(0.10, abs=1e-9)


def test_xirr_matches_excel_example() -> None:
    # Microsoft's documented XIRR example returns 0.373362535.
    dates = [
        date(2008, 1, 1),
        date(2008, 3, 1),
        date(2008, 10, 30),
        date(2009, 2, 15),
        date(2009, 4, 1),
    ]
    flows = [-10000, 2750, 4250, 3250, 2750]
    assert xirr(dates, flows).rate == pytest.approx(0.373362535, abs=1e-7)


def test_xirr_length_mismatch() -> None:
    with pytest.raises(ValueError, match="length"):
        xirr([date(2025, 1, 1)], [-1, 2])
