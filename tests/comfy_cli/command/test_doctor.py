"""Tests for `comfy doctor` — the preflight environment check."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import jsonschema
from typer.testing import CliRunner

from comfy_cli.cmdline import app
from comfy_cli.command import doctor

SCHEMAS_DIR = Path(__file__).resolve().parents[3] / "comfy_cli" / "schemas"


def _schema(name: str) -> dict:
    return json.loads((SCHEMAS_DIR / name).read_text())


class TestPython:
    def test_old_python_fails(self):
        result = doctor._check_python(version_info=(3, 9, 18), executable="/usr/bin/python3.9", in_venv=True)
        assert result.status == doctor.STATUS_FAIL
        assert result.fix

    def test_system_python_warns_about_venv(self):
        result = doctor._check_python(version_info=(3, 12, 10), executable="/usr/bin/python3", in_venv=False)
        assert result.status == doctor.STATUS_WARN
        assert "virtual environment" in (result.fix or "")

    def test_venv_supported_version_ok(self):
        result = doctor._check_python(version_info=(3, 12, 10), executable="/venv/bin/python", in_venv=True)
        assert result.status == doctor.STATUS_OK
        assert "3.12.10" in result.detail
        assert "virtual environment" in result.detail

    def test_newer_than_tested_range_warns(self):
        result = doctor._check_python(version_info=(3, 14, 0), executable="/venv/bin/python", in_venv=True)
        assert result.status == doctor.STATUS_WARN
        assert "3.13" in (result.fix or "")


def _fake_run(stdout: str = "git version 2.45.0\n", returncode: int = 0):
    def run(cmd, **kwargs):
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="")

    return run


class TestGit:
    def test_missing_git_fails(self, monkeypatch):
        monkeypatch.setattr(doctor, "resolve_binary", lambda name: None)
        result = doctor._check_git()
        assert result.status == doctor.STATUS_FAIL
        assert "not found" in result.detail

    def test_git_version_ok(self, monkeypatch):
        monkeypatch.setattr(doctor, "resolve_binary", lambda name: "/usr/bin/git")
        monkeypatch.setattr(doctor.subprocess, "run", _fake_run())
        result = doctor._check_git()
        assert result.status == doctor.STATUS_OK
        assert "git version 2.45.0" in result.detail

    def test_nonzero_exit_fails(self, monkeypatch):
        monkeypatch.setattr(doctor, "resolve_binary", lambda name: "/usr/bin/git")
        monkeypatch.setattr(doctor.subprocess, "run", _fake_run(stdout="", returncode=127))
        result = doctor._check_git()
        assert result.status == doctor.STATUS_FAIL


class TestGpu:
    def test_no_gpu_warns(self, monkeypatch):
        monkeypatch.setattr("comfy_cli.hardware.detect_hardware", lambda: {"gpu": None})
        result = doctor._check_gpu()
        assert result.status == doctor.STATUS_WARN
        assert result.fix

    def test_nvidia_gpu_ok_with_driver(self, monkeypatch):
        monkeypatch.setattr(
            "comfy_cli.hardware.detect_hardware",
            lambda: {
                "gpu": {
                    "vendor": "nvidia",
                    "model": "NVIDIA GeForce RTX 4090",
                    "vram_bytes": 24 * 1024**3,
                    "unified_memory": False,
                }
            },
        )
        monkeypatch.setattr("comfy_cli.cuda_detect.detect_cuda_driver_version", lambda: (12, 6))
        result = doctor._check_gpu()
        assert result.status == doctor.STATUS_OK
        assert "RTX 4090" in result.detail
        assert "24.0 GB VRAM" in result.detail
        assert "CUDA driver 12.6" in result.detail

    def test_apple_unified_memory_ok(self, monkeypatch):
        monkeypatch.setattr(
            "comfy_cli.hardware.detect_hardware",
            lambda: {"gpu": {"vendor": "apple", "model": "Apple M3 Max", "vram_bytes": None, "unified_memory": True}},
        )
        result = doctor._check_gpu()
        assert result.status == doctor.STATUS_OK
        assert "unified memory" in result.detail


class TestDisk:
    @staticmethod
    def _usage(free_gb: float):
        return SimpleNamespace(
            free=int(free_gb * 1024**3), total=int(100 * 1024**3), used=int((100 - free_gb) * 1024**3)
        )

    def test_low_disk_fails(self, monkeypatch, tmp_path):
        monkeypatch.setattr(doctor.shutil, "disk_usage", lambda path: self._usage(5))
        assert doctor._check_disk(str(tmp_path)).status == doctor.STATUS_FAIL

    def test_tight_disk_warns(self, monkeypatch, tmp_path):
        monkeypatch.setattr(doctor.shutil, "disk_usage", lambda path: self._usage(10))
        assert doctor._check_disk(str(tmp_path)).status == doctor.STATUS_WARN

    def test_plenty_of_disk_ok(self, monkeypatch, tmp_path):
        monkeypatch.setattr(doctor.shutil, "disk_usage", lambda path: self._usage(50))
        assert doctor._check_disk(str(tmp_path)).status == doctor.STATUS_OK

    def test_missing_target_falls_back_to_an_existing_parent(self, tmp_path):
        anchor = doctor._existing_anchor(str(tmp_path / "does" / "not" / "exist"))
        assert Path(anchor).exists()


class TestNetwork:
    def test_all_reachable_ok(self):
        result = doctor._check_network(probe=lambda url: True)
        assert result.status == doctor.STATUS_OK
        assert "GitHub" in result.detail

    def test_required_host_unreachable_fails(self):
        result = doctor._check_network(probe=lambda url: "github.com" not in url)
        assert result.status == doctor.STATUS_FAIL
        assert "GitHub" in result.detail

    def test_optional_host_unreachable_only_warns(self):
        result = doctor._check_network(probe=lambda url: "huggingface.co" not in url)
        assert result.status == doctor.STATUS_WARN
        assert "Hugging Face" in result.detail

    def test_skip_network(self):
        result = doctor._check_network(skipped=True, probe=lambda url: False)
        assert result.status == doctor.STATUS_SKIP


class TestWorkspaceChecks:
    def test_missing_workspace_warns(self):
        result = doctor._check_workspace({"path": None, "exists": False})
        assert result.status == doctor.STATUS_WARN

    def test_nonexistent_workspace_warns(self, tmp_path):
        result = doctor._check_workspace({"path": str(tmp_path / "ComfyUI"), "exists": False})
        assert result.status == doctor.STATUS_WARN
        assert "does not exist" in result.detail

    def test_existing_workspace_ok(self, tmp_path):
        result = doctor._check_workspace({"path": str(tmp_path), "exists": True})
        assert result.status == doctor.STATUS_OK

    def test_checkpoint_skipped_without_workspace(self):
        assert doctor._check_checkpoint({"path": None, "exists": False}).status == doctor.STATUS_SKIP

    def test_checkpoint_warns_when_none(self, tmp_path):
        (tmp_path / "models" / "checkpoints").mkdir(parents=True)
        result = doctor._check_checkpoint({"path": str(tmp_path), "exists": True})
        assert result.status == doctor.STATUS_WARN
        assert "No checkpoint" in result.detail

    def test_checkpoint_ok_when_present(self, tmp_path):
        ckpt = tmp_path / "models" / "checkpoints"
        ckpt.mkdir(parents=True)
        (ckpt / "v1-5-pruned-emaonly-fp16.safetensors").write_bytes(b"0")
        (ckpt / "notes.txt").write_text("not a model")
        result = doctor._check_checkpoint({"path": str(tmp_path), "exists": True})
        assert result.status == doctor.STATUS_OK
        assert "1 file(s)" in result.detail


class TestServer:
    def test_running_ok(self, monkeypatch):
        monkeypatch.setattr("comfy_cli.local_address.resolve_local_host_port", lambda *a, **k: ("127.0.0.1", 8188))
        monkeypatch.setattr("comfy_cli.env_checker.check_comfy_server_running", lambda **kwargs: True)
        result = doctor._check_server()
        assert result.status == doctor.STATUS_OK
        assert "http://127.0.0.1:8188" in result.detail

    def test_not_running_warns(self, monkeypatch):
        monkeypatch.setattr("comfy_cli.local_address.resolve_local_host_port", lambda *a, **k: ("127.0.0.1", 8188))
        monkeypatch.setattr("comfy_cli.env_checker.check_comfy_server_running", lambda **kwargs: False)
        result = doctor._check_server()
        assert result.status == doctor.STATUS_WARN
        assert result.fix


class TestRunChecks:
    def test_uses_workspace_for_disk_and_checkpoint_and_keeps_order(self, monkeypatch):
        seen: list[tuple[str, object]] = []
        workspace = {"path": "/tmp/ComfyUI", "exists": True}
        monkeypatch.setattr(doctor, "_workspace_snapshot", lambda: workspace)
        monkeypatch.setattr(doctor, "_check_python", lambda: SimpleNamespace(id="python"))
        monkeypatch.setattr(doctor, "_check_git", lambda: SimpleNamespace(id="git"))
        monkeypatch.setattr(doctor, "_check_gpu", lambda: SimpleNamespace(id="gpu"))
        monkeypatch.setattr(
            doctor, "_check_disk", lambda target=None: seen.append(("disk", target)) or SimpleNamespace(id="disk")
        )
        monkeypatch.setattr(doctor, "_check_network", lambda skipped=False: SimpleNamespace(id="network"))
        monkeypatch.setattr(doctor, "_check_workspace", lambda ws: SimpleNamespace(id="workspace"))
        monkeypatch.setattr(
            doctor, "_check_checkpoint", lambda ws: seen.append(("checkpoint", ws)) or SimpleNamespace(id="checkpoint")
        )
        monkeypatch.setattr(doctor, "_check_server", lambda: SimpleNamespace(id="server"))

        checks = doctor.run_checks(skip_network=True)

        assert [c.id for c in checks] == [
            "python",
            "git",
            "gpu",
            "disk",
            "network",
            "workspace",
            "checkpoint",
            "server",
        ]
        assert seen == [("disk", "/tmp/ComfyUI"), ("checkpoint", workspace)]

    def test_summarize_counts_every_status(self):
        checks = [
            doctor.Check("a", "A", doctor.STATUS_OK, "ok"),
            doctor.Check("b", "B", doctor.STATUS_WARN, "warn"),
            doctor.Check("c", "C", doctor.STATUS_FAIL, "fail"),
            doctor.Check("d", "D", doctor.STATUS_SKIP, "skip"),
        ]
        assert doctor.summarize(checks) == {"ok": 1, "warn": 1, "fail": 1, "skip": 1}


def _invoke(*args: str):
    result = CliRunner().invoke(app, list(args))
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    envelope = json.loads(lines[-1]) if lines and lines[-1].startswith("{") else None
    return result, envelope


class TestDoctorCli:
    def test_ready_envelope_validates(self, monkeypatch):
        checks = [
            doctor.Check("python", "Python", doctor.STATUS_OK, "Python 3.12.10"),
            doctor.Check("server", "ComfyUI server", doctor.STATUS_WARN, "Not running.", "comfy launch --background"),
        ]
        monkeypatch.setattr(doctor, "run_checks", lambda skip_network=False: checks)

        result, envelope = _invoke("--json", "doctor", "--skip-network")

        assert result.exit_code == 0, result.output
        assert envelope["ok"] is True
        assert envelope["command"] == "doctor"
        jsonschema.validate(envelope["data"], _schema("doctor.json"))
        assert envelope["data"]["ready"] is True
        assert envelope["data"]["summary"] == {"ok": 1, "warn": 1, "fail": 0, "skip": 0}

    def test_failed_check_exits_nonzero_with_error_code(self, monkeypatch):
        checks = [
            doctor.Check("git", "Git", doctor.STATUS_FAIL, "git missing", "Install Git"),
            doctor.Check("python", "Python", doctor.STATUS_OK, "Python 3.12.10"),
        ]
        monkeypatch.setattr(doctor, "run_checks", lambda skip_network=False: checks)

        result, envelope = _invoke("--json", "doctor", "--skip-network")

        assert result.exit_code == 1, result.output
        assert envelope["ok"] is False
        assert envelope["error"]["code"] == "doctor_checks_failed"
        jsonschema.validate(envelope["data"], _schema("doctor.json"))
        assert envelope["data"]["ready"] is False
        assert envelope["data"]["checks"][0]["status"] == "fail"

    def test_skip_network_flag_is_forwarded(self, monkeypatch):
        seen: list[bool] = []

        def fake_run_checks(*, skip_network=False):
            seen.append(skip_network)
            return [doctor.Check("python", "Python", doctor.STATUS_OK, "ok")]

        monkeypatch.setattr(doctor, "run_checks", fake_run_checks)

        result, _ = _invoke("--json", "doctor", "--skip-network")

        assert result.exit_code == 0, result.output
        assert seen == [True]

    def test_pretty_output_lists_checks_and_fix_hints(self, monkeypatch):
        checks = [
            doctor.Check("python", "Python", doctor.STATUS_OK, "Python 3.12.10"),
            doctor.Check("gpu", "GPU", doctor.STATUS_WARN, "No GPU detected.", "install with --cpu"),
            doctor.Check("git", "Git", doctor.STATUS_FAIL, "git missing", "Install Git"),
        ]
        monkeypatch.setattr(doctor, "run_checks", lambda skip_network=False: checks)

        result, _ = _invoke("--no-json", "doctor", "--skip-network")

        assert result.exit_code == 1, result.output
        assert "GPU" in result.stdout
        assert "install with --cpu" in result.stdout
        assert "1 check(s) failed" in result.stdout
