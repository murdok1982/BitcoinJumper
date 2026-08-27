"""
Configuration Management for Bitcoin-Monero Privacy Jumper.
Centralizes all settings, Tor ports, RPC credentials, and cryptographic parameters.
"""
from dataclasses import dataclass, field
from decimal import Decimal
import os
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("JUMPER_DATA_DIR", BASE_DIR / ".secure_data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class TorConfig:
    """Tor SOCKS5 proxy and control connection parameters."""
    socks_host: str = "127.0.0.1"
    socks_port: int = 9050
    control_host: str = "127.0.0.1"
    control_port: int = 9051
    control_password: Optional[str] = None
    enforce_tor: bool = True
    circuit_isolation_per_step: bool = True
    killswitch_enabled: bool = True
    heartbeat_interval_seconds: float = 2.0

    @property
    def socks_url(self) -> str:
        return f"socks5h://{self.socks_host}:{self.socks_port}"


@dataclass
class BitcoinConfig:
    """Bitcoin Core (bitcoind) RPC and node configuration."""
    rpc_host: str = "127.0.0.1"
    rpc_port: int = 8332
    rpc_user: str = "bitcoinrpc"
    rpc_password: str = "secretpassword"
    wallet_name: str = "jumper_ephemeral"
    network: str = "mainnet"  # 'mainnet', 'testnet', 'regtest'
    min_confirmations: int = 1
    fallback_fee_sat_per_byte: int = 15


@dataclass
class MoneroConfig:
    """Monero Daemon (monerod) and Wallet RPC configuration."""
    daemon_host: str = "127.0.0.1"
    daemon_port: int = 18081
    wallet_rpc_host: str = "127.0.0.1"
    wallet_rpc_port: int = 18082
    rpc_user: str = "monerorpc"
    rpc_password: str = "secretpassword"
    network: str = "mainnet"  # 'mainnet', 'stagenet', 'testnet'
    required_unlock_confirmations: int = 10  # Monero RingCT standard


@dataclass
class SwapConfig:
    """Atomic swap and non-custodial DEX configuration."""
    provider_type: str = "simulation"  # 'simulation', 'atomic_swap', 'tor_dex'
    atomic_swap_cli_path: str = "swap"
    atomic_swap_rendezvous_point: str = ""
    tor_dex_endpoint: str = "http://swapserviceonionaddress.onion/api/v1"
    rate_tolerance_pct: Decimal = Decimal("2.0")


@dataclass
class TimingConfig:
    """Gaussian randomized delay parameters for anti-timing correlation."""
    enabled: bool = True
    mean_delay_seconds: float = 12.0
    std_dev_delay_seconds: float = 4.0
    min_delay_seconds: float = 3.0
    max_delay_seconds: float = 60.0


@dataclass
class SecurityConfig:
    """Encryption, memory wiping, and state ledger settings."""
    state_file_path: Path = DATA_DIR / "state.enc"
    argon2_time_cost: int = 3
    argon2_memory_cost_kib: int = 65536  # 64 MiB
    argon2_parallelism: int = 2
    salt_bytes: int = 16
    key_bytes: int = 32  # 256-bit AES
    nonce_bytes: int = 12  # GCM standard 96-bit nonce


@dataclass
class AppConfig:
    """Master Application Configuration."""
    app_name: str = "Bitcoin-Monero Privacy Jumper"
    version: str = "1.0.0"
    server_host: str = "127.0.0.1"
    server_port: int = 8765
    simulation_mode: bool = True  # Default to simulation mode for safety

    # Exact decimal percentages for Step 3
    xmr_external_fee_pct: Decimal = Decimal("0.030000000000")  # 3%
    xmr_internal_hop_pct: Decimal = Decimal("0.970000000000")  # 97%

    # Sub-configurations
    tor: TorConfig = field(default_factory=TorConfig)
    bitcoin: BitcoinConfig = field(default_factory=BitcoinConfig)
    monero: MoneroConfig = field(default_factory=MoneroConfig)
    swap: SwapConfig = field(default_factory=SwapConfig)
    timing: TimingConfig = field(default_factory=TimingConfig)
    security: SecurityConfig = field(default_factory=SecurityConfig)


# Global configuration instance
CONFIG = AppConfig()
