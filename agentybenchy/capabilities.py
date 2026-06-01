# agentybenchy/capabilities.py
from __future__ import annotations

def requires_images(adapter) -> None:
    """Raise if the adapter cannot present images; called by the runner before scored image runs."""
    if "images" not in adapter.capabilities():
        name = getattr(adapter, "name", "?")
        raise RuntimeError(
            f"adapter {name!r} lacks the 'images' capability; "
            f"run `aby check-adapter {name}` and fix before scored image runs")
