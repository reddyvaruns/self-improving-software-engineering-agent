from typing import TypedDict

from .....agents.shared.outputs import RepositoryAnalysisOutput


class RepositoryAnalysisInput(TypedDict):
    project_root: str


Output = RepositoryAnalysisOutput
