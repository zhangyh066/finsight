import argparse
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scripts import start_finsight as launcher


@pytest.mark.parametrize("port", [1, 8100, 3000, 65535])
def test_valid_ports_are_accepted(port):
    assert launcher.port_number(str(port)) == port


@pytest.mark.parametrize("port", [-1, 0, 65536, 100000])
def test_invalid_ports_are_rejected(port):
    with pytest.raises(argparse.ArgumentTypeError):
        launcher.port_number(str(port))


def test_occupied_port_fails_without_touching_existing_service():
    with socket.socket() as listener:
        listener.bind((launcher.HOST, 0))
        port = listener.getsockname()[1]
        listener.listen()
        with pytest.raises(launcher.StartupError, match="未停止任何现有进程"):
            launcher.check_ports(port, port + 1)


def test_launcher_does_not_start_two_services_on_one_port():
    with pytest.raises(launcher.StartupError, match="不能相同"):
        launcher.check_ports(8100, 8100)


def test_process_is_stopped_and_log_is_closed(tmp_path):
    service = launcher.Service(
        "lifecycle-test",
        [sys.executable, "-c", "import time; time.sleep(60)"],
        os.environ.copy(),
        launcher.ROOT,
        tmp_path,
    )
    log_handle = service.log_handle
    service.stop()
    assert service.process.poll() is not None
    assert log_handle.closed
    assert (tmp_path / "lifecycle-test.log").is_file()


def test_failed_process_start_closes_log(tmp_path):
    with pytest.raises(launcher.StartupError, match="无法启动"):
        launcher.Service(
            "missing-test",
            [str(tmp_path / "missing-python"), "--version"],
            os.environ.copy(),
            launcher.ROOT,
            tmp_path,
        )


def test_production_cannot_skip_a_missing_build(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "WEB_ROOT", tmp_path)
    (tmp_path / "node_modules").mkdir()
    with pytest.raises(launcher.StartupError, match="没有可复用的生产构建"):
        launcher.prepare_frontend("npm", False, True, True)


def test_frontend_build_is_explicit_and_uses_the_project_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "WEB_ROOT", tmp_path)
    (tmp_path / "node_modules").mkdir()
    calls = []

    def runner(command, cwd, check):
        calls.append((command, cwd, check))

    launcher.prepare_frontend("npm", False, False, False, runner)
    assert calls == [(["npm", "run", "build"], tmp_path, True)]


def test_missing_dependencies_cannot_be_hidden_by_skip_install(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "WEB_ROOT", tmp_path)
    with pytest.raises(launcher.StartupError, match="node_modules"):
        launcher.prepare_frontend("npm", False, False, True)


def test_wait_for_http_reports_child_exit_instead_of_fake_success(tmp_path):
    service = launcher.Service(
        "exit-test",
        [sys.executable, "-c", "raise SystemExit(7)"],
        os.environ.copy(),
        launcher.ROOT,
        tmp_path,
    )
    try:
        deadline = time.monotonic() + 5
        while service.process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        with pytest.raises(launcher.StartupError, match="退出码 7"):
            launcher.wait_for_http("http://127.0.0.1:1", service, timeout_seconds=1)
    finally:
        service.stop()


def test_health_fetch_uses_the_project_http_client_without_environment_proxy(monkeypatch):
    calls = []

    def get(url, timeout, trust_env):
        calls.append((url, timeout, trust_env))
        class Response:
            status_code = 200
        return Response()

    monkeypatch.setattr(launcher.httpx, "get", get)
    assert launcher.fetch_status("http://127.0.0.1:8100/api/health") == 200
    assert calls == [("http://127.0.0.1:8100/api/health", 10, False)]


def test_smoke_arguments_are_parseable_without_browser():
    args = launcher.arguments(["--no-browser", "--skip-build", "--smoke-test"])
    assert args.no_browser is True
    assert args.skip_build is True
    assert args.smoke_test is True


def test_launcher_documents_only_local_http_ports():
    source = (launcher.ROOT / "scripts" / "start_finsight.bat").read_text(encoding="utf-8")
    assert "start_finsight.py" in source
    assert (launcher.ROOT / "scripts" / "start_finsight.sh").is_file()
    assert launcher.HOST == "127.0.0.1"


def test_existing_venv_is_used_even_when_launcher_python_is_old(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher.sys, "version_info", (3, 8, 1))
    python = tmp_path / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.touch()
    monkeypatch.setattr(launcher, "runtime_available", lambda value: value == str(python))
    assert launcher.ensure_python(False) == str(python)


def test_incompatible_existing_venv_is_not_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    python = tmp_path / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.touch()
    monkeypatch.setattr(launcher, "runtime_available", lambda value: False)
    monkeypatch.setattr(launcher, "supported_python", lambda value: False)
    monkeypatch.setattr(
        launcher.subprocess, "run",
        lambda *args, **kwargs: pytest.fail("不应通过安装或重建覆盖不兼容环境"),
    )
    with pytest.raises(launcher.StartupError, match="未自动覆盖"):
        launcher.ensure_python(False)


def test_old_host_can_use_an_explicit_python_313_launcher(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher.os, "name", "nt")
    monkeypatch.setattr(launcher.sys, "version_info", (3, 8, 1))
    monkeypatch.setattr(launcher.shutil, "which", lambda name: "py-launcher" if name == "py" else None)
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(launcher.subprocess, "run", run)
    assert launcher.ensure_python(False) == str(tmp_path / ".venv" / "Scripts/python.exe")
    assert calls[0][:2] == ["py-launcher", "-3.13"]
    assert calls[1][2:4] == ["-m", "venv"]
    assert calls[2][1:3] == ["-m", "pip"]


def test_windows_and_unix_launchers_prefer_the_project_venv():
    windows = (launcher.ROOT / "scripts" / "start_finsight.bat").read_text(encoding="utf-8")
    unix = (launcher.ROOT / "scripts" / "start_finsight.sh").read_text(encoding="utf-8")
    assert 'if exist ".venv\\Scripts\\python.exe"' in windows
    assert windows.index('if exist ".venv\\Scripts\\python.exe"') < windows.index("py -3")
    assert "if errorlevel 1" in windows
    assert "%errorlevel%" not in windows
    assert '.venv/bin/python' in unix
