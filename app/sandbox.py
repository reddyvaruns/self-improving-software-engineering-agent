"""Docker-only execution for untrusted code; never falls back to host execution."""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .config import settings
from .path_safety import is_link_or_junction, is_sensitive_path

log = logging.getLogger(__name__)
MAX_INPUT_BYTES = 50_000_000
MAX_OUTPUT_BYTES = 20_000
MAX_FILE_BYTES = 5_000_000
DEFAULT_IMAGE = "engineering-agent-sandbox-python:0.1.0"
_TAR_EXTRACTOR = r'''import pathlib,sys,tarfile
root=pathlib.Path('/workspace')
with tarfile.open(fileobj=sys.stdin.buffer,mode='r|') as archive:
 for item in archive:
  parts=pathlib.PurePosixPath(item.name).parts
  if not parts or item.name.startswith('/') or any(part in ('','.', '..') for part in parts) or not item.isfile():
   raise SystemExit('unsafe sandbox archive entry')
  target=root.joinpath(*parts)
  if root not in target.resolve().parents:
   raise SystemExit('sandbox archive path escaped workspace')
  target.parent.mkdir(parents=True,exist_ok=True)
  source=archive.extractfile(item)
  if source is None: raise SystemExit('sandbox archive entry is unreadable')
  with source,target.open('xb') as output:
   while chunk:=source.read(65536): output.write(chunk)
'''


@dataclass(frozen=True)
class SandboxResult:
    available: bool
    passed: bool
    exit_code: int | None
    output: str
    duration_seconds: float


