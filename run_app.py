"""
Main Application Launcher for Bitcoin-Monero Privacy Jumper.
Runs local FastAPI backend and opens an integrated native desktop window (PyWebView)
with automatic fallback to default web browser.
"""
import argparse
import logging
import os
import sys
import threading
import time
import webbrowser
import uvicorn

from backend.config import CONFIG
from backend.tor_manager import TOR_MANAGER

# Configure logging format
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] (%(name)s) %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("JumperApp")


def start_uvicorn_server(host: str, port: int) -> uvicorn.Server:
    """Starts Uvicorn FastAPI server programmatically in background thread."""
    from backend.server import app

    uv_config = uvicorn.Config(
        app=app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(uv_config)
    
    server_thread = threading.Thread(
        target=server.run,
        daemon=True,
        name="UvicornServerThread"
    )
    server_thread.start()
    return server


def main():
    parser = argparse.ArgumentParser(description="Bitcoin-Monero Privacy Jumper")
    parser.add_argument("--host", default="127.0.0.1", help="Server host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Server port (default: 8765)")
    parser.add_argument("--browser", action="store_true", help="Force opening in web browser instead of PyWebView")
    parser.add_argument("--mainnet", action="store_true", help="Disable simulation mode and enforce live RPCs")
    args = parser.parse_args()

    CONFIG.server_host = args.host
    CONFIG.server_port = args.port
    if args.mainnet:
        CONFIG.simulation_mode = False
        logger.info("⚠️ Mainnet mode enabled. Enforcing live RPC daemons.")
    else:
        CONFIG.simulation_mode = True
        logger.info("🛡️ Simulation mode enabled (safe dry-run).")

    # Start Tor heartbeat
    TOR_MANAGER.start_heartbeat()

    # Start FastAPI server
    logger.info(f"Starting local server at http://{args.host}:{args.port}...")
    server = start_uvicorn_server(args.host, args.port)

    # Wait for server to bind
    time.sleep(1.0)
    app_url = f"http://{args.host}:{args.port}"
    logger.info(f"Dashboard available at: {app_url}")

    if args.browser:
        logger.info("Opening default web browser...")
        webbrowser.open(app_url)
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            logger.info("Shutting down...")
    else:
        # Attempt to launch native desktop window via pywebview
        try:
            import webview
            logger.info("Launching native desktop window (PyWebView)...")
            
            window = webview.create_window(
                title="Bitcoin-Monero Privacy Jumper",
                url=app_url,
                width=1300,
                height=880,
                min_size=(1000, 700),
                background_color="#070a12",
            )
            webview.start()
        except Exception as e:
            logger.warning(f"Could not open native desktop window ({e}). Falling back to web browser.")
            webbrowser.open(app_url)
            try:
                while True:
                    time.sleep(1.0)
            except KeyboardInterrupt:
                logger.info("Shutting down...")

    # Cleanup
    TOR_MANAGER.stop_heartbeat()
    logger.info("Privacy Jumper exited cleanly.")


if __name__ == "__main__":
    main()
