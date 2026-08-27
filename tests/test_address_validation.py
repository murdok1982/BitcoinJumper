"""
Unit tests for Bitcoin and Monero strict address validations.
"""
import pytest
from backend.crypto_client import validate_bitcoin_address, validate_monero_address


def test_bitcoin_address_validation():
    # Valid Native SegWit (Bech32)
    valid_bech32 = "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"
    is_valid, addr_type, err = validate_bitcoin_address(valid_bech32, "mainnet")
    assert is_valid is True
    assert "Bech32" in addr_type

    # Valid Taproot (Bech32m)
    valid_taproot = "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqzk5jj0"
    is_valid, addr_type, err = validate_bitcoin_address(valid_taproot, "mainnet")
    assert is_valid is True
    assert "Taproot" in addr_type

    # Valid Legacy P2PKH
    valid_p2pkh = "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2"
    is_valid, addr_type, err = validate_bitcoin_address(valid_p2pkh, "mainnet")
    assert is_valid is True
    assert "P2PKH" in addr_type

    # Valid Nested SegWit P2SH
    valid_p2sh = "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"
    is_valid, addr_type, err = validate_bitcoin_address(valid_p2sh, "mainnet")
    assert is_valid is True
    assert "P2SH" in addr_type

    # Malformed addresses
    is_valid, _, err = validate_bitcoin_address("bc1q_bad_checksum_12345", "mainnet")
    assert is_valid is False

    is_valid, _, err = validate_bitcoin_address("1InvalidBase58CharsIOl", "mainnet")
    assert is_valid is False

    is_valid, _, err = validate_bitcoin_address("", "mainnet")
    assert is_valid is False


def test_monero_address_validation():
    # Valid Standard Monero Mainnet Address
    valid_xmr_std = "44AFFq5AxmUCbvYeoUMBk5eHYdrAhjv3AeALBQ7uDJqMHgYfY9bCtmYCsRFedz5xQWgffRKyK9UhM4EDUpBQSo91424CrzH"
    is_valid, addr_type, err = validate_monero_address(valid_xmr_std, "mainnet")
    assert is_valid is True
    assert "Standard" in addr_type

    # Valid Monero Subaddress (starts with 8)
    valid_xmr_sub = "888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkRxbANsAnjyPbb3iQ1YBRk1UXCDUsiKc9dhwMVgN5S9cQUiyoogDavup3H"
    is_valid, addr_type, err = validate_monero_address(valid_xmr_sub, "mainnet")
    assert is_valid is True
    assert "Subaddress" in addr_type

    # Malformed Monero address (wrong length / invalid prefix)
    is_valid, _, err = validate_monero_address("44ShortAddress", "mainnet")
    assert is_valid is False

    is_valid, _, err = validate_monero_address("1NotMoneroAddressAtAll", "mainnet")
    assert is_valid is False
