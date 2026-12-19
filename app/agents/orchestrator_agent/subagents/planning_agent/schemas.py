from typing import TypedDict

from .....agents.shared.outputs import PlanningOutput


class PlanningInput(TypedDict):
    request: str
    analysis: str
    provider_available: bool


Output = PlanningOutput
