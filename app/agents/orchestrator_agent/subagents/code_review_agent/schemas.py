from typing import TypedDict

from .....agents.shared.outputs import CodeReviewOutput


class CodeReviewInput(TypedDict):
    candidate_files: dict[str, str]
    tests: dict
    generation_status: str
    no_changes: bool


Output = CodeReviewOutput
