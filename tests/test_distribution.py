"""
Unit tests for Dirichlet stochastic amount splitting and Gaussian timing generator.
"""
from decimal import Decimal
import pytest

from backend.distribution import (
    generate_random_distribution_shares,
    split_btc_amount_randomly,
    calculate_gaussian_delay,
)
from backend.crypto_client import btc_to_satoshis


def test_dirichlet_distribution_shares():
    shares = generate_random_distribution_shares(count=5, min_pct=Decimal("0.05"))
    assert len(shares) == 5
    assert sum(shares) == Decimal("1.00000000")
    for share in shares:
        assert share >= Decimal("0.05")


def test_split_btc_amount_randomly_exact_satoshis():
    destinations = [f"bc1q_dest_{i}" for i in range(5)]
    test_amounts = [
        Decimal("1.00000000"),
        Decimal("0.12345678"),
        Decimal("0.00500000"),
        Decimal("25.99999999"),
    ]

    for total in test_amounts:
        dist = split_btc_amount_randomly(total, destinations, min_pct=Decimal("0.05"))
        assert len(dist) == 5

        # Check that all addresses received positive non-zero amounts
        for addr, amt in dist.items():
            assert amt > Decimal("0")

        # Sum of satoshis must match EXACTLY
        total_sats = btc_to_satoshis(total)
        dist_sats = sum(btc_to_satoshis(amt) for amt in dist.values())
        assert dist_sats == total_sats


def test_gaussian_delay_bounds():
    from backend.config import TimingConfig
    cfg = TimingConfig(
        enabled=True,
        mean_delay_seconds=10.0,
        std_dev_delay_seconds=2.0,
        min_delay_seconds=5.0,
        max_delay_seconds=20.0,
    )

    for _ in range(50):
        delay = calculate_gaussian_delay(cfg)
        assert 5.0 <= delay <= 20.0
