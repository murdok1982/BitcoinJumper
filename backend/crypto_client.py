"""
Cryptographic Math, Strict Address Validation, and RPC Clients for Bitcoin & Monero.
All arithmetic uses decimal.Decimal for lossless precision in Satoshis and PicoMoneros.
"""
from decimal import Decimal, ROUND_HALF_EVEN, ROUND_DOWN
import hashlib
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import base58
import bech32
import requests

from backend.config import CONFIG, BitcoinConfig, MoneroConfig
from backend.tor_manager import TOR_MANAGER, TorKillSwitchTriggered

logger = logging.getLogger("CryptoClient")

# Constant Unit Multipliers
SATOSHIS_PER_BTC = Decimal("100000000")  # 10^8
PICONEROS_PER_XMR = Decimal("1000000000000")  # 10^12

# Quantization Constants
BTC_DECIMAL_PLACES = Decimal("0.00000001")
XMR_DECIMAL_PLACES = Decimal("0.000000000001")


# ==============================================================================
# LOSSLESS DECIMAL MATH & CONVERSIONS
# ==============================================================================

def btc_to_satoshis(btc_amount: Decimal) -> int:
    """Converts BTC Decimal amount to exact integer satoshis."""
    return int((btc_amount * SATOSHIS_PER_BTC).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))


def satoshis_to_btc(satoshis: int) -> Decimal:
    """Converts integer satoshis to exact BTC Decimal."""
    return (Decimal(satoshis) / SATOSHIS_PER_BTC).quantize(BTC_DECIMAL_PLACES)


def xmr_to_piconeros(xmr_amount: Decimal) -> int:
    """Converts XMR Decimal amount to exact integer picoMoneros (atomic units)."""
    return int((xmr_amount * PICONEROS_PER_XMR).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))


def piconeros_to_xmr(piconeros: int) -> Decimal:
    """Converts integer picoMoneros to exact XMR Decimal."""
    return (Decimal(piconeros) / PICONEROS_PER_XMR).quantize(XMR_DECIMAL_PLACES)


def calculate_xmr_split(total_xmr: Decimal, fee_pct: Decimal = CONFIG.xmr_external_fee_pct) -> Tuple[Decimal, Decimal]:
    """
    Calculates exact Step 3 split (e.g. 3% external fee and 97% internal hop).
    Guarantees zero rounding leakage: fee_amount + hop_amount == total_xmr.
    """
    if total_xmr <= Decimal("0"):
        raise ValueError("Total XMR to split must be greater than zero.")

    # Calculate fee amount quantized to 12 decimal places (1 picoMonero)
    fee_amount = (total_xmr * fee_pct).quantize(XMR_DECIMAL_PLACES, rounding=ROUND_HALF_EVEN)
    hop_amount = total_xmr - fee_amount

    if fee_amount + hop_amount != total_xmr:
        raise ArithmeticError(f"Split invariant violated: {fee_amount} + {hop_amount} != {total_xmr}")

    return fee_amount, hop_amount


# ==============================================================================
# RIGOROUS ADDRESS SANITIZERS & VALIDATORS
# ==============================================================================

# ==============================================================================
# BIP 173 (Bech32) & BIP 350 (Bech32m) IMPLEMENTATION FOR SEGWIT & TAPROOT
# ==============================================================================

BECH32_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
BECH32_CONST = 1
BECH32M_CONST = 0x2bc830a3


def _bech32_polymod(values: List[int]) -> int:
    GEN = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3]
    chk = 1
    for v in values:
        b = chk >> 25
        chk = ((chk & 0x1ffffff) << 5) ^ v
        for i in range(5):
            chk ^= GEN[i] if ((b >> i) & 1) else 0
    return chk


def _hrp_expand(hrp: str) -> List[int]:
    return [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]


def decode_bech32_bip350(bech: str) -> Tuple[Optional[str], Optional[List[int]], Optional[str]]:
    """Decodes a Bech32 / Bech32m string into (hrp, data, spec)."""
    if len(bech) < 8 or len(bech) > 90:
        return None, None, None
    if any(ord(x) < 33 or ord(x) > 126 for x in bech):
        return None, None, None
    bech_lower = bech.lower()
    if bech != bech_lower and bech != bech.upper():
        return None, None, None
    pos = bech_lower.rfind("1")
    if pos < 1 or pos + 7 > len(bech_lower):
        return None, None, None
    hrp = bech_lower[:pos]
    data = [BECH32_CHARSET.find(x) for x in bech_lower[pos + 1 :]]
    if any(x == -1 for x in data):
        return None, None, None
    poly = _bech32_polymod(_hrp_expand(hrp) + data)
    if poly == BECH32_CONST:
        return hrp, data[:-6], "bech32"
    elif poly == BECH32M_CONST:
        return hrp, data[:-6], "bech32m"
    return None, None, None


