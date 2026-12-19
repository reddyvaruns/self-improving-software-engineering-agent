from typing import TypedDict

from .....agents.shared.outputs import CodeGenerationOutput


class CodeGenerationInput(TypedDict):
    request: str
    repository_summary: str
    provider_available: bool


Output = CodeGenerationOutput
