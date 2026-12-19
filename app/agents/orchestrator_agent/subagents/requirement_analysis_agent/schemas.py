from typing import TypedDict

from .....agents.shared.outputs import RequirementAnalysisOutput


class RequirementAnalysisInput(TypedDict):
    request: str


Output = RequirementAnalysisOutput
