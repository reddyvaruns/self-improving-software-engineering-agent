from typing import TypedDict

from .....agents.shared.outputs import TestingOutput


class TestingInput(TypedDict):
    project_root: str
    request: str
    candidate_files: dict[str, str]


Output = TestingOutput
