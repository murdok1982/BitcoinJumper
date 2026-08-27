"""
End-to-end automated integration test for the full 5-step privacy jump workflow.
"""
import asyncio
from decimal import Decimal
import pytest

from backend.config import CONFIG
from backend.state_machine import JumperState, StateMachine
from backend.workflow_engine import WorkflowEngine


@pytest.mark.asyncio
async def test_full_5_step_jump_workflow_execution():
    # Set fast timing for unit test execution
    CONFIG.simulation_mode = True
    CONFIG.timing.enabled = False
    CONFIG.timing.min_delay_seconds = 0.01
    CONFIG.timing.mean_delay_seconds = 0.01
    CONFIG.timing.std_dev_delay_seconds = 0.001

    sm = StateMachine(master_password="TestMasterPassword123!")
    engine = WorkflowEngine(state_machine=sm)

    origin_btc = "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"
    amount_btc = "0.25000000"
    external_xmr = "44AFFq5AxmUCbvYeoUMBk5eHYdrAhjv3AeALBQ7uDJqMHgYfY9bCtmYCsRFedz5xQWgffRKyK9UhM4EDUpBQSo91424CrzH"
    dst_btc_list = [
        f"bc1qtestdestinationaddress{i}00000000000000000000" for i in range(1, 6)
    ]

    events_received = []

    def on_event(ev):
        events_received.append(ev)

    engine.register_event_listener(on_event)

    # Start jump
    res = await engine.start_jump(
        origin_btc=origin_btc,
        amount_btc=amount_btc,
        external_xmr=external_xmr,
        destination_btc_list=dst_btc_list,
        master_password="TestMasterPassword123!",
    )
    assert res["success"] is True

    # Wait for the background task to complete all 5 steps
    await engine._active_task

    # Verify final state
    ctx = sm.context
    assert ctx.current_state == JumperState.COMPLETED
    assert ctx.received_btc_amount == "0.25000000"
    assert Decimal(ctx.step2_xmr_received) > Decimal("0")
    assert Decimal(ctx.step3_fee_xmr_sent) > Decimal("0")
    assert Decimal(ctx.step3_hop_xmr_sent) > Decimal("0")
    assert Decimal(ctx.step4_btc_received) > Decimal("0")
    assert len(ctx.step5_distribution_map) == 5

    # Check invariant: 3% + 97% == total step2 XMR
    total_xmr = Decimal(ctx.step2_xmr_received)
    fee_xmr = Decimal(ctx.step3_fee_xmr_sent)
    hop_xmr = Decimal(ctx.step3_hop_xmr_sent)
    assert fee_xmr + hop_xmr == total_xmr

    # Check Step 5 distribution sums
    dist_sum = sum(Decimal(amt) for amt in ctx.step5_distribution_map.values())
    assert dist_sum > Decimal("0")

    # Verify event stream
    event_types = [ev["type"] for ev in events_received]
    assert "WORKFLOW_STARTED" in event_types
    assert "STEP_UPDATE" in event_types
    assert "WORKFLOW_COMPLETED" in event_types
