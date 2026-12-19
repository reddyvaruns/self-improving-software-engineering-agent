from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ...agent.providers import ChatProvider
from ...sandbox import DockerSandbox
from ...agent.graph import build_graph as compatibility_graph_builder
from .checkpoint_manager import CheckpointManager
from .orchestrator import EngineeringOrchestrator


class ExecutionManager:
    """Compose the orchestrator with provider, sandbox, event and checkpoint ports."""

    def __init__(self, task_id: str, provider: ChatProvider, sandbox: DockerSandbox,
                 emit: Callable[[str, str, dict[str, Any]], None], checkpoint_manager: CheckpointManager,
                 *, max_corrections: int = 3,
                 graph_builder: Callable[..., Any] | None = None) -> None:
        self.task_id = task_id
        self.provider = provider
        self.sandbox = sandbox
        self.emit = emit
        self.checkpoint_manager = checkpoint_manager
        self.max_corrections = max_corrections
        self.graph_builder = graph_builder or compatibility_graph_builder

    def build(self):
        return EngineeringOrchestrator(
            self.provider, self.sandbox, self.emit,
            max_corrections=self.max_corrections,
            checkpoint=self.checkpoint_manager.save,
            graph_builder=self.graph_builder,
        ).build()