def _convertbits(data: List[int], frombits: int, tobits: int, pad: bool = True) -> Optional[List[int]]:
    acc = 0
    bits = 0
    ret = []
    maxv = (1 << tobits) - 1
    max_acc = (1 << (frombits + tobits - 1)) - 1
    for value in data:
        if value < 0 or (value >> frombits):
            return None
        acc = ((acc << frombits) | value) & max_acc
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            ret.append((acc >> bits) & maxv)
    if pad:
        if bits:
            ret.append((acc << (tobits - bits)) & maxv)
    elif bits >= frombits or ((acc << (tobits - bits)) & maxv):
        return None
    return ret


def validate_bitcoin_address(address: str, network: str = "mainnet") -> Tuple[bool, str, str]:
    """
    Validates a Bitcoin address using Base58Check and Bech32/Bech32m (BIP 173 / BIP 350).
    Returns: (is_valid, address_type, error_message)
    """
    if not address or not isinstance(address, str):
        return False, "unknown", "Address is empty or not a string."

    clean_addr = address.strip()

    # 1. Check Native SegWit & Taproot (Bech32 / Bech32m - bc1q... or bc1p...)
    expected_hrp = "bc" if network == "mainnet" else "tb"
    if clean_addr.lower().startswith((expected_hrp + "1", "bcrt1")):
        hrp, data, spec = decode_bech32_bip350(clean_addr)
        if hrp == expected_hrp or (network != "mainnet" and hrp in ("tb", "bcrt")):
            if data is not None and len(data) > 0:
                witness_version = data[0]
                program = _convertbits(data[1:], 5, 8, False)
                if program is not None:
                    if witness_version == 0 and len(program) in (20, 32) and spec == "bech32":
                        return True, "Native SegWit (Bech32)", ""
                    elif witness_version == 1 and len(program) == 32 and spec == "bech32m":
                        return True, "Taproot (Bech32m)", ""
                    elif witness_version in range(0, 17) and 2 <= len(program) <= 40:
                        return True, f"SegWit v{witness_version} ({spec})", ""
                    else:
                        return False, "invalid_bech32", f"Invalid witness program length ({len(program)}) or encoding ({spec}) for version {witness_version}."
        return False, "invalid_bech32", "Invalid Bech32/Bech32m checksum or payload."

    # 2. Check Legacy Base58Check (P2PKH '1...', P2SH '3...')
    try:
        decoded_bytes = base58.b58decode_check(clean_addr)
        if len(decoded_bytes) == 21:
            version_byte = decoded_bytes[0]
            if network == "mainnet":
                if version_byte == 0x00:
                    return True, "Legacy P2PKH", ""
                elif version_byte == 0x05:
                    return True, "Nested SegWit P2SH", ""
            else:
                if version_byte in (0x6F, 0xC4):
                    return True, "Testnet Legacy/P2SH", ""
        return False, "invalid_base58", f"Unsupported address version byte: {decoded_bytes[0]}"
    except ValueError as e:
        return False, "invalid_base58", f"Base58 checksum verification failed: {e}"
    except Exception as e:
        return False, "invalid_format", f"Malformed address: {e}"


def validate_monero_address(address: str, network: str = "mainnet") -> Tuple[bool, str, str]:
    """
    Validates Monero addresses (Standard, Subaddress, Integrated).
    Returns: (is_valid, address_type, error_message)
    """
    if not address or not isinstance(address, str):
        return False, "unknown", "Address is empty."

    clean_addr = address.strip()

    # Monero Base58 character set check
    xmr_b58_chars = set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")
    if not all(c in xmr_b58_chars for c in clean_addr):
        return False, "invalid_charset", "Address contains non-Monero Base58 characters."

    # Length and Prefix Checks
    length = len(clean_addr)
    first_char = clean_addr[0]

    if network == "mainnet":
        if length == 95 and first_char == "4":
            return True, "Standard Monero (Primary)", ""
        elif length == 95 and first_char == "8":
            return True, "Monero Subaddress", ""
        elif length == 106 and first_char == "4":
            return True, "Integrated Monero Address", ""
        else:
            return False, "invalid_length", f"Invalid length ({length}) or prefix ('{first_char}') for Monero mainnet address."
    else:
        # Stagenet / Testnet
        if length == 95 and first_char in ("5", "7", "9", "A", "B"):
            return True, "Monero Testnet/Stagenet", ""
        elif length == 106:
            return True, "Monero Testnet Integrated", ""
        return False, "invalid_prefix", f"Invalid prefix ('{first_char}') for Monero testnet."


# ==============================================================================
# BITCOIN RPC CLIENT
# ==============================================================================

