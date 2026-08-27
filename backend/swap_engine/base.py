"""
Abstract Base Class for Cross-Chain Swap Providers.
Defines unified interface for exchanging BTC <-> XMR across different underlying protocols.
"""
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Any, Dict, Optional, Tuple


class BaseSwapProvider(ABC):
    """Abstract base class for all Bitcoin <-> Monero swap providers."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable provider name."""
        pass

    @abstractmethod
    async def get_estimated_rate(self, from_currency: str, to_currency: str, amount: Decimal) -> Decimal:
        """Returns the estimated exchange rate (amount * rate = destination amount)."""
        pass

    @abstractmethod
    async def initiate_btc_to_xmr(
        self,
        amount_btc: Decimal,
        destination_xmr_address: str,
        refund_btc_address: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Initiates a swap from BTC to XMR.
        Returns dictionary with keys:
          - swap_id: str
          - deposit_btc_address: str (the address where BTC must be sent)
          - expected_xmr_amount: Decimal
          - expires_at: Optional[int]
        """
        pass

    @abstractmethod
    async def initiate_xmr_to_btc(
        self,
        amount_xmr: Decimal,
        destination_btc_address: str,
        refund_xmr_address: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Initiates a swap from XMR to BTC.
        Returns dictionary with keys:
          - swap_id: str
          - deposit_xmr_address: str (the address where XMR must be sent)
          - expected_btc_amount: Decimal
          - expires_at: Optional[int]
        """
        pass

    @abstractmethod
    async def get_swap_status(self, swap_id: str) -> Dict[str, Any]:
        """
        Polls the status of an ongoing swap.
        Returns:
          - status: 'PENDING', 'DEPOSIT_CONFIRMED', 'SWAPPING', 'COMPLETED', 'FAILED', 'REFUNDED'
          - confirmations: int
          - output_txid: Optional[str]
          - final_received_amount: Optional[Decimal]
          - error: Optional[str]
        """
        pass
