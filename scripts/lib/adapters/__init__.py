from .base import Adapter, FetchTarget
from .cbd_minjust import CbdMinjustAdapter
from .mkk_gov import MkkGovAdapter
from .stat_kg import StatKgAdapter

ADAPTERS: dict[str, type[Adapter]] = {
    "stat": StatKgAdapter,
    "cbd": CbdMinjustAdapter,
    "mkk": MkkGovAdapter,
}

__all__ = ["Adapter", "FetchTarget", "ADAPTERS", "StatKgAdapter", "CbdMinjustAdapter", "MkkGovAdapter"]
