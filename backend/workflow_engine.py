"""
Autonomous 5-Step Workflow Execution Engine.
Orchestrates cross-chain BTC <-> XMR jumping, Gaussian delays, RingCT hop with 3%/97% desvío,
and Dirichlet random distribution to 5 destination Bitcoin addresses.
"""
import asyncio
from decimal import Decimal
import logging
import time
from typing import Any, Callable, Dict, List, Optional

from backend.config import CONFIG
from backend.crypto_client import (
    BitcoinClient,
    MoneroClient,
    calculate_xmr_split,
    validate_bitcoin_address,
    validate_monero_address,
    BTC_DECIMAL_PLACES,
    XMR_DECIMAL_PLACES,
)
from backend.distribution import (
    async_gaussian_delay,
    split_btc_amount_randomly,
)
from backend.security import wipe_memory
from backend.state_machine import JumperState, StateMachine, WorkflowContext
from backend.swap_engine import get_swap_provider
from backend.tor_manager import TOR_MANAGER, TorKillSwitchTriggered

logger = logging.getLogger("WorkflowEngine")


class WorkflowEngine:
    """
    Manages the lifecycle, asynchronous step execution, and live event dispatching
    of the Bitcoin-Monero Privacy Jumper.
    """

    def __init__(self, state_machine: Optional[StateMachine] = None):
        self.state_machine = state_machine or StateMachine()
        self.btc_client = BitcoinClient()
        self.xmr_client = MoneroClient()
        self._stop_event = asyncio.Event()
        self._pause_event = asyncio.Event()
        self._pause_event.set()  # Default unpaused
        self._active_task: Optional[asyncio.Task] = None
        self._event_listeners: List[Callable[[Dict[str, Any]], None]] = []

        # Wire Tor Kill-Switch to emergency halt
        TOR_MANAGER.register_killswitch_callback(self._handle_killswitch_event)

    def register_event_listener(self, listener: Callable[[Dict[str, Any]], None]) -> None:
        """Adds a listener for real-time WebSocket event broadcasting."""
        self._event_listeners.append(listener)

    def _emit_event(self, event_type: str, data: Dict[str, Any]) -> None:
        """Broadcasts event payload to registered listeners."""
        payload = {
            "type": event_type,
            "timestamp": time.time(),
            "state": self.state_machine.context.current_state.value,
            "data": data,
        }
        for listener in self._event_listeners:
            try:
                listener(payload)
            except Exception as e:
                logger.error(f"Error in event listener: {e}")

    def _handle_killswitch_event(self, reason: str) -> None:
        """Handler invoked immediately when Tor Kill-Switch fires."""
        self.state_machine.add_log("CRITICAL", f"EMERGENCY KILL-SWITCH TRIGGERED: {reason}")
        self.state_machine.transition_to(JumperState.EMERGENCY_HALT, reason=f"Killswitch: {reason}")
        self._stop_event.set()
        self._emit_event("KILLSWITCH_TRIGGERED", {"reason": reason})

    def validate_inputs(
        self,
        origin_btc: str,
        amount_btc: Decimal,
        external_xmr: str,
        destination_btc_list: List[str],
    ) -> Tuple[bool, List[str]]:
        """Rigorous pre-flight validation of all addresses and parameters."""
        errors: List[str] = []

        if amount_btc <= Decimal("0"):
            errors.append("BTC Amount must be strictly greater than 0.")

        # 1. Validate Origin BTC
        if not CONFIG.simulation_mode:
            valid, addr_type, err = validate_bitcoin_address(origin_btc, CONFIG.bitcoin.network)
            if not valid:
                errors.append(f"Invalid Origin BTC Address: {err}")
        elif not origin_btc:
            errors.append("Origin BTC Address cannot be empty.")

        # 2. Validate External XMR Address (Step 3 fee target)
        if not CONFIG.simulation_mode:
            valid, addr_type, err = validate_monero_address(external_xmr, CONFIG.monero.network)
            if not valid:
                errors.append(f"Invalid External XMR Address: {err}")
        elif not external_xmr:
            errors.append("External XMR Address cannot be empty.")

        # 3. Validate Destination BTC Addresses (Step 5 targets)
        if len(destination_btc_list) != 5:
            errors.append(f"Exactly 5 Destination BTC addresses are required. Provided: {len(destination_btc_list)}")

        for i, addr in enumerate(destination_btc_list, start=1):
            if not CONFIG.simulation_mode:
                valid, addr_type, err = validate_bitcoin_address(addr, CONFIG.bitcoin.network)
                if not valid:
                    errors.append(f"Invalid Destination BTC Address #{i} ('{addr}'): {err}")
            elif not addr:
                errors.append(f"Destination BTC Address #{i} is empty.")

        # Check for duplicates in destination addresses
        if len(set(destination_btc_list)) != len(destination_btc_list):
            errors.append("Destination BTC addresses must all be unique.")

        return len(errors) == 0, errors

    async def start_jump(
        self,
        origin_btc: str,
        amount_btc: str,
        external_xmr: str,
        destination_btc_list: List[str],
        master_password: str = "session_pwd",
    ) -> Dict[str, Any]:
        """Initiates the autonomous 5-step jump."""
        if self._active_task and not self._active_task.done():
            raise RuntimeError("A jump workflow is already running.")

        dec_amount = Decimal(str(amount_btc))
        valid, errors = self.validate_inputs(origin_btc, dec_amount, external_xmr, destination_btc_list)
        if not valid:
            return {"success": False, "errors": errors}

        # Initialize Context
        ctx = self.state_machine.context
        ctx.session_id = f"jump_{int(time.time())}"
        ctx.origin_btc_address = origin_btc
        ctx.initial_amount_btc = str(dec_amount)
        ctx.external_xmr_address = external_xmr
        ctx.destination_btc_addresses = destination_btc_list
        self.state_machine.master_password = master_password

        self._stop_event.clear()
        self._pause_event.set()

        # Start execution in background task
        self._active_task = asyncio.create_task(self._run_workflow_loop())
        return {"success": True, "session_id": ctx.session_id}

    async def pause_jump(self) -> None:
        """Pauses the workflow before starting next atomic step."""
        self._pause_event.clear()
        self.state_machine.transition_to(JumperState.PAUSED, "User requested pause.")
        self._emit_event("WORKFLOW_PAUSED", {})

    async def resume_jump(self) -> None:
        """Resumes paused workflow."""
        self._pause_event.set()
        if self.state_machine.context.previous_state:
            self.state_machine.transition_to(
                self.state_machine.context.previous_state, "User resumed workflow."
            )
        self._emit_event("WORKFLOW_RESUMED", {})

    async def abort_jump(self) -> None:
        """Gracefully cancels the workflow."""
        self._stop_event.set()
        self._pause_event.set()
        if self._active_task:
            self._active_task.cancel()
        self.state_machine.transition_to(JumperState.IDLE, "Workflow aborted by user.")
        self._emit_event("WORKFLOW_ABORTED", {})

    async def _check_pause_and_stop(self) -> None:
        """Helper to yield control and respect pause/stop signals."""
        if self._stop_event.is_set():
            raise asyncio.CancelledError("Workflow was stopped.")
        await self._pause_event.wait()

    # ==========================================================================
    # 5-STEP WORKFLOW ORCHESTRATION
    # ==========================================================================

    async def _run_workflow_loop(self) -> None:
        ctx = self.state_machine.context
        swap_provider = get_swap_provider()

        try:
            self.state_machine.add_log("INFO", f"Starting Privacy Jumper (Swap Provider: {swap_provider.name})")
            self._emit_event("WORKFLOW_STARTED", ctx.to_dict())

            # ------------------------------------------------------------------
            # PASO 1: Monitorear la recepción del monto en la dirección BTC de origen
            # ------------------------------------------------------------------
            await self._check_pause_and_stop()
            self.state_machine.transition_to(
                JumperState.STEP_1_MONITORING_ORIGIN_BTC,
                f"Monitoring deposit of {ctx.initial_amount_btc} BTC at {ctx.origin_btc_address}"
            )
            self._emit_event("STEP_UPDATE", {"step": 1, "description": "Monitoring Origin BTC deposit"})

            # Tor isolation for Step 1
            TOR_MANAGER.new_circuit()

            if CONFIG.simulation_mode:
                # Simulate deposit arrival
                await asyncio.sleep(2.0)
                ctx.origin_deposit_txid = "sim_btctx_" + str(int(time.time()))
                ctx.received_btc_amount = ctx.initial_amount_btc
                self.state_machine.add_log(
                    "INFO",
                    f"Confirmed deposit: {ctx.received_btc_amount} BTC (TXID: {ctx.origin_deposit_txid})",
                    step="STEP_1"
                )
            else:
                # Live bitcoind polling
                deposit_confirmed = False
                while not deposit_confirmed:
                    await self._check_pause_and_stop()
                    received = self.btc_client.get_received_by_address(
                        ctx.origin_btc_address, min_confirmations=CONFIG.bitcoin.min_confirmations
                    )
                    if received >= Decimal(ctx.initial_amount_btc):
                        ctx.received_btc_amount = str(received)
                        deposit_confirmed = True
                        break
                    await asyncio.sleep(10.0)

            # Gaussian delay after Step 1
            await self._apply_delay("Step 1 -> Step 2")

            # ------------------------------------------------------------------
            # PASO 2: Intercambiar BTC a Monero (XMR) -> Billetera XMR Interna A
            # ------------------------------------------------------------------
            await self._check_pause_and_stop()
            self.state_machine.transition_to(
                JumperState.STEP_2_SWAPPING_BTC_TO_XMR_A,
                "Executing cross-chain swap BTC -> XMR (Internal Wallet A)"
            )
            self._emit_event("STEP_UPDATE", {"step": 2, "description": "Swapping BTC to XMR Wallet A"})

            TOR_MANAGER.new_circuit()

            # Generate Ephemeral XMR Wallet A address
            if CONFIG.simulation_mode:
                ctx.internal_xmr_wallet_a = "48_sim_wallet_a_" + str(int(time.time()))
            else:
                ctx.internal_xmr_wallet_a = self.xmr_client.create_address(label="jumper_wallet_a")

            swap_init = await swap_provider.initiate_btc_to_xmr(
                amount_btc=Decimal(ctx.received_btc_amount),
                destination_xmr_address=ctx.internal_xmr_wallet_a,
            )
            ctx.step2_swap_id = swap_init["swap_id"]
            self.state_machine.add_log(
                "INFO",
                f"Swap initiated (ID: {ctx.step2_swap_id}). Expected XMR: {swap_init['expected_xmr_amount']}",
                step="STEP_2"
            )

            # Poll for swap completion
            swap_done = False
            while not swap_done:
                await self._check_pause_and_stop()
                status = await swap_provider.get_swap_status(ctx.step2_swap_id)
                if status["status"] == "COMPLETED":
                    ctx.step2_xmr_received = str(
                        status.get("final_received_amount") or swap_init["expected_xmr_amount"]
                    )
                    ctx.step2_xmr_txid = status.get("output_txid", "xmr_tx_" + str(int(time.time())))
                    swap_done = True
                    break
                elif status["status"] == "FAILED":
                    raise RuntimeError(f"Step 2 BTC->XMR swap failed: {status.get('error')}")
                await asyncio.sleep(2.0)

            self.state_machine.add_log(
                "INFO",
                f"Settled {ctx.step2_xmr_received} XMR in Internal Wallet A (TX: {ctx.step2_xmr_txid})",
                step="STEP_2"
            )

            # Gaussian delay after Step 2
            await self._apply_delay("Step 2 -> Step 3")

            # ------------------------------------------------------------------
            # PASO 3 (Segundo Salto con Desvío): 3% External XMR / 97% XMR Wallet B
            # ------------------------------------------------------------------
            await self._check_pause_and_stop()
            self.state_machine.transition_to(
                JumperState.STEP_3_SPLITTING_XMR,
                "Splitting 3% to External XMR and 97% to Internal Wallet B (RingCT hop)"
            )
            self._emit_event("STEP_UPDATE", {"step": 3, "description": "Monero 3% / 97% RingCT Split"})

            TOR_MANAGER.new_circuit()

            total_xmr_dec = Decimal(ctx.step2_xmr_received)
            fee_xmr, hop_xmr = calculate_xmr_split(total_xmr_dec, CONFIG.xmr_external_fee_pct)

            ctx.step3_fee_xmr_sent = str(fee_xmr)
            ctx.step3_hop_xmr_sent = str(hop_xmr)

            if CONFIG.simulation_mode:
                ctx.internal_xmr_wallet_b = "48_sim_wallet_b_" + str(int(time.time()))
                ctx.step3_xmr_txid = "sim_xmrsplit_tx_" + str(int(time.time()))
                await asyncio.sleep(2.5)
            else:
                ctx.internal_xmr_wallet_b = self.xmr_client.create_address(label="jumper_wallet_b")
                tx_res = self.xmr_client.transfer_step3_split(
                    external_xmr_addr=ctx.external_xmr_address,
                    internal_wallet_b_addr=ctx.internal_xmr_wallet_b,
                    total_xmr=total_xmr_dec,
                )
                ctx.step3_xmr_txid = tx_res.get("tx_hash_list", [""])[0]

            self.state_machine.add_log(
                "INFO",
                f"Transferred 3% ({ctx.step3_fee_xmr_sent} XMR) -> External Target: {ctx.external_xmr_address}",
                step="STEP_3"
            )
            self.state_machine.add_log(
                "INFO",
                f"Transferred 97% ({ctx.step3_hop_xmr_sent} XMR) -> Internal Wallet B: {ctx.internal_xmr_wallet_b}",
                step="STEP_3"
            )

            # Gaussian delay after Step 3
            await self._apply_delay("Step 3 -> Step 4")

            # ------------------------------------------------------------------
            # PASO 4: Intercambiar Monero de Wallet B de regreso a Bitcoin (BTC)
            # ------------------------------------------------------------------
            await self._check_pause_and_stop()
            self.state_machine.transition_to(
                JumperState.STEP_4_SWAPPING_XMR_B_TO_BTC,
                "Executing cross-chain swap XMR (Wallet B) -> BTC"
            )
            self._emit_event("STEP_UPDATE", {"step": 4, "description": "Swapping XMR Wallet B back to BTC"})

            TOR_MANAGER.new_circuit()

            if CONFIG.simulation_mode:
                ctx.intermediate_btc_destination = "bc1q_intermediate_hub_" + str(int(time.time()))
            else:
                ctx.intermediate_btc_destination = self.btc_client.generate_ephemeral_address(
                    label="jumper_btc_hub"
                )

            swap_xmr_res = await swap_provider.initiate_xmr_to_btc(
                amount_xmr=Decimal(ctx.step3_hop_xmr_sent),
                destination_btc_address=ctx.intermediate_btc_destination,
            )
            ctx.step4_swap_id = swap_xmr_res["swap_id"]

            # Poll for swap completion
            swap4_done = False
            while not swap4_done:
                await self._check_pause_and_stop()
                status = await swap_provider.get_swap_status(ctx.step4_swap_id)
                if status["status"] == "COMPLETED":
                    ctx.step4_btc_received = str(
                        status.get("final_received_amount") or swap_xmr_res["expected_btc_amount"]
                    )
                    ctx.step4_btc_txid = status.get("output_txid", "btc_tx_" + str(int(time.time())))
                    swap4_done = True
                    break
                elif status["status"] == "FAILED":
                    raise RuntimeError(f"Step 4 XMR->BTC swap failed: {status.get('error')}")
                await asyncio.sleep(2.0)

            self.state_machine.add_log(
                "INFO",
                f"Settled {ctx.step4_btc_received} BTC in Intermediate Hub (TX: {ctx.step4_btc_txid})",
                step="STEP_4"
            )

            # Gaussian delay after Step 4
            await self._apply_delay("Step 4 -> Step 5")

            # ------------------------------------------------------------------
            # PASO 5: Distribuir BTC de forma aleatoria a las 5 Direcciones Destino
            # ------------------------------------------------------------------
            await self._check_pause_and_stop()
            self.state_machine.transition_to(
                JumperState.STEP_5_DISTRIBUTING_BTC,
                "Calculating Dirichlet randomized shares and broadcasting to 5 BTC target addresses"
            )
            self._emit_event("STEP_UPDATE", {"step": 5, "description": "Distributing randomized BTC to 5 targets"})

            TOR_MANAGER.new_circuit()

            total_btc_to_distribute = Decimal(ctx.step4_btc_received)
            # Reserve minimal standard network fee (e.g. 0.00005000 BTC)
            network_fee = Decimal("0.00005000")
            net_distributable = max(Decimal("0.00010000"), total_btc_to_distribute - network_fee)

            distribution_map = split_btc_amount_randomly(
                total_btc=net_distributable,
                destination_addresses=ctx.destination_btc_addresses,
            )

            ctx.step5_distribution_map = {addr: str(amt) for addr, amt in distribution_map.items()}

            if CONFIG.simulation_mode:
                await asyncio.sleep(2.0)
                ctx.step5_btc_txids = [f"sim_dst_tx_{i}_{int(time.time())}" for i in range(5)]
            else:
                txid = self.btc_client.send_many(distribution_map, comment="Privacy Jumper Distribution")
                ctx.step5_btc_txids = [txid]

            for addr, amt in distribution_map.items():
                self.state_machine.add_log(
                    "INFO",
                    f"Sent {amt} BTC -> Target: {addr}",
                    step="STEP_5"
                )

            # ------------------------------------------------------------------
            # COMPLETION
            # ------------------------------------------------------------------
            self.state_machine.transition_to(
                JumperState.COMPLETED, "Privacy jump completed successfully across all 5 steps."
            )
            self.state_machine.add_log("SUCCESS", "Jumper workflow finished. All funds distributed anonymously.")
            self._emit_event("WORKFLOW_COMPLETED", ctx.to_dict())

        except asyncio.CancelledError:
            logger.warning("Workflow task cancelled.")
        except TorKillSwitchTriggered as e:
            logger.critical(f"Workflow halted by Tor Kill-Switch: {e}")
            self.state_machine.transition_to(JumperState.EMERGENCY_HALT, str(e))
        except Exception as e:
            logger.error(f"Error in workflow loop: {e}", exc_info=True)
            ctx.last_error = str(e)
            self.state_machine.add_log("ERROR", f"Workflow execution failed: {e}")
            self.state_machine.transition_to(JumperState.EMERGENCY_HALT, str(e))
            self._emit_event("WORKFLOW_ERROR", {"error": str(e)})
        finally:
            # Memory safety: wipe any temporary secrets in memory
            wipe_memory()

    async def _apply_delay(self, step_label: str) -> None:
        """Executes Gaussian randomized sleep with live UI tick notification."""
        ctx = self.state_machine.context
        
        def on_tick(name: str, elapsed: float, total: float):
            ctx.active_delay_countdown = max(0.0, total - elapsed)
            self._emit_event("DELAY_TICK", {
                "step": step_label,
                "elapsed": round(elapsed, 1),
                "total": round(total, 1),
                "remaining": round(ctx.active_delay_countdown, 1),
            })

        delay = await async_gaussian_delay(
            step_name=step_label,
            config=CONFIG.timing,
            progress_callback=on_tick,
            stop_event=self._stop_event,
        )
        ctx.last_delay_applied_seconds = delay
        ctx.active_delay_countdown = 0.0


# Global Workflow Engine instance
WORKFLOW_ENGINE = WorkflowEngine()
