"""
Unit tests for cryptographic mathematical precision and lossless Decimal conversions.
"""
from decimal import Decimal
import pytest

from backend.crypto_client import (
    btc_to_satoshis,
    satoshis_to_btc,
    xmr_to_piconeros,
    piconeros_to_xmr,
    calculate_xmr_split,
)


def test_btc_satoshi_conversions():
    # 1 BTC = 100,000,000 Satoshis
    assert btc_to_satoshis(Decimal("1.0")) == 100_000_000
    assert btc_to_satoshis(Decimal("0.00000001")) == 1
    assert btc_to_satoshis(Decimal("0.12345678")) == 12_345_678

    assert satoshis_to_btc(100_000_000) == Decimal("1.00000000")
    assert satoshis_to_btc(1) == Decimal("0.00000001")
    assert satoshis_to_btc(12_345_678) == Decimal("0.12345678")


def test_xmr_piconero_conversions():
    # 1 XMR = 1,000,000,000,000 PicoMoneros (10^12)
    assert xmr_to_piconeros(Decimal("1.0")) == 1_000_000_000_000
    assert xmr_to_piconeros(Decimal("0.000000000001")) == 1
    assert xmr_to_piconeros(Decimal("5.123456789012")) == 5_123_456_789_012

    assert piconeros_to_xmr(1_000_000_000_000) == Decimal("1.000000000000")
    assert piconeros_to_xmr(1) == Decimal("0.000000000001")
    assert piconeros_to_xmr(5_123_456_789_012) == Decimal("5.123456789012")


def test_xmr_3_percent_split_invariant():
    """Verifies that 3% fee + 97% hop sums EXACTLY to original balance without loss."""
    test_cases = [
        Decimal("100.000000000000"),
        Decimal("1.000000000000"),
        Decimal("0.123456789012"),
        Decimal("0.000000000003"),
        Decimal("99999.999999999999"),
        Decimal("15.789123456789"),
    ]

    for total in test_cases:
        fee, hop = calculate_xmr_split(total)
        assert fee + hop == total
        assert fee >= Decimal("0")
        assert hop > Decimal("0")
        if total >= Decimal("0.0001"):
            # Fee should be approximately 3%
            assert abs((fee / total) - Decimal("0.03")) < Decimal("0.0001")
