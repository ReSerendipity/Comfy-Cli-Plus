"""``comfy doctor`` — preflight checks for a local ComfyUI setup.

Checks the prerequisites documented in the README before installing or running
ComfyUI locally: Python version, Git, GPU/driver, disk space and network
reachability — plus ComfyUI workspace, checkpoint presence and local server
status. Read-only: nothing is installed, downloaded or changed.

Exit status is 0 when no check fails (warnings alone stay 0) and 1 when at
least one required check fails. ``comfy --json doctor`` emits one ``envelope/1``
whose ``data`` validates against ``schemas/doctor.json``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape

from comfy_cli import tracking
from comfy_cli._safe_exec import resolve_binary
from comfy_cli.output import get_renderer

STATUS_OK = "ok"
STATUS_WARN = "warn"
STATUS_FAIL = "fail"
STATUS_SKIP = "skip"

MIN_PYTHON = (3, 10)
TESTED_PYTHON_MAX = (3, 13)
MIN_FREE_DISK_BYTES = 8 * 1024**3
WARN_FREE_DISK_BYTES = 15 * 1024**3

#: (label, url, required) — a required host gates the overall network verdict.
NETWORK_HOSTS: tuple[tuple[str, str, bool], ...] = (
    ("GitHub", "https://github.com", True),
    ("PyPI", "https://pypi.org/simple/", True),
    ("PyTorch wheels", "https://download.pytorch.org/whl/", True),
    ("Hugging Face", "https://huggingface.co", False),
    ("Comfy Registry", "https://registry.comfy.org", False),
)
NETWORK_TIMEOUT_SECONDS = 4.0

CHECKPOINT_SUFFIXES = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf")


@dataclass(frozen=True)
class Check:
    """One doctor row: stable id, human title, verdict, evidence and a fix hint."""

    id: str
    title: str
    status: str
    detail: str
    fix: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return asdict(self)


def _in_virtual_env() -> bool:
    """True inside a venv/conda/tool environment, even when VIRTUAL_ENV is unset (pipx/uv tool)."""
    if os.environ.get("VIRTUAL_ENV") or os.environ.get("CONDA_PREFIX"):
        return True
    return sys.prefix != sys.base_prefix


def _check_python(
    version_info: tuple[int, int, int] | None = None,
    executable: str | None = None,
    in_venv: bool | None = None,
) -> Check:
    major, minor, micro = version_info or tuple(sys.version_info[:3])
    exe = executable or sys.executable
    venv = _in_virtual_env() if in_venv is None else in_venv
    version = f"{major}.{minor}.{micro}"
    env_label = "virtual environment" if venv else "system interpreter"
    detail = f"Python {version} · {exe} · {env_label}"

    if (major, minor) < MIN_PYTHON:
        return Check(
            "python",
            "Python",
            STATUS_FAIL,
            detail,
            "ComfyUI and comfy-cli require Python 3.10 or newer; install Python 3.10–3.13 and recreate the virtual environment.",
        )

    fixes: list[str] = []
    if (major, minor) > TESTED_PYTHON_MAX:
        fixes.append(
            "This Python is newer than the versions upstream CI tests (3.10–3.13); use 3.13 if you hit issues."
        )
    if not venv:
        fixes.append(
            "Activate a virtual environment (`python -m venv .venv`) before `comfy install` so PyTorch and ComfyUI do not land in the system Python."
        )
    if fixes:
        return Check("python", "Python", STATUS_WARN, detail, " ".join(fixes))
    return Check("python", "Python", STATUS_OK, detail)


def _check_git() -> Check:
    git = resolve_binary("git")
    if git is None:
        return Check(
            "git",
            "Git",
            STATUS_FAIL,
            "git executable not found on PATH.",
            "Install Git (https://git-scm.com/downloads), reopen the terminal, and re-run `comfy doctor`.",
        )
    try:
        result = subprocess.run([git, "--version"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return Check(
            "git", "Git", STATUS_FAIL, f"git at {git} could not be run: {exc}", "Reinstall Git and check PATH."
        )
    if result.returncode != 0:
        message = (result.stderr or result.stdout or "").strip() or f"exit code {result.returncode}"
        return Check("git", "Git", STATUS_FAIL, f"git at {git} failed: {message}", "Reinstall Git and check PATH.")
    lines = (result.stdout or result.stderr or "").strip().splitlines()
    version = lines[0] if lines else "git"
    return Check("git", "Git", STATUS_OK, f"{version} · {git}")


def _check_gpu() -> Check:
    from comfy_cli.hardware import detect_hardware

    hw = detect_hardware() or {}
    gpu = hw.get("gpu")
    if not gpu:
        return Check(
            "gpu",
            "GPU",
            STATUS_WARN,
            "No GPU detected.",
            "Local generation falls back to the CPU (`comfy install --cpu`, slow), or route runs to Comfy Cloud (`--where cloud`).",
        )

    vendor = str(gpu.get("vendor") or "").upper()
    model = gpu.get("model") or vendor or "unknown GPU"
    vram = gpu.get("vram_bytes")
    if gpu.get("unified_memory"):
        memory = "unified memory"
    elif isinstance(vram, int | float):
        memory = f"{vram / (1024**3):.1f} GB VRAM"
    else:
        memory = "VRAM unknown"
    detail = f"{model} ({vendor}, {memory})" if vendor else f"{model} ({memory})"

    if vendor == "NVIDIA":
        try:
            from comfy_cli.cuda_detect import detect_cuda_driver_version

            driver = detect_cuda_driver_version()
            if driver:
                detail += f" · CUDA driver {driver[0]}.{driver[1]}"
        except Exception:  # noqa: BLE001 - a driver probe must never break doctor
            pass
    return Check("gpu", "GPU", STATUS_OK, detail)


def _existing_anchor(path: str | None) -> str:
    """The nearest existing path for ``path`` (for disk_usage), else the home directory."""
    if path:
        candidate = Path(os.path.abspath(os.path.expanduser(path)))
        for parent in (candidate, *candidate.parents):
            if parent.exists():
                return str(parent)
    return str(Path.home())


def _check_disk(target: str | None = None) -> Check:
    path = _existing_anchor(target)
    try:
        usage = shutil.disk_usage(path)
    except OSError as exc:
        return Check("disk", "Disk", STATUS_WARN, f"Could not read free space for {path}: {exc}", None)

    free_gb = usage.free / (1024**3)
    total_gb = usage.total / (1024**3)
    detail = f"{free_gb:.1f} GB free of {total_gb:.0f} GB at {path}"
    if usage.free < MIN_FREE_DISK_BYTES:
        return Check(
            "disk",
            "Disk",
            STATUS_FAIL,
            detail,
            "A fresh `comfy install` needs roughly 8–10 GB plus room for models; free space or use another workspace location (`comfy --workspace=<path> install`).",
        )
    if usage.free < WARN_FREE_DISK_BYTES:
        return Check(
            "disk",
            "Disk",
            STATUS_WARN,
            detail,
            "Enough for the install, but checkpoints add 2–7 GB each; free up space before downloading models.",
        )
    return Check("disk", "Disk", STATUS_OK, detail)


def _probe_host(url: str, timeout: float = NETWORK_TIMEOUT_SECONDS) -> bool:
    """True when an HTTP response comes back for ``url`` (any status counts as reachable)."""
    import urllib.error
    import urllib.request

    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "comfy-cli-doctor"})
    try:
        with urllib.request.urlopen(request, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True  # the server answered; reachability is what is being tested
    except Exception:  # noqa: BLE001 - URLError, timeouts, TLS/DNS errors all mean unreachable
        return False


def _check_network(
    skipped: bool = False,
    probe=None,
) -> Check:
    if skipped:
        return Check("network", "Network", STATUS_SKIP, "Skipped (--skip-network).", None)

    probe = probe or _probe_host
    with ThreadPoolExecutor(max_workers=len(NETWORK_HOSTS)) as pool:
        reachable = list(pool.map(lambda host: probe(host[1]), NETWORK_HOSTS))

    ok_labels = [label for (label, _, _), up in zip(NETWORK_HOSTS, reachable) if up]
    missing_required = [label for (label, _, required), up in zip(NETWORK_HOSTS, reachable) if not up and required]
    missing_optional = [label for (label, _, required), up in zip(NETWORK_HOSTS, reachable) if not up and not required]

    if missing_required:
        detail = f"Unreachable: {', '.join(missing_required)}"
        if missing_optional:
            detail += f"; also unreachable: {', '.join(missing_optional)}"
        return Check(
            "network",
            "Network",
            STATUS_FAIL,
            detail,
            "Check your network, proxy or VPN (`HTTPS_PROXY` is honored by pip/uv; git uses its own `http.proxy`), then run `comfy doctor` again.",
        )
    if missing_optional:
        return Check(
            "network",
            "Network",
            STATUS_WARN,
            f"Unreachable: {', '.join(missing_optional)} (optional hosts)",
            "Model downloads from Hugging Face or custom nodes from the Comfy Registry may fail; the core install can still proceed.",
        )
    return Check("network", "Network", STATUS_OK, f"Reachable: {', '.join(ok_labels)}")


def _workspace_snapshot() -> dict:
    """The selected workspace (same resolution as `comfy which`); never raises."""
    from comfy_cli.workspace_manager import WorkspaceManager

    try:
        return WorkspaceManager().discovery_data()
    except Exception as exc:  # noqa: BLE001 - discovery failure becomes a warning row, not a crash
        return {"path": None, "type": None, "exists": False, "error": str(exc)}


def _check_workspace(workspace: dict) -> Check:
    path = workspace.get("path")
    if not path:
        return Check(
            "workspace",
            "ComfyUI workspace",
            STATUS_WARN,
            "No ComfyUI workspace selected.",
            "Run `comfy install --fast-deps` to create one (default: ~/comfy/ComfyUI), or point at an existing checkout with `comfy set-default <path>`.",
        )
    if not workspace.get("exists"):
        return Check(
            "workspace",
            "ComfyUI workspace",
            STATUS_WARN,
            f"Workspace directory does not exist: {path}",
            "Run `comfy install --fast-deps`, or fix the path with `comfy set-default <path>`.",
        )
    return Check("workspace", "ComfyUI workspace", STATUS_OK, str(path))


def _check_checkpoint(workspace: dict) -> Check:
    path = workspace.get("path")
    if not path or not workspace.get("exists"):
        return Check("checkpoint", "Checkpoint", STATUS_SKIP, "Skipped: no installed ComfyUI workspace.", None)

    ckpt_dir = Path(str(path)) / "models" / "checkpoints"
    found: list[str] = []
    if ckpt_dir.is_dir():
        for entry in sorted(ckpt_dir.iterdir()):
            if entry.is_file() and entry.suffix.lower() in CHECKPOINT_SUFFIXES:
                found.append(entry.name)
    if not found:
        return Check(
            "checkpoint",
            "Checkpoint",
            STATUS_WARN,
            f"No checkpoint found in {ckpt_dir}.",
            "Download one with `comfy model download --url <URL> --type checkpoints`; the bundled `--prompt` graph needs one.",
        )
    sample = ", ".join(found[:3]) + (" …" if len(found) > 3 else "")
    return Check("checkpoint", "Checkpoint", STATUS_OK, f"{len(found)} file(s) in models/checkpoints: {sample}")


def _check_server() -> Check:
    try:
        from comfy_cli.config_manager import ConfigManager
        from comfy_cli.env_checker import _display_url, check_comfy_server_running
        from comfy_cli.local_address import resolve_local_host_port

        host, port = resolve_local_host_port(None, None, background=ConfigManager().background)
        url = _display_url(host, port)
        running = check_comfy_server_running(port=port, host=host, timeout=0.5)
    except Exception as exc:  # noqa: BLE001 - a probe failure becomes a skipped row, not a crash
        return Check("server", "ComfyUI server", STATUS_SKIP, f"Could not probe the local server: {exc}", None)
    if running:
        return Check("server", "ComfyUI server", STATUS_OK, f"Running at {url}")
    return Check(
        "server",
        "ComfyUI server",
        STATUS_WARN,
        f"Not running at {url}.",
        "Start it with `comfy launch --background`, or point at another server with COMFY_LOCAL_URL.",
    )


def run_checks(*, skip_network: bool = False) -> list[Check]:
    """Run every preflight check once, in display order."""
    workspace = _workspace_snapshot()
    workspace_path = workspace.get("path") if workspace.get("exists") else None
    return [
        _check_python(),
        _check_git(),
        _check_gpu(),
        _check_disk(workspace_path),
        _check_network(skip_network),
        _check_workspace(workspace),
        _check_checkpoint(workspace),
        _check_server(),
    ]


def summarize(checks: list[Check]) -> dict[str, int]:
    summary = {STATUS_OK: 0, STATUS_WARN: 0, STATUS_FAIL: 0, STATUS_SKIP: 0}
    for check in checks:
        summary[check.status] = summary.get(check.status, 0) + 1
    return summary


_STATUS_STYLES = {
    STATUS_OK: ("✓", "green", "OK"),
    STATUS_WARN: ("!", "yellow", "WARN"),
    STATUS_FAIL: ("✗", "red", "FAIL"),
    STATUS_SKIP: ("-", "dim", "SKIP"),
}


def _print_pretty(checks: list[Check], summary: dict[str, int]) -> None:
    from rich.table import Table

    console = get_renderer().console()
    table = Table(show_header=True, header_style="bold magenta", border_style="dim", pad_edge=False, expand=True)
    table.add_column("Check", style="bold cyan", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Detail", overflow="fold")
    for check in checks:
        symbol, color, label = _STATUS_STYLES.get(check.status, ("?", "dim", check.status.upper()))
        table.add_row(escape(check.title), f"[{color}]{symbol} {label}[/{color}]", escape(check.detail))
    console.print(table)
    console.print()

    for check in checks:
        if check.fix and check.status in (STATUS_WARN, STATUS_FAIL):
            color = _STATUS_STYLES[check.status][1]
            console.print(f"[{color}]{escape(check.title)}:[/] {escape(check.fix)}")

    if summary.get(STATUS_FAIL):
        console.print(f"[bold red]{summary[STATUS_FAIL]} check(s) failed[/] — fix them and run `comfy doctor` again.")
    elif summary.get(STATUS_WARN):
        console.print(
            f"[yellow]{summary[STATUS_WARN]} warning(s)[/], no failures — setup is usable; review the hints above."
        )
    else:
        console.print("[bold green]All checks passed — ready to install and run ComfyUI locally.[/bold green]")


@tracking.track_command("doctor")
def doctor_cmd(
    skip_network: Annotated[
        bool,
        typer.Option("--skip-network", help="Skip the network reachability probes (offline use or slow proxies)."),
    ] = False,
) -> None:
    """Check this machine against the prerequisites for installing and running ComfyUI locally."""
    renderer = get_renderer()
    checks = run_checks(skip_network=skip_network)
    summary = summarize(checks)
    failed = [check for check in checks if check.status == STATUS_FAIL]
    payload = {
        "checks": [check.to_dict() for check in checks],
        "summary": summary,
        "ready": not failed,
    }

    if renderer.is_pretty():
        _print_pretty(checks, summary)

    if failed:
        names = ", ".join(check.title for check in failed)
        renderer.emit(
            payload,
            command="doctor",
            ok=False,
            error={
                "code": "doctor_checks_failed",
                "message": f"{len(failed)} required check(s) failed: {names}.",
                "hint": "fix each failed check (its `fix` field says how), then run `comfy doctor` again",
            },
        )
        raise typer.Exit(code=1)

    renderer.emit(payload, command="doctor")
