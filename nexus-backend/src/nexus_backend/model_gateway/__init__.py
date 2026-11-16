"""Unified Model Gateway contracts, error taxonomy, routing, and provider adapters."""

from .gateway import ModelGateway
from .schemas import ProviderId, StreamEvent

__all__ = ["ModelGateway", "ProviderId", "StreamEvent"]
