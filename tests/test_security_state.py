"""
Unit tests for AES-256-GCM encryption, Argon2id/Scrypt KDF, memory wiping, and state machine persistence.
"""
from decimal import Decimal
import os
from pathlib import Path
import pytest

from backend.security import (
    derive_key,
    encrypt_state_payload,
    decrypt_state_payload,
    save_encrypted_state,
    load_encrypted_state,
    wipe_memory,
)
from backend.state_machine import StateMachine, JumperState, WorkflowContext


def test_encryption_and_decryption_roundtrip(tmp_path: Path):
    pwd = "UltraSecretPassphrase123!"
    payload = {
        "session_id": "test_session_999",
        "current_state": "STEP_3_SPLITTING_XMR",
        "initial_amount_btc": "0.50000000",
        "step3_fee_xmr_sent": "0.015000000000",
        "nested": {"key": "value", "list": [1, 2, 3]},
    }

    # Encrypt
    encrypted_blob = encrypt_state_payload(payload, pwd)
    assert len(encrypted_blob) > len(str(payload))

    # Decrypt
    decrypted_data = decrypt_state_payload(encrypted_blob, pwd)
    assert decrypted_data == payload

    # Wrong password fails
    with pytest.raises(ValueError):
        decrypt_state_payload(encrypted_blob, "WrongPassword!")


def test_state_persistence_file(tmp_path: Path):
    pwd = "LedgerMasterKey!"
    state_file = tmp_path / "test_state.enc"

    sm = StateMachine(master_password=pwd)
    sm.context.session_id = "sess_001"
    sm.context.current_state = JumperState.STEP_2_SWAPPING_BTC_TO_XMR_A
    sm.context.initial_amount_btc = "1.25000000"

    # Save to disk
    save_encrypted_state(state_file, sm.context.to_dict(), pwd)
    assert state_file.exists()

    # Load back
    loaded_data = load_encrypted_state(state_file, pwd)
    restored_ctx = WorkflowContext.from_dict(loaded_data)
    assert restored_ctx.session_id == "sess_001"
    assert restored_ctx.current_state == JumperState.STEP_2_SWAPPING_BTC_TO_XMR_A
    assert restored_ctx.initial_amount_btc == "1.25000000"


def test_wipe_memory():
    buf = bytearray(b"super_sensitive_private_key_data_12345")
    assert any(b != 0 for b in buf)
    wipe_memory(buf)
    assert all(b == 0 for b in buf)
