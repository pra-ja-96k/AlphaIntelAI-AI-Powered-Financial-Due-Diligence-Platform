from __future__ import annotations

from app.services.peer_service import PeerService


class PeerComparisonService:
    """Thin wrapper kept for existing API imports — delegates to PeerService."""

    def __init__(self) -> None:
        self.peers = PeerService()

    def compare(self, symbol: str, limit: int = 5) -> dict:
        return self.peers.get_comparison(symbol, top_k=limit)
