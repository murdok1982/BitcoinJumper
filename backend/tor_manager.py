"""
Tor Manager & Kill-Switch System.
Handles Tor SOCKS5 proxy routing, Stem controller circuits, DNS leak prevention,
and an active Kill-Switch that aborts traffic if Tor connectivity drops.
"""
import asyncio
import logging
import socket
import threading
import time
from typing import Any, Callable, Dict, Optional

import requests
import urllib3

from backend.config import CONFIG, TorConfig

# Disable insecure request warnings when testing onion endpoints
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger("TorManager")


class TorKillSwitchTriggered(Exception):
    """Raised when an operation is blocked by the Tor Kill-Switch."""
    pass


class TorManager:
    """
    Manages Tor proxy routing, circuit rotation via Stem, and automated Kill-Switch.
    """

    def __init__(self, config: Optional[TorConfig] = None):
        self.config = config or CONFIG.tor
        self._killswitch_active = False
        self._killswitch_callbacks: list[Callable[[str], None]] = []
        self._heartbeat_running = False
        self._heartbeat_thread: Optional[threading.Thread] = None
        self._circuit_counter = 0
        self._lock = threading.Lock()
        self._last_known_ip: Optional[str] = None
        self._is_tor_confirmed: bool = False

    @property
    def is_killswitch_active(self) -> bool:
        return self._killswitch_active

    def register_killswitch_callback(self, callback: Callable[[str], None]) -> None:
        """Register listener to be notified when killswitch is triggered."""
        self._killswitch_callbacks.append(callback)

    def trigger_killswitch(self, reason: str) -> None:
        """
        Activates the Kill-Switch. Immediately cuts off all outgoing network traffic.
        """
        with self._lock:
            if not self._killswitch_active:
                self._killswitch_active = True
                logger.critical(f"🚨 TOR KILL-SWITCH ACTIVATED: {reason}")
                for cb in self._killswitch_callbacks:
                    try:
                        cb(reason)
                    except Exception as e:
                        logger.error(f"Error in killswitch callback: {e}")

    def reset_killswitch(self) -> bool:
        """Attempts to reset the Kill-Switch after verifying Tor connectivity."""
        with self._lock:
            status = self.check_tor_connection()
            if status.get("tor_active"):
                self._killswitch_active = False
                logger.info("Tor Kill-Switch reset successfully. Tor connection verified.")
                return True
            else:
                logger.warning("Cannot reset Kill-Switch: Tor connection still inactive.")
                return False

    def get_session(self, step_name: Optional[str] = None) -> requests.Session:
        """
        Creates a requests.Session routed strictly through Tor SOCKS5.
        Uses socks5h:// to force remote DNS resolution through Tor (anti-DNS leak).
        Supports per-step circuit isolation via randomized SOCKS credentials.
        """
        if self._killswitch_active:
            raise TorKillSwitchTriggered("Cannot open session: Tor Kill-Switch is ACTIVE.")

        session = requests.Session()

        # Isolate circuit per step using distinct SOCKS credentials if enabled
        if self.config.circuit_isolation_per_step:
            with self._lock:
                self._circuit_counter += 1
                stream_id = f"jump_step_{step_name or self._circuit_counter}_{time.time()}"
            proxy_url = f"socks5h://{stream_id}:isolpass@{self.config.socks_host}:{self.config.socks_port}"
        else:
            proxy_url = self.config.socks_url

        session.proxies = {
            "http": proxy_url,
            "https": proxy_url,
        }
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; rv:109.0) Gecko/20100101 Firefox/115.0",
            "Accept": "application/json, text/plain, */*",
        })
        return session

    def check_control_port_open(self) -> bool:
        """Quick TCP socket test to check if Tor Control port is listening."""
        try:
            with socket.create_connection((self.config.control_host, self.config.control_port), timeout=0.3):
                return True
        except (socket.timeout, ConnectionRefusedError, OSError):
            return False

    def new_circuit(self) -> bool:
        """
        Signals the Tor Control port to establish a NEWNYM circuit.
        """
        if self._killswitch_active:
            raise TorKillSwitchTriggered("Cannot change circuit: Kill-Switch is ACTIVE.")

        if not self.check_control_port_open():
            logger.info("Tor Control Port not listening on port 9051; relying on SOCKS5 circuit isolation.")
            return False

        try:
            from stem import Signal
            from stem.control import Controller

            with Controller.from_port(
                address=self.config.control_host,
                port=self.config.control_port
            ) as controller:
                if self.config.control_password:
                    controller.authenticate(password=self.config.control_password)
                else:
                    controller.authenticate()
                controller.signal(Signal.NEWNYM)
                logger.info("Established new Tor circuit (NEWNYM sent).")
                return True
        except Exception as e:
            logger.warning(f"Could not signal NEWNYM via Tor Control Port: {e}. Falling back to SOCKS isolation.")
            return False

    def check_socks_port_open(self) -> bool:
        """Quick TCP socket test to check if SOCKS port is listening."""
        try:
            with socket.create_connection((self.config.socks_host, self.config.socks_port), timeout=2.0):
                return True
        except (socket.timeout, ConnectionRefusedError, OSError):
            return False

    def check_tor_connection(self) -> Dict[str, Any]:
        """
        Verifies Tor connectivity and checks exit IP via Tor check service.
        """
        if not self.check_socks_port_open():
            if self.config.killswitch_enabled:
                self.trigger_killswitch("Tor SOCKS5 port unreachable.")
            return {
                "tor_active": False,
                "ip": None,
                "is_tor": False,
                "error": f"SOCKS port {self.config.socks_port} closed.",
            }

        try:
            session = self.get_session(step_name="tor_check")
            # Query Tor project API to verify we are actually routing through Tor
            resp = session.get("https://check.torproject.org/api/ip", timeout=10.0)
            if resp.status_code == 200:
                data = resp.json()
                self._is_tor_confirmed = data.get("IsTor", False)
                self._last_known_ip = data.get("IP")
                return {
                    "tor_active": True,
                    "ip": self._last_known_ip,
                    "is_tor": self._is_tor_confirmed,
                    "error": None,
                }
        except Exception as e:
            # In simulation mode or without internet, test local SOCKS accessibility
            if CONFIG.simulation_mode and self.check_socks_port_open():
                return {
                    "tor_active": True,
                    "ip": "127.0.0.1 (Tor SOCKS Mock)",
                    "is_tor": True,
                    "error": None,
                    "simulation": True
                }
            if self.config.killswitch_enabled:
                self.trigger_killswitch(f"Tor verification request failed: {e}")
            return {
                "tor_active": False,
                "ip": None,
                "is_tor": False,
                "error": str(e),
            }

    def start_heartbeat(self) -> None:
        """Starts background heartbeat thread that continually monitors Tor health."""
        if self._heartbeat_running:
            return
        self._heartbeat_running = True
        self._heartbeat_thread = threading.Thread(target=self._heartbeat_loop, daemon=True, name="TorHeartbeat")
        self._heartbeat_thread.start()
        logger.info("Tor Kill-Switch heartbeat started.")

    def stop_heartbeat(self) -> None:
        """Stops the heartbeat monitor thread."""
        self._heartbeat_running = False
        if self._heartbeat_thread and self._heartbeat_thread.is_alive():
            self._heartbeat_thread.join(timeout=1.0)

    def _heartbeat_loop(self) -> None:
        while self._heartbeat_running:
            try:
                if not self.check_socks_port_open():
                    if not self._killswitch_active and self.config.killswitch_enabled:
                        self.trigger_killswitch("Tor SOCKS connection lost during heartbeat.")
            except Exception as e:
                logger.error(f"Error in Tor heartbeat loop: {e}")
            time.sleep(self.config.heartbeat_interval_seconds)


# Global Tor Manager instance
TOR_MANAGER = TorManager()