class DockerSandbox:
    def __init__(self, *, executable: str | Sequence[str] | None = None,
                 timeout_seconds: int | None = None, output_limit_bytes: int = MAX_OUTPUT_BYTES):
        selected = executable if executable is not None else shutil.which("docker")
        self.command = list(selected) if isinstance(selected, (list, tuple)) else ([selected] if selected else [])
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else settings.sandbox_timeout
        self.output_limit_bytes = max(1024, min(int(output_limit_bytes), MAX_OUTPUT_BYTES))
        self.default_image = getattr(settings, "sandbox_image", DEFAULT_IMAGE)

    def _docker(self, *args: str, timeout: int = 10) -> subprocess.CompletedProcess[str] | None:
        if not self.command:
            return None
        try:
            return subprocess.run([*self.command, *args], capture_output=True, text=True, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None

    def health(self) -> bool:
        result = self._docker("info", "--format", "{{.ServerVersion}}", timeout=10)
        return bool(result and result.returncode == 0)

    def ensure_image(self, image: str | None = None) -> bool:
        """Inspect the configured Python test image or build it from pinned local inputs."""
        image = image or self.default_image
        if not self.health():
            return False
        inspected = self._docker("image", "inspect", image, timeout=10)
        if inspected and inspected.returncode == 0:
            return True
        if image != self.default_image:
            return False
        context = Path(__file__).resolve().parents[1] / "sandbox"
        dockerfile = context / "Dockerfile.python"
        if not dockerfile.is_file() or not (context / "requirements-python.lock").is_file():
            log.error("Pinned Python sandbox image inputs are missing")
            return False
        built = self._docker("build", "--tag", image, "--file", str(dockerfile), str(context), timeout=900)
        if not built or built.returncode != 0:
            log.error("Could not build pinned Python sandbox image")
            return False
        return True

    def run(self, source: Path, command: str, *, image: str | None = None) -> SandboxResult:
        started_at = time.monotonic()
        image = image or self.default_image
        if not self.command or not self.health():
            return SandboxResult(False, False, None, "Docker Engine is unavailable; execution was not attempted.", 0)
        if not self.ensure_image(image):
            return SandboxResult(False, False, None, "The required sandbox image is unavailable; execution was not attempted.", 0)
        try:
            source_root = Path(source).resolve(strict=True)
            if not source_root.is_dir():
                raise ValueError("Sandbox source must be a directory")
        except (OSError, RuntimeError, ValueError):
            return SandboxResult(False, False, None, "Sandbox source directory is invalid.", time.monotonic() - started_at)

        container = "agent-run-" + uuid.uuid4().hex[:16]
        container_created = False
        result = SandboxResult(False, False, None, "Sandbox execution did not start.", 0)
        with tempfile.TemporaryDirectory(prefix="engineering-agent-sandbox-") as temporary:
            work = Path(temporary) / "workspace"
            try:
                self._copy_safe_tree(source_root, work)
            except (OSError, ValueError) as exc:
                return SandboxResult(False, False, None, f"Sandbox input rejected ({type(exc).__name__}).", time.monotonic() - started_at)

            exec_command = command
            req_file = self._find_requirements_file(work) if ("pytest" in command or "unittest" in command) else None
            if req_file is not None:
                ok, prep_error = self._prepare_python_wheels(work, req_file, image=image)
                if not ok:
                    return SandboxResult(
                        True,
                        False,
                        1,
                        f"Sandbox dependency preparation failed: {prep_error}"[-self.output_limit_bytes:],
                        time.monotonic() - started_at,
                    )
                req_rel = shlex.quote("/workspace/" + req_file.relative_to(work).as_posix())
                req_dir = req_file.parent.relative_to(work).as_posix()
                cd_prefix = f"cd {shlex.quote('/workspace/' + req_dir)} && " if req_dir != "." else ""
                exec_command = (
                    "python -m pip install --no-index --find-links /workspace/.sandbox-wheels "
                    f"--target /workspace/.sandbox-deps -r {req_rel} >/dev/null && "
                    f"{cd_prefix}PYTHONPATH=/workspace/.sandbox-deps${{PYTHONPATH:+:$PYTHONPATH}} "
                    f"PATH=/workspace/.sandbox-deps/bin:$PATH {command}"
                )

            create_args = [
                "create", "--name", container, "--network", "none", "--read-only",
                "--pids-limit", "128", "--memory", settings.sandbox_memory,
                "--memory-swap", settings.sandbox_memory, "--cpus", str(settings.sandbox_cpus),
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
                "--user", "65534:65534", "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=128m",
                "--tmpfs", "/workspace:rw,exec,nosuid,nodev,size=512m,uid=65534,gid=65534,mode=1777",
                "-e", "PYTHONDONTWRITEBYTECODE=1", "-w", "/workspace", image,
                "/bin/sh", "-lc", "while :; do sleep 3600; done",
            ]
            try:
                created = self._docker(*create_args, timeout=30)
                if not created or created.returncode != 0:
                    result = SandboxResult(False, False, created.returncode if created else None,
                                           "Sandbox container could not be created.", time.monotonic() - started_at)
                else:
                    container_created = True
                    started = self._docker("start", container, timeout=20)
                    if not started or started.returncode != 0:
                        result = SandboxResult(False, False, started.returncode if started else None,
                                               "Sandbox container could not be started.", time.monotonic() - started_at)
                    else:
                        copied, copy_output, copy_timed_out = self._copy_into_container(work, container)
                        if copy_timed_out:
                            self._docker("kill", container, timeout=5)
                            result = SandboxResult(False, False, None,
                                (copy_output + "\nSandbox input transfer timed out.")[-self.output_limit_bytes:],
                                time.monotonic() - started_at)
                        elif copied != 0:
                            result = SandboxResult(False, False, copied,
                                ("Sandbox input transfer failed. " + copy_output)[-self.output_limit_bytes:],
                                time.monotonic() - started_at)
                        else:
                            exit_code, output, timed_out = self._stream_exec(container, exec_command)
                            if timed_out:
                                self._docker("kill", container, timeout=5)
                                result = SandboxResult(True, False, None, output + "\nSandbox timed out; container termination requested.", time.monotonic() - started_at)
                            else:
                                result = SandboxResult(True, exit_code == 0, exit_code, output, time.monotonic() - started_at)
            except OSError as exc:
                result = SandboxResult(False, False, None, f"Sandbox launch failed ({type(exc).__name__}).", time.monotonic() - started_at)
            finally:
                if container_created:
                    removed = self._docker("rm", "--force", container, timeout=15)
                    if not removed or removed.returncode != 0:
                        log.error("Sandbox container cleanup failed", extra={"container": container})
                        result = SandboxResult(False, False, result.exit_code,
                                               (result.output + "\nSandbox cleanup failed; operator intervention may be required.")[-self.output_limit_bytes:],
                                               time.monotonic() - started_at)
        return result

    def _find_requirements_file(self, work: Path) -> Path | None:
        """Locate requirements.txt at workspace root or inside a single top-level project directory."""
        root_req = work / "requirements.txt"
        if root_req.is_file():
            return root_req
        skip_dirs = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".sandbox-wheels", ".sandbox-deps"}
        matches: list[Path] = []
        try:
            entries = sorted(work.iterdir(), key=lambda p: p.name)
        except OSError:
            return None
        for entry in entries:
            if entry.name.startswith(".") or entry.name in skip_dirs or is_link_or_junction(entry) or not entry.is_dir():
                continue
            candidate = entry / "requirements.txt"
            if candidate.is_file() and not is_link_or_junction(candidate):
                matches.append(candidate)
        return matches[0] if len(matches) == 1 else None

    def _prepare_python_wheels(self, work: Path, req_file: Path | None = None, *, image: str | None = None) -> tuple[bool, str]:
        """Download Linux wheels for requirements.txt on the host for offline container install."""
        req = req_file or self._find_requirements_file(work)
        if req is None or not req.is_file():
            return True, ""
        req_bytes = req.read_bytes()
        req_hash = __import__("hashlib").sha256(req_bytes).hexdigest()[:24]
        cache_dir = Path(getattr(settings, "storage_root", work.parent)) / "sandbox-wheels" / req_hash
        wheels = work / ".sandbox-wheels"
        wheels.mkdir(exist_ok=True)
        if cache_dir.is_dir() and any(cache_dir.glob("*.whl")):
            for whl in cache_dir.glob("*.whl"):
                shutil.copy2(whl, wheels / whl.name)
            return True, ""
        timeout = max(300, self.timeout_seconds)
        if self.command and Path(self.command[0]).name.lower().startswith("docker"):
            # Download inside the target Linux image so PEP 508 markers (e.g. sys_platform != "win32")
            # and platform wheels match the isolated --network none test container.
            dl_cmd = [
                *self.command, "run", "--rm", "-i", "--entrypoint", "/bin/sh",
                image or self.default_image, "-lc",
                "mkdir -p /tmp/w && cat >/tmp/req.txt && python -m pip download --no-cache-dir --prefer-binary -q -d /tmp/w -r /tmp/req.txt && tar -cf - -C /tmp/w .",
            ]
            try:
                proc = subprocess.run(
                    dl_cmd,
                    input=req_bytes,
                    capture_output=True,
                    timeout=timeout,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                return False, f"wheel download error ({type(exc).__name__})"
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or b"pip download failed").decode("utf-8", errors="replace").strip()
                return False, detail[-800:]
            with tarfile.open(fileobj=__import__("io").BytesIO(proc.stdout), mode="r:") as archive:
                for member in archive.getmembers():
                    name = member.name.removeprefix("./")
                    if member.isfile() and name and "/" not in name and "\\" not in name and not name.startswith("."):
                        src = archive.extractfile(member)
                        if src is not None:
                            (wheels / name).write_bytes(src.read())
            try:
                cache_dir.mkdir(parents=True, exist_ok=True)
                for whl in wheels.glob("*.whl"):
                    shutil.copy2(whl, cache_dir / whl.name)
            except OSError:
                pass
            return True, ""
        cmd = [
            sys.executable, "-m", "pip", "download", "--no-cache-dir",
            "--dest", str(wheels),
            "--python-version", "3.13",
            "--implementation", "cp",
            "--abi", "cp313",
            "--platform", "manylinux2014_x86_64",
            "--platform", "manylinux_2_17_x86_64",
            "--platform", "manylinux_2_28_x86_64",
            "--platform", "linux_x86_64",
            "--only-binary=:all:",
            "-r", str(req),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"wheel download error ({type(exc).__name__})"
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "pip download failed").strip()
            return False, detail[-800:]
        return True, ""

    def _copy_into_container(self, source: Path, container: str) -> tuple[int | None, str, bool]:
        """Stream filtered files through the Docker API, without host bind paths.

        Docker bind sources are resolved by the daemon's host namespace, which cannot
        see a temporary path inside a containerized worker. The tar stream avoids that.
        """
        archive = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
        try:
            with tarfile.open(fileobj=archive, mode="w") as tar:
                for current, _dirs, files in os.walk(source, followlinks=False):
                    current_path = Path(current)
                    for filename in files:
                        path = current_path / filename
                        try:
                            if not stat.S_ISREG(path.lstat().st_mode):
                                continue
                            tar.add(path, arcname=path.relative_to(source).as_posix(), recursive=False)
                        except FileNotFoundError:
                            continue
            archive.seek(0)
            args = [*self.command, "exec", "-i", container, "python", "-c", _TAR_EXTRACTOR]
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
            process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, bufsize=0, start_new_session=(os.name != "nt"),
                creationflags=creationflags)
            tail = bytearray()
            lock = threading.Lock()

            def drain_output() -> None:
                assert process.stdout is not None
                while True:
                    chunk = process.stdout.read(8192)
                    if not chunk:
                        break
                    with lock:
                        tail.extend(chunk)
                        if len(tail) > self.output_limit_bytes:
                            del tail[:len(tail) - self.output_limit_bytes]

            def write_archive() -> None:
                try:
                    assert process.stdin is not None
                    while chunk := archive.read(64 * 1024):
                        process.stdin.write(chunk)
                except (BrokenPipeError, OSError):
                    pass
                finally:
                    if process.stdin is not None:
                        process.stdin.close()

            reader = threading.Thread(target=drain_output, daemon=True, name="sandbox-copy-output")
            writer = threading.Thread(target=write_archive, daemon=True, name="sandbox-input-transfer")
            reader.start()
            writer.start()
            timed_out = False
            try:
                exit_code = process.wait(timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                self._terminate_process(process)
                exit_code = None
            writer.join(timeout=2)
            reader.join(timeout=2)
            if process.stdout is not None:
                process.stdout.close()
            with lock:
                output = bytes(tail).decode("utf-8", errors="replace")
            return exit_code, output, timed_out
        finally:
            archive.close()

    def _stream_exec(self, container: str, command: str) -> tuple[int | None, str, bool]:
        args = [*self.command, "exec", container, "/bin/sh", "-lc", command]
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0,
                                    start_new_session=(os.name != "nt"), creationflags=creationflags)
        tail = bytearray()
        lock = threading.Lock()

        def drain_output() -> None:
            assert process.stdout is not None
            while True:
                chunk = process.stdout.read(8192)
                if not chunk:
                    break
                with lock:
                    tail.extend(chunk)
                    if len(tail) > self.output_limit_bytes:
                        del tail[:len(tail) - self.output_limit_bytes]

        reader = threading.Thread(target=drain_output, daemon=True, name="sandbox-output-drain")
        reader.start()
        timed_out = False
        try:
            returncode = process.wait(timeout=self.timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            self._terminate_process(process)
            returncode = None
        reader.join(timeout=3)
        if process.stdout is not None:
            process.stdout.close()
        with lock:
            output = bytes(tail).decode("utf-8", errors="replace")
        return returncode, output, timed_out

    @staticmethod
    def _terminate_process(process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               capture_output=True, timeout=3, check=False)
            else:
                os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=2)
        except (OSError, subprocess.SubprocessError):
            try:
                process.kill()
            except OSError:
                pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
            process.wait(timeout=2)

    @staticmethod
    def _copy_safe_tree(source: Path, destination: Path) -> int:
        source_root = Path(source).resolve(strict=True)
        destination_root = Path(destination).resolve()
        if not source_root.is_dir() or source_root == destination_root or source_root in destination_root.parents:
            raise ValueError("Sandbox destination must be outside a valid source directory")
        skipped_dirs = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
        total = 0
        for current, dirs, files in os.walk(source_root, followlinks=False):
            current_path = Path(current)
            relative = current_path.relative_to(source_root)
            kept_dirs = []
            for dirname in dirs:
                entry = current_path / dirname
                if dirname in skipped_dirs or is_link_or_junction(entry):
                    continue
                if is_sensitive_path((dirname,)):
                    continue
                kept_dirs.append(dirname)
            dirs[:] = kept_dirs
            target_dir = destination_root / relative
            target_dir.mkdir(parents=True, exist_ok=True)
            for name in files:
                src = current_path / name
                if is_sensitive_path((name,)) or is_link_or_junction(src):
                    continue
                try:
                    before = src.lstat()
                    if not stat.S_ISREG(before.st_mode):
                        continue
                    resolved = src.resolve(strict=True)
                    if source_root not in resolved.parents:
                        raise ValueError("Sandbox input path escapes the project root")
                    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                    descriptor = os.open(src, flags)
                    try:
                        opened = os.fstat(descriptor)
                        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                            raise ValueError("Sandbox input changed while being copied")
                        if opened.st_size > MAX_FILE_BYTES:
                            raise ValueError("Sandbox input contains a file larger than 5 MB")
                        total += opened.st_size
                        if total > MAX_INPUT_BYTES:
                            raise ValueError("Sandbox input exceeds the 50 MB limit")
                        with os.fdopen(descriptor, "rb", closefd=False) as source_stream, (target_dir / name).open("wb") as target_stream:
                            shutil.copyfileobj(source_stream, target_stream, length=64 * 1024)
                    finally:
                        os.close(descriptor)
                except FileNotFoundError:
                    # Entries disappearing during a concurrent workspace update are omitted.
                    continue
        return total
