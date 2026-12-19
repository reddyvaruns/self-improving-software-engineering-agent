from typing import TypedDict

from .....agents.shared.outputs import DocumentationOutput


class DocumentationInput(TypedDict):
    request: str
    candidate_files: dict[str, str]
    repository_summary: str


Output = DocumentationOutput