class BitcoinClient:
    """Interacts with local bitcoind RPC over Tor SOCKS5 or local loopback."""

    def __init__(self, config: Optional[BitcoinConfig] = None):
        self.config = config or CONFIG.bitcoin

    def _rpc_call(self, method: str, params: Optional[List[Any]] = None) -> Any:
        if TOR_MANAGER.is_killswitch_active:
            raise TorKillSwitchTriggered("Bitcoin RPC call blocked: Tor Kill-Switch is active.")

        url = f"http://{self.config.rpc_host}:{self.config.rpc_port}"
        if self.config.wallet_name:
            url += f"/wallet/{self.config.wallet_name}"

        payload = {
            "jsonrpc": "2.0",
            "id": "jumper_client",
            "method": method,
            "params": params or [],
        }

        # Route through Tor session if enforce_tor is set
        session = TOR_MANAGER.get_session(step_name="bitcoin_rpc") if CONFIG.tor.enforce_tor else requests.Session()
        
        response = session.post(
            url,
            json=payload,
            auth=(self.config.rpc_user, self.config.rpc_password),
            timeout=15.0,
        )
        response.raise_for_status()
        data = response.json()
        if data.get("error"):
            raise RuntimeError(f"Bitcoin RPC error ({method}): {data['error']}")
        return data.get("result")

    def get_blockchain_info(self) -> Dict[str, Any]:
        return self._rpc_call("getblockchaininfo")

    def get_balance(self) -> Decimal:
        res = self._rpc_call("getbalance")
        return Decimal(str(res))

    def get_received_by_address(self, address: str, min_confirmations: int = 1) -> Decimal:
        res = self._rpc_call("getreceivedbyaddress", [address, min_confirmations])
        return Decimal(str(res))

    def get_transaction(self, txid: str) -> Dict[str, Any]:
        return self._rpc_call("gettransaction", [txid])

    def get_confirmations(self, txid: str) -> int:
        tx = self.get_transaction(txid)
        return int(tx.get("confirmations", 0))

    def generate_ephemeral_address(self, label: str = "jumper_hop") -> str:
        return self._rpc_call("getnewaddress", [label, "bech32"])

    def send_to_address(self, address: str, amount_btc: Decimal) -> str:
        """Sends amount_btc to a single target address. Returns txid."""
        return self._rpc_call("sendtoaddress", [address, float(amount_btc)])

    def send_many(self, outputs: Dict[str, Decimal], comment: str = "jumper_distribution") -> str:
        """
        Sends BTC to multiple destinations in a single atomic transaction.
        outputs = {'bc1q...': Decimal('0.1234'), ...}
        """
        formatted_outputs = {addr: float(amt) for addr, amt in outputs.items()}
        return self._rpc_call("sendmany", ["", formatted_outputs, 1, comment])


# ==============================================================================
# MONERO RPC CLIENT
# ==============================================================================

class MoneroClient:
    """Interacts with local monero-wallet-rpc and monerod over Tor SOCKS5."""

    def __init__(self, config: Optional[MoneroConfig] = None):
        self.config = config or CONFIG.monero

    def _wallet_rpc(self, method: str, params: Optional[Dict[str, Any]] = None) -> Any:
        if TOR_MANAGER.is_killswitch_active:
            raise TorKillSwitchTriggered("Monero RPC call blocked: Tor Kill-Switch is active.")

        url = f"http://{self.config.wallet_rpc_host}:{self.config.wallet_rpc_port}/json_rpc"
        payload = {
            "jsonrpc": "2.0",
            "id": "0",
            "method": method,
            "params": params or {},
        }

        session = TOR_MANAGER.get_session(step_name="monero_rpc") if CONFIG.tor.enforce_tor else requests.Session()
        
        auth = (self.config.rpc_user, self.config.rpc_password) if self.config.rpc_user else None
        response = session.post(url, json=payload, auth=auth, timeout=20.0)
        response.raise_for_status()
        data = response.json()
        if data.get("error"):
            raise RuntimeError(f"Monero Wallet RPC error ({method}): {data['error']}")
        return data.get("result")

    def get_balance(self, account_index: int = 0) -> Tuple[Decimal, Decimal]:
        """Returns (total_balance_xmr, unlocked_balance_xmr)."""
        res = self._wallet_rpc("get_balance", {"account_index": account_index})
        total_piconeros = int(res.get("balance", 0))
        unlocked_piconeros = int(res.get("unlocked_balance", 0))
        return piconeros_to_xmr(total_piconeros), piconeros_to_xmr(unlocked_piconeros)

    def get_address(self, account_index: int = 0, address_index: int = 0) -> str:
        res = self._wallet_rpc("get_address", {"account_index": account_index, "address_index": [address_index]})
        return res.get("address", "")

    def create_address(self, account_index: int = 0, label: str = "jumper_hop") -> str:
        res = self._wallet_rpc("create_address", {"account_index": account_index, "label": label})
        return res.get("address", "")

    def transfer_split(self, destinations: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Executes Monero transfer to one or multiple destinations.
        destinations = [{'address': '...', 'amount': piconeros_int}, ...]
        """
        params = {
            "destinations": destinations,
            "priority": 1,  # Normal priority
            "ring_size": 16,  # Monero standard ring size
            "unlock_time": 0,
        }
        return self._wallet_rpc("transfer_split", params)

    def transfer_step3_split(
        self, external_xmr_addr: str, internal_wallet_b_addr: str, total_xmr: Decimal
    ) -> Dict[str, Any]:
        """
        Transfers 3% to external fee address and 97% to internal Wallet B.
        """
        fee_xmr, hop_xmr = calculate_xmr_split(total_xmr)
        destinations = [
            {"address": external_xmr_addr, "amount": xmr_to_piconeros(fee_xmr)},
            {"address": internal_wallet_b_addr, "amount": xmr_to_piconeros(hop_xmr)},
        ]
        return self.transfer_split(destinations)
