"""Runtime layer for the closed-loop framework.

This package owns scheduling, service locks, engine adapters, the local flow
runner, check-adapter execution, and the durable run registry. It depends on
``closed_loop`` (the kernel) for contracts, validation, gates, and facts, but
the kernel never imports this package.
"""

__all__ = [
    "BridgeEngine",
    "EngineRequest",
    "EngineResult",
    "LocalEngine",
    "LockManager",
    "RunRegistry",
    "Scheduler",
]

from .engines import BridgeEngine, EngineRequest, EngineResult, LocalEngine
from .locks import LockManager
from .registry import RunRegistry
from .scheduler import Scheduler
