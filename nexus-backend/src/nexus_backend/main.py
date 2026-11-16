"""Supervised entrypoint for the NEXUS IDE Python backend process."""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
import threading
from pathlib import Path

import uvicorn

from .api.routes import create_app
from .config import BackendConfig
from .model_gateway.gateway import ModelGateway
from .security.auth import CredentialVault, SessionAuthVerifier
from .security.redactor import RedactingLoggingFilter, default_redactor
from .storage.database import DatabaseManager


def _configure_logging() -> None:
	root = logging.getLogger()
	root.setLevel(logging.INFO)
	redacting_filter = RedactingLoggingFilter(default_redactor)
	for handler in root.handlers:
		handler.addFilter(redacting_filter)
	if not root.handlers:
		stream_handler = logging.StreamHandler(sys.stderr)
		stream_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
		stream_handler.addFilter(redacting_filter)
		root.addHandler(stream_handler)


def _find_free_port(host: str) -> int:
	with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
		sock.bind((host, 0))
		return int(sock.getsockname()[1])


def _watch_stdin_eof(shutdown_callback: list[uvicorn.Server]) -> None:
	"""Terminate uvicorn cleanly if Electron supervisor pipe closes unexpectedly."""
	while True:
		chunk = sys.stdin.readline()
		if chunk == "":
			for srv in shutdown_callback:
				srv.should_exit = True
			os._exit(0)


def main() -> None:
	parser = argparse.ArgumentParser(description="NEXUS IDE FastAPI Backend")
	parser.add_argument("--port", type=int, default=0)
	parser.add_argument("--db-path", type=Path, required=True)
	args = parser.parse_args()

	_configure_logging()

	bootstrap_line = sys.stdin.readline()
	if not bootstrap_line:
		raise SystemExit("Expected bootstrap JSON line on stdin.")
	bootstrap = json.loads(bootstrap_line)
	auth_token = str(bootstrap["auth_token"])

	host = "127.0.0.1"
	port = args.port if args.port > 0 else _find_free_port(host)

	config = BackendConfig(db_path=args.db_path, host=host, port=port)
	vault = CredentialVault(default_redactor)
	db = DatabaseManager(config.db_path)
	gateway = ModelGateway(config=config, db=db, vault=vault)
	auth_verifier = SessionAuthVerifier(auth_token, default_redactor)
	app = create_app(gateway, auth_verifier)

	uv_config = uvicorn.Config(app, host=host, port=port, log_level="warning", access_log=False)
	server = uvicorn.Server(uv_config)

	watchdog = threading.Thread(target=_watch_stdin_eof, args=([server],), daemon=True)
	watchdog.start()

	# Emit single readiness line to Electron supervisor after config bound.
	print(json.dumps({"ready": True, "host": host, "port": port}), flush=True)
	server.run()


if __name__ == "__main__":
	main()
