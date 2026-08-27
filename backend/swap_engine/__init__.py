"""
Cross-Chain Swap Engine Package for Bitcoin <-> Monero.
Provides polymorphic providers for Atomic Swaps, Tor DEX APIs, and Simulation mode.
"""
from backend.swap_engine.base import BaseSwapProvider
from backend.swap_engine.atomic_swap import AtomicSwapProvider
from backend.swap_engine.tor_dex import TorDexProvider
from backend.swap_engine.simulator import SimulatorSwapProvider
from backend.config import CONFIG


def get_swap_provider(provider_type: str = None) -> BaseSwapProvider:
    """Factory function returning the configured swap provider."""
    p_type = provider_type or CONFIG.swap.provider_type
    if CONFIG.simulation_mode or p_type == "simulation":
        return SimulatorSwapProvider()
    elif p_type == "atomic_swap":
        return AtomicSwapProvider()
    elif p_type == "tor_dex":
        return TorDexProvider()
    else:
        return SimulatorSwapProvider()


__all__ = [
    "BaseSwapProvider",
    "AtomicSwapProvider",
    "TorDexProvider",
    "SimulatorSwapProvider",
    "get_swap_provider",
]
