"""Platform adapters (PLAN.md §5.2)."""

from __future__ import annotations

from .base import Adapter, AdapterError, FetcherLike, NotConfigured
from .html import HtmlAdapter
from .ical import IcalAdapter
from .indico import IndicoAdapter
from .localist import LocalistAdapter
from .planitpurple import PlanItPurpleAdapter
from .tribe import TribeAdapter

ADAPTERS: dict[str, type[Adapter]] = {
    a.name: a
    for a in (
        IcalAdapter,
        IndicoAdapter,
        LocalistAdapter,
        TribeAdapter,
        PlanItPurpleAdapter,
        HtmlAdapter,
    )
}


def get_adapter(name: str, fetcher: FetcherLike) -> Adapter:
    """Instantiate the adapter called ``name``; raises KeyError if unknown or not available
    (``rss`` and ``browser`` are not needed by the pilot registry and not implemented)."""
    return ADAPTERS[name](fetcher)


__all__ = ["ADAPTERS", "Adapter", "AdapterError", "NotConfigured", "get_adapter"]
