"""
FastAPI Server and WebSocket Hub for Bitcoin-Monero Privacy Jumper.
Provides RESTful management APIs and real-time bidirectional WebSocket event streams.
"""
import asyncio
from decimal import Decimal
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.config import CONFIG, BASE_DIR
from backend.crypto_client import (
    validate_bitcoin_address,
    validate_monero_address,
)
from backend.distribution import split_btc_amount_randomly
from backend.tor_manager import TOR_MANAGER
from backend.workflow_engine import WORKFLOW_ENGINE

logger = logging.getLogger("JumperServer")

app = FastAPI(title="Bitcoin-Monero Privacy Jumper", version=CONFIG.version)

# Enable CORS for local web interfaces
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==============================================================================
# PYDANTIC SCHEMAS
# ==============================================================================

class StartJumpRequest(BaseModel):
    origin_btc_address: str
    amount_btc: str
    external_xmr_address: str
    destination_btc_addresses: List[str]
    master_password: Optional[str] = "session_pwd"


class ValidateRequest(BaseModel):
    origin_btc_address: Optional[str] = None
    external_xmr_address: Optional[str] = None
    destination_btc_addresses: Optional[List[str]] = None


class PreviewDistributionRequest(BaseModel):
    total_btc: str
    destination_btc_addresses: List[str]


class ConfigUpdateRequest(BaseModel):
    simulation_mode: Optional[bool] = None
    mean_delay_seconds: Optional[float] = None
    std_dev_delay_seconds: Optional[float] = None
    swap_provider: Optional[str] = None


# ==============================================================================
# WEBSOCKET MANAGER
# ==============================================================================

class ConnectionManager:
    """Manages active browser/PyWebView WebSocket connections."""

    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.append(websocket)
        # Send initial full state dump
        await websocket.send_json({
            "type": "INITIAL_STATE",
            "state": WORKFLOW_ENGINE.state_machine.context.current_state.value,
            "context": WORKFLOW_ENGINE.state_machine.context.to_dict(),
            "tor_status": {
                "killswitch_active": TOR_MANAGER.is_killswitch_active,
                "is_tor_confirmed": TOR_MANAGER._is_tor_confirmed,
                "last_ip": TOR_MANAGER._last_known_ip,
            },
            "config": {
                "simulation_mode": CONFIG.simulation_mode,
                "mean_delay_seconds": CONFIG.timing.mean_delay_seconds,
                "swap_provider": CONFIG.swap.provider_type,
            },
        })

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    def broadcast_sync(self, message: Dict[str, Any]) -> None:
        """Thread-safe event broadcast to all connected WebSocket clients."""
        if not self.active_connections:
            return
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(message), self._loop)

    async def broadcast(self, message: Dict[str, Any]) -> None:
        disconnected: List[WebSocket] = []
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                disconnected.append(connection)
        for dead in disconnected:
            self.disconnect(dead)


ws_manager = ConnectionManager()
WORKFLOW_ENGINE.register_event_listener(ws_manager.broadcast_sync)


# ==============================================================================
# REST API ROUTES
# ==============================================================================

@app.get("/api/status")
async def get_status():
    """Returns current state machine context and system telemetry."""
    return {
        "status": "ok",
        "state": WORKFLOW_ENGINE.state_machine.context.current_state.value,
        "context": WORKFLOW_ENGINE.state_machine.context.to_dict(),
        "tor": {
            "killswitch_active": TOR_MANAGER.is_killswitch_active,
            "socks_open": TOR_MANAGER.check_socks_port_open(),
            "ip": TOR_MANAGER._last_known_ip,
        },
        "config": {
            "simulation_mode": CONFIG.simulation_mode,
            "swap_provider": CONFIG.swap.provider_type,
        },
    }


@app.get("/api/tor/status")
async def get_tor_status():
    """Performs active Tor connection and circuit check."""
    status = TOR_MANAGER.check_tor_connection()
    return {
        "status": "ok",
        "killswitch_active": TOR_MANAGER.is_killswitch_active,
        "tor_details": status,
    }


@app.post("/api/tor/new-circuit")
async def request_new_circuit():
    """Forces creation of a new Tor circuit."""
    success = TOR_MANAGER.new_circuit()
    return {"status": "ok", "new_circuit_allocated": success}


@app.post("/api/tor/killswitch/reset")
async def reset_killswitch():
    """Attempts to reset the active Kill-Switch."""
    success = TOR_MANAGER.reset_killswitch()
    if not success:
        raise HTTPException(status_code=400, detail="Cannot reset Kill-Switch: Tor verification failed.")
    return {"status": "ok", "killswitch_active": TOR_MANAGER.is_killswitch_active}


