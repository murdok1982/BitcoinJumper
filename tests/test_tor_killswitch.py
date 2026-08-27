"""
Unit tests for Tor circuit management and emergency Kill-Switch mechanism.
"""
import pytest

from backend.tor_manager import TorManager, TorKillSwitchTriggered
from backend.config import TorConfig


def test_tor_killswitch_activation_and_blocking():
    cfg = TorConfig(
        socks_host="127.0.0.1",
        socks_port=9050,
        killswitch_enabled=True,
    )
    tm = TorManager(cfg)

    # By default, killswitch is inactive
    assert tm.is_killswitch_active is False

    # Trigger killswitch
    callback_fired = False

    def on_ks(reason: str):
        nonlocal callback_fired
        callback_fired = True

    tm.register_killswitch_callback(on_ks)
    tm.trigger_killswitch("Simulated circuit failure")

    assert tm.is_killswitch_active is True
    assert callback_fired is True

    # Attempting to get a session while killswitch is active MUST raise TorKillSwitchTriggered
    with pytest.raises(TorKillSwitchTriggered):
        tm.get_session()

    with pytest.raises(TorKillSwitchTriggered):
        tm.new_circuit()
