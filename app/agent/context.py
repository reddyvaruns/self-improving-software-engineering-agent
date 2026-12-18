from contextvars import ContextVar

current_task_id: ContextVar[str | None] = ContextVar("current_agent_task_id", default=None)
