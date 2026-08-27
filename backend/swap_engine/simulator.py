"""
High-Fidelity Simulation Swap Provider.
Allows end-to-end testing of the full 5-step privacy jumper workflow
without requiring live mainnet funds or testnet faucet tokens.
"""
import asyncio
from decimal import Decimal, ROUND_HALF_EVEN
import hashlib
import os
import time
from typing import Any, Dict, Optional

from backend.crypto_client import BTC_DECIMAL_PLACES, XMR_DECIMAL_PLACES
from backend.swap_engine.base import BaseSwapProvider


class SimulatorSwapProvider(BaseSwapProvider):
    """Simulated BTC <-> XMR swap engine with realistic rates and lifecycle states."""

    def __init__(self):
        # Baseline simulation rate: 1 BTC ≈ 420.000000000000 XMR
        self.btc_to_xmr_rate = Decimal("420.000000000000")
        self.xmr_to_btc_rate = (Decimal("1.0") / self.btc_to_xmr_rate).quantize(
            BTC_DECIMAL_PLACES, rounding=ROUND_HALF_EVEN
        )
        self._active_swaps: Dict[str, Dict[str, Any]] = {}

    @property
    def name(self) -> str:
        return "Local Simulator (Dry Run / Test Engine)"

    async def get_estimated_rate(self, from_currency: str, to_currency: str, amount: Decimal) -> Decimal:
        if from_currency.upper() == "BTC" and to_currency.upper() == "XMR":
            return self.btc_to_xmr_rate
        elif from_currency.upper() == "XMR" and to_currency.upper() == "BTC":
            return self.xmr_to_btc_rate
        return Decimal("1.0")

    def _generate_mock_address(self, currency: str) -> str:
        rand_bytes = os.urandom(20).hex()
        if currency.upper() == "BTC":
            return f"bc1qsim_{rand_bytes[:24]}"
        else:
            return f"48sim_{rand_bytes[:80]}"

    def _generate_mock_txid(self) -> str:
        return hashlib.sha256(os.urandom(32)).hexdigest()

    async def initiate_btc_to_xmr(
        self,
        amount_btc: Decimal,
        destination_xmr_address: str,
        refund_btc_address: Optional[str] = None,
    ) -> Dict[str, Any]:
        swap_id = f"sim_swap_btc2xmr_{int(time.time())}_{os.urandom(4).hex()}"
        rate = await self.get_estimated_rate("BTC", "XMR", amount_btc)
        # Apply 0.5% simulated swap fee
        net_multiplier = Decimal("0.995")
        expected_xmr = (amount_btc * rate * net_multiplier).quantize(XMR_DECIMAL_PLACES, rounding=ROUND_HALF_EVEN)
        deposit_addr = self._generate_mock_address("BTC")

        swap_data = {
            "swap_id": swap_id,
            "pair": "BTC->XMR",
            "deposit_address": deposit_addr,
            "destination_address": destination_xmr_address,
            "input_amount": amount_btc,
            "expected_output": expected_xmr,
            "status": "PENDING",
            "created_at": time.time(),
            "output_txid": None,
            "confirmations": 0,
        }
        self._active_swaps[swap_id] = swap_data

        return {
            "swap_id": swap_id,
            "deposit_btc_address": deposit_addr,
            "expected_xmr_amount": expected_xmr,
            "expires_at": int(time.time()) + 3600,
        }

    async def initiate_xmr_to_btc(
        self,
        amount_xmr: Decimal,
        destination_btc_address: str,
        refund_xmr_address: Optional[str] = None,
    ) -> Dict[str, Any]:
        swap_id = f"sim_swap_xmr2btc_{int(time.time())}_{os.urandom(4).hex()}"
        rate = await self.get_estimated_rate("XMR", "BTC", amount_xmr)
        # Apply 0.5% simulated swap fee
        net_multiplier = Decimal("0.995")
        expected_btc = (amount_xmr * rate * net_multiplier).quantize(BTC_DECIMAL_PLACES, rounding=ROUND_HALF_EVEN)
        deposit_addr = self._generate_mock_address("XMR")

        swap_data = {
            "swap_id": swap_id,
            "pair": "XMR->BTC",
            "deposit_address": deposit_addr,
            "destination_address": destination_btc_address,
            "input_amount": amount_xmr,
            "expected_output": expected_btc,
            "status": "PENDING",
            "created_at": time.time(),
            "output_txid": None,
            "confirmations": 0,
        }
        self._active_swaps[swap_id] = swap_data

        return {
            "swap_id": swap_id,
            "deposit_xmr_address": deposit_addr,
            "expected_btc_amount": expected_btc,
            "expires_at": int(time.time()) + 3600,
        }

    async def get_swap_status(self, swap_id: str) -> Dict[str, Any]:
        if swap_id not in self._active_swaps:
            return {"status": "FAILED", "error": "Swap ID not found."}

        swap = self._active_swaps[swap_id]
        elapsed = time.time() - swap["created_at"]

        # Simulate state transitions over ~6 seconds in simulation mode
        if elapsed < 2.0:
            swap["status"] = "PENDING"
            swap["confirmations"] = 0
        elif elapsed < 4.0:
            swap["status"] = "SWAPPING"
            swap["confirmations"] = 1
        else:
            swap["status"] = "COMPLETED"
            swap["confirmations"] = 6
            if not swap["output_txid"]:
                swap["output_txid"] = self._generate_mock_txid()

        return {
            "status": swap["status"],
            "confirmations": swap["confirmations"],
            "output_txid": swap.get("output_txid"),
            "final_received_amount": swap["expected_output"] if swap["status"] == "COMPLETED" else None,
            "error": None,
        }
