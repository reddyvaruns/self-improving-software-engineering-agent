from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ...agent.providers import ChatProvider
from ...sandbox import DockerSandbox


class EngineeringOrchestrator:
    """Build the resumable engineering workflow from injected execution ports."""

    def __init__(self, provider: ChatProvider, sandbox: DockerSandbox,
                 emit: Callable[[str, str, dict[str, Any]], None], *,
                 max_corrections: int = 3,
                 checkpoint: Callable[[dict[str, Any]], None] | None = None,
                 graph_builder: Callable[..., Any] | None = None) -> None:
        self.provider = provider
        self.sandbox = sandbox
        self.emit = emit
        self.max_corrections = max_corrections
        self.checkpoint = checkpoint
        self.graph_builder = graph_builder

    def build(self):
        builder = self.graph_builder
        if builder is None:
            from ...workflows.engineering_workflow.workflow import build_graph
            builder = build_graph
        return builder(self.provider, self.sandbox, self.emit,
                       max_corrections=self.max_corrections, checkpoint=self.checkpoint)
