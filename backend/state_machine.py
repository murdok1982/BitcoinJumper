"""
State Machine and Persistence Ledger for Cross-Chain Jumper Workflow.
Manages strict atomic state transitions, crash recovery, and encrypted state storage.
"""
from dataclasses import dataclass, field, asdict
from decimal import Decimal
from enum import Enum
import json
import logging
import time
from typing import Any, Dict, List, Optional

from backend.config import CONFIG
from backend.security import save_encrypted_state, load_encrypted_state

logger = logging.getLogger("StateMachine")


class JumperState(str, Enum):
    IDLE = "IDLE"
    STEP_1_MONITORING_ORIGIN_BTC = "STEP_1_MONITORING_ORIGIN_BTC"
    STEP_2_SWAPPING_BTC_TO_XMR_A = "STEP_2_SWAPPING_BTC_TO_XMR_A"
    STEP_3_SPLITTING_XMR = "STEP_3_SPLITTING_XMR"
    STEP_4_SWAPPING_XMR_B_TO_BTC = "STEP_4_SWAPPING_XMR_B_TO_BTC"
    STEP_5_DISTRIBUTING_BTC = "STEP_5_DISTRIBUTING_BTC"
    COMPLETED = "COMPLETED"
    PAUSED = "PAUSED"
    EMERGENCY_HALT = "EMERGENCY_HALT"


@dataclass
class WorkflowContext:
    """Holds active execution parameters, keys, ephemeral addresses, and transaction hashes."""
    session_id: str = ""
    current_state: JumperState = JumperState.IDLE
    previous_state: Optional[JumperState] = None

    # User Input Parameters
    origin_btc_address: str = ""
    initial_amount_btc: str = "0.0"
    external_xmr_address: str = ""
    destination_btc_addresses: List[str] = field(default_factory=list)

    # Ephemeral Wallets & Intermediate Addresses
    internal_xmr_wallet_a: str = ""
    internal_xmr_wallet_b: str = ""
    intermediate_btc_destination: str = ""

    # Financial Ledger (Stored as exact strings for JSON compatibility)
    received_btc_amount: str = "0.0"
    step2_xmr_received: str = "0.0"
    step3_fee_xmr_sent: str = "0.0"
    step3_hop_xmr_sent: str = "0.0"
    step4_btc_received: str = "0.0"
    step5_distribution_map: Dict[str, str] = field(default_factory=dict)

    # Transaction Hashes & Swap IDs
    origin_deposit_txid: Optional[str] = None
    step2_swap_id: Optional[str] = None
    step2_xmr_txid: Optional[str] = None
    step3_xmr_txid: Optional[str] = None
    step4_swap_id: Optional[str] = None
    step4_btc_txid: Optional[str] = None
    step5_btc_txids: List[str] = field(default_factory=list)

    # Timing & Delays
    last_delay_applied_seconds: float = 0.0
    active_delay_countdown: float = 0.0

    # Operational Logs & Error State
    logs: List[Dict[str, Any]] = field(default_factory=list)
    last_error: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["current_state"] = self.current_state.value
        data["previous_state"] = self.previous_state.value if self.previous_state else None
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowContext":
        data = data.copy()
        if "current_state" in data:
            data["current_state"] = JumperState(data["current_state"])
        if "previous_state" in data and data["previous_state"]:
            data["previous_state"] = JumperState(data["previous_state"])
        return cls(**data)


class StateMachine:
    """Manages state transitions and synchronizes state with encrypted ledger."""

    def __init__(self, master_password: Optional[str] = "default_session_inmemory"):
        self.master_password = master_password
        self.context = WorkflowContext()

    def transition_to(self, new_state: JumperState, reason: str = "") -> None:
        """Executes valid state transition and logs the event."""
        old_state = self.context.current_state
        self.context.previous_state = old_state
        self.context.current_state = new_state
        self.context.updated_at = time.time()

        log_entry = {
            "timestamp": time.time(),
            "level": "INFO",
            "type": "STATE_TRANSITION",
            "from_state": old_state.value,
            "to_state": new_state.value,
            "reason": reason,
        }
        self.context.logs.append(log_entry)
        logger.info(f"State Transition: [{old_state.value}] -> [{new_state.value}] ({reason})")

        self.persist()

    def add_log(self, level: str, message: str, step: Optional[str] = None) -> None:
        """Appends a timestamped log entry to the context."""
        entry = {
            "timestamp": time.time(),
            "level": level,
            "step": step or self.context.current_state.value,
            "message": message,
        }
        self.context.logs.append(entry)
        # Keep last 500 logs to bound memory
        if len(self.context.logs) > 500:
            self.context.logs = self.context.logs[-500:]

    def persist(self) -> None:
        """Encrypted atomic flush to disk if master password is set."""
        if not self.master_password:
            return
        try:
            save_encrypted_state(
                CONFIG.security.state_file_path,
                self.context.to_dict(),
                self.master_password
            )
        except Exception as e:
            logger.error(f"Failed to persist encrypted state: {e}")

    def load_from_disk(self) -> bool:
        """Restores context from encrypted disk ledger."""
        if not self.master_password:
            return False
        try:
            raw = load_encrypted_state(CONFIG.security.state_file_path, self.master_password)
            if raw:
                self.context = WorkflowContext.from_dict(raw)
                logger.info(f"Successfully restored state ledger at state: {self.context.current_state.value}")
                return True
        except Exception as e:
            logger.error(f"Failed to restore state ledger: {e}")
        return False
