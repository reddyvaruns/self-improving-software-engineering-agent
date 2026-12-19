from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from .....agent.providers import ChatProvider, LocalPlanningFallback, ProviderUnavailable
from .....sandbox import DockerSandbox
from .....redaction import redact_sensitive
from .....self_improvement.runtime import active_prompt
from .....testing import test_command
from .....agents.shared.output_validation import parse_json, safe_files
from .....agents.shared.outputs import TestingOutput
from .prompts import SYSTEM_PROMPT, TEST_REQUEST


def _is_test(path: str) -> bool:
    lowered = path.lower().replace("\\", "/")
    name = lowered.rsplit("/", 1)[-1]
    return (name.startswith("test") or ".test." in name or ".spec." in name
            or name.endswith("_test.py") or "/tests/" in f"/{lowered}/")


def _existing_tests(root: Path) -> list[str]:
    excluded = {".git", ".venv", "venv", "node_modules", "__pycache__"}
    results = []
    for path in root.rglob("*"):
        if path.is_file() and not any(part in excluded for part in path.relative_to(root).parts):
            relative = path.relative_to(root).as_posix()
            if _is_test(relative):
                results.append(relative)
                if len(results) >= 50:
                    break
    return results


def run(project_root: str, request: str, candidate_files: dict[str, str], sandbox: DockerSandbox,
        provider: ChatProvider) -> TestingOutput:
    if not candidate_files:
        return {"tests": {"available": False, "passed": False, "status": "skipped",
                          "output": "No candidate code was generated; sandbox tests were skipped."},
                "_stage_status": "skipped"}
    source_root = Path(project_root).resolve(strict=True)
    generated_tests: dict[str, str] = {}
    has_tests = bool(_existing_tests(source_root) or any(_is_test(path) for path in candidate_files))
    if not has_tests:
        if isinstance(provider, LocalPlanningFallback):
            return {"tests": {"available": False, "passed": False, "status": "blocked",
                              "output": "No tests were found and the configured provider cannot generate tests."},
                    "candidate_files": candidate_files,
                    "_stage_status": "blocked"}
        prompt = (TEST_REQUEST + "\n"
                  "Task:\n" + redact_sensitive(request) + "\nCandidate files:\n"
                  + redact_sensitive("\n".join(f"--- {name} ---\n{content[:10000]}" for name, content in candidate_files.items())))
        try:
            generated_tests = safe_files(parse_json(provider.complete(
                active_prompt("testing.system_prompt", SYSTEM_PROMPT), prompt)))
            if not generated_tests or any(not _is_test(path) or Path(path).suffix.lower() not in {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"} for path in generated_tests):
                raise ValueError("Testing agent did not return valid test file paths")
        except (ProviderUnavailable, ValueError, TypeError) as exc:
            return {"tests": {"available": False, "passed": False, "status": "blocked",
                              "output": f"No tests were available and test generation failed ({type(exc).__name__})."},
                    "candidate_files": candidate_files,
                    "_stage_status": "blocked"}
    with tempfile.TemporaryDirectory(prefix="agent-candidate-") as temporary:
        clone = Path(temporary) / "repo"
        DockerSandbox._copy_safe_tree(source_root, clone)
        for name, content in candidate_files.items():
            target = (clone / name).resolve()
            if clone.resolve() not in target.parents:
                raise ValueError("Candidate path escaped isolated workspace")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        for name, content in generated_tests.items():
            target = (clone / name).resolve()
            if clone.resolve() not in target.parents:
                raise ValueError("Generated test path escaped isolated workspace")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        image, command = test_command(clone)
        result = sandbox.run(clone, command, image=image)
    status = "blocked" if not result.available else "passed" if result.passed else "failed"
    data: dict[str, Any] = {"available": result.available, "passed": result.passed, "status": status,
                            "exit_code": result.exit_code, "output": redact_sensitive(result.output[-12_000:]),
                            "duration_seconds": result.duration_seconds,
                            "generated_test_files": sorted(generated_tests)}
    stage_status = "completed" if result.passed else "blocked" if not result.available else "failed"
    return {"tests": data, "candidate_files": {**candidate_files, **generated_tests},
            "_stage_status": stage_status}
