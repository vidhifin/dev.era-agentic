"""
ERA Broker Adapters — normalised interface over Zerodha, ICICI, HDFC, Angel One.

Usage:
    from broker_adapters import get_adapter
    adapter = get_adapter("zerodha")
    # All adapters share the same BrokerAdapter interface from .base
"""

from .base        import BrokerAdapter
from .zerodha     import ZerodhaAdapter
from .icici       import ICICIAdapter
from .hdfc        import HDFCAdapter
from .angelone    import AngelOneAdapter

_REGISTRY: dict[str, type[BrokerAdapter]] = {
    "zerodha":    ZerodhaAdapter,
    "icicibreeze":ICICIAdapter,
    "hdfcsky":    HDFCAdapter,
    "angelone":   AngelOneAdapter,
}


def get_adapter(broker: str) -> BrokerAdapter:
    """Return an un-authenticated adapter instance for the given broker slug."""
    broker = broker.lower()
    cls = _REGISTRY.get(broker)
    if cls is None:
        raise ValueError(f"Unknown broker: {broker!r}. Supported: {list(_REGISTRY)}")
    return cls()


__all__ = [
    "BrokerAdapter",
    "ZerodhaAdapter",
    "ICICIAdapter",
    "HDFCAdapter",
    "AngelOneAdapter",
    "get_adapter",
]