@app.post("/api/tor/killswitch/trigger")
async def trigger_killswitch():
    """Manually triggers emergency Kill-Switch."""
    TOR_MANAGER.trigger_killswitch("User manually triggered emergency Kill-Switch.")
    return {"status": "ok", "killswitch_active": True}


@app.post("/api/validate")
async def validate_addresses(req: ValidateRequest):
    """Validates BTC and XMR addresses and returns structural analysis."""
    results = {}
    if req.origin_btc_address:
        valid, addr_type, err = validate_bitcoin_address(req.origin_btc_address, CONFIG.bitcoin.network)
        results["origin_btc"] = {"valid": valid, "type": addr_type, "error": err}

    if req.external_xmr_address:
        valid, addr_type, err = validate_monero_address(req.external_xmr_address, CONFIG.monero.network)
        results["external_xmr"] = {"valid": valid, "type": addr_type, "error": err}

    if req.destination_btc_addresses:
        dst_results = []
        for addr in req.destination_btc_addresses:
            valid, addr_type, err = validate_bitcoin_address(addr, CONFIG.bitcoin.network)
            dst_results.append({"address": addr, "valid": valid, "type": addr_type, "error": err})
        results["destination_btc"] = dst_results

    return {"status": "ok", "validation": results}


@app.post("/api/preview-distribution")
async def preview_distribution(req: PreviewDistributionRequest):
    """Computes Dirichlet randomized distribution preview for 5 destination BTC addresses."""
    try:
        dec_amount = Decimal(req.total_btc)
        if len(req.destination_btc_addresses) != 5:
            raise HTTPException(status_code=400, detail="Exactly 5 destination addresses required.")
        dist = split_btc_amount_randomly(dec_amount, req.destination_btc_addresses)
        return {
            "status": "ok",
            "total_btc": str(dec_amount),
            "distribution": {addr: str(amt) for addr, amt in dist.items()},
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/jump/start")
async def start_jump(req: StartJumpRequest):
    """Starts the 5-step privacy jump."""
    res = await WORKFLOW_ENGINE.start_jump(
        origin_btc=req.origin_btc_address,
        amount_btc=req.amount_btc,
        external_xmr=req.external_xmr_address,
        destination_btc_list=req.destination_btc_addresses,
        master_password=req.master_password or "session_pwd",
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail={"errors": res.get("errors")})
    return {"status": "ok", "session_id": res.get("session_id")}


@app.post("/api/jump/pause")
async def pause_jump():
    await WORKFLOW_ENGINE.pause_jump()
    return {"status": "ok", "state": "PAUSED"}


@app.post("/api/jump/resume")
async def resume_jump():
    await WORKFLOW_ENGINE.resume_jump()
    return {"status": "ok", "state": "RESUMED"}


@app.post("/api/jump/abort")
async def abort_jump():
    await WORKFLOW_ENGINE.abort_jump()
    return {"status": "ok", "state": "ABORTED"}


@app.post("/api/config/update")
async def update_config(req: ConfigUpdateRequest):
    """Updates runtime configuration settings."""
    if req.simulation_mode is not None:
        CONFIG.simulation_mode = req.simulation_mode
    if req.mean_delay_seconds is not None:
        CONFIG.timing.mean_delay_seconds = req.mean_delay_seconds
    if req.std_dev_delay_seconds is not None:
        CONFIG.timing.std_dev_delay_seconds = req.std_dev_delay_seconds
    if req.swap_provider is not None:
        CONFIG.swap.provider_type = req.swap_provider

    return {
        "status": "ok",
        "config": {
            "simulation_mode": CONFIG.simulation_mode,
            "mean_delay_seconds": CONFIG.timing.mean_delay_seconds,
            "swap_provider": CONFIG.swap.provider_type,
        }
    }


# ==============================================================================
# WEBSOCKET ENDPOINT
# ==============================================================================

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await ws_manager.connect(websocket)
    ws_manager.set_loop(asyncio.get_running_loop())
    try:
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                action = msg.get("action")
                if action == "PING":
                    await websocket.send_json({"type": "PONG", "timestamp": asyncio.get_event_loop().time()})
                elif action == "REQUEST_STATE":
                    await websocket.send_json({
                        "type": "STATE_DUMP",
                        "context": WORKFLOW_ENGINE.state_machine.context.to_dict(),
                    })
            except Exception as e:
                logger.error(f"Error handling WebSocket message: {e}")
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


# ==============================================================================
# STATIC FILES SERVING (Frontend UI)
# ==============================================================================

FRONTEND_DIR = BASE_DIR / "frontend"
FRONTEND_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
