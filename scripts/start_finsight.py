from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

import httpx


ROOT = Path(__file__).resolve().parent.parent
WEB_ROOT = ROOT / "web"
LOG_DIR = ROOT / "logs" / "finsight"
HOST = "127.0.0.1"


class StartupError(RuntimeError):
    pass


def port_number(value: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("端口必须在 1–65535 之间")
    return port


def arguments(argv=None):
    parser = argparse.ArgumentParser(description="启动 FinSight API 与 Web，并在退出时清理子进程")
    parser.add_argument("--api-port", type=port_number, default=8100)
    parser.add_argument("--web-port", type=port_number, default=3000)
    parser.add_argument("--dev", action="store_true", help="使用 Next.js 开发模式，不执行生产构建")
    parser.add_argument("--skip-build", action="store_true", help="复用已有生产构建")
    parser.add_argument("--skip-install", action="store_true", help="缺少依赖时直接失败，不自动安装")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--fincuge", choices=("auto", "off", "required"), default="auto")
    parser.add_argument("--smoke-test", action="store_true", help="验证 API 与 Web 后自动停止")
    return parser.parse_args(argv)


def check_ports(api_port: int, web_port: int) -> None:
    if api_port == web_port:
        raise StartupError("API 与 Web 端口不能相同")
    occupied = []
    for port in (api_port, web_port):
        with socket.socket() as connection:
            if connection.connect_ex((HOST, port)) == 0:
                occupied.append(port)
    if occupied:
        raise StartupError(
            f"端口 {', '.join(map(str, occupied))} 已被占用；未停止任何现有进程，请更换启动端口"
        )


def runtime_available(python: str) -> bool:
    return subprocess.run(
        [python, "-c", "import sys; assert sys.version_info >= (3, 13); import fastapi, uvicorn, httpx, akshare"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    ).returncode == 0


def supported_python(python: str) -> bool:
    return subprocess.run(
        [python, "-c", "import sys; assert sys.version_info >= (3, 13)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    ).returncode == 0


def ensure_python(skip_install: bool) -> str:
    environment = ROOT / ".venv"
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if python.is_file():
        if runtime_available(str(python)):
            return str(python)
        if not supported_python(str(python)):
            raise StartupError("项目 .venv 不是 Python 3.13 或更高版本；未自动覆盖，请修复该环境")
        if skip_install:
            raise StartupError("项目 .venv 缺少 FastAPI、Uvicorn 或 httpx；请去掉 --skip-install 安装依赖")
    elif skip_install:
        if runtime_available(sys.executable):
            return sys.executable
        raise StartupError("需要 Python 3.13 及运行依赖；请先安装，或去掉 --skip-install")
    else:
        bootstrap = [sys.executable]
        if sys.version_info < (3, 13):
            alternative = shutil.which("python3.13")
            if alternative:
                bootstrap = [alternative]
            elif os.name == "nt" and shutil.which("py"):
                bootstrap = [shutil.which("py"), "-3.13"]
            else:
                raise StartupError("未找到 Python 3.13；未自动下载 Python 或覆盖现有环境")
        if subprocess.run(
            [*bootstrap, "-c", "import sys; assert sys.version_info >= (3, 13)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode != 0:
            raise StartupError("未找到 Python 3.13；请安装后重试，或先修复项目 .venv")
        subprocess.run([*bootstrap, "-m", "venv", str(environment)], cwd=ROOT, check=True)
    if not skip_install:
        subprocess.run(
            [str(python), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")],
            cwd=ROOT,
            check=True,
        )
    if not runtime_available(str(python)):
        raise StartupError("Python 运行依赖不可用，请检查安装日志")
    return str(python)


def ensure_node(skip_install: bool) -> tuple[str, str]:
    node = shutil.which("node")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm") or shutil.which("npm")
    if not node or not npm:
        raise StartupError("未找到 Node.js 与 npm；请先安装 Node.js 24")
    result = subprocess.run([node, "--version"], capture_output=True, text=True, check=True)
    major = int(result.stdout.strip().lstrip("v").split(".", 1)[0])
    if major < 24:
        raise StartupError(f"当前 Node.js 为 {result.stdout.strip()}，请使用 Node.js 24 或更高版本")
    if skip_install and not (WEB_ROOT / "node_modules").is_dir():
        raise StartupError("缺少 web/node_modules；请运行 npm ci，或去掉 --skip-install")
    return node, npm


def prepare_frontend(npm: str, dev: bool, skip_build: bool, skip_install: bool, runner=subprocess.run) -> None:
    if not (WEB_ROOT / "node_modules").is_dir():
        if skip_install:
            raise StartupError("缺少 web/node_modules；请运行 npm ci，或去掉 --skip-install")
        runner([npm, "ci"], cwd=WEB_ROOT, check=True)
    if dev or skip_build:
        if skip_build and not dev and not (WEB_ROOT / ".next" / "BUILD_ID").is_file():
            raise StartupError("没有可复用的生产构建；请去掉 --skip-build")
        return
    runner([npm, "run", "build"], cwd=WEB_ROOT, check=True)


def fetch_status(url: str, timeout: float = 10) -> int:
    response = httpx.get(url, timeout=timeout, trust_env=False)
    return response.status_code


def wait_for_http(url: str, service: "Service", timeout_seconds: int = 60) -> int:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if service.process.poll() is not None:
            raise StartupError(
                f"{service.name} 启动失败，退出码 {service.process.returncode}；日志：{service.display_log_path}"
            )
        try:
            status = fetch_status(url)
            if status < 500:
                return status
        except (httpx.HTTPError, TimeoutError, OSError):
            pass
        time.sleep(0.4)
    raise StartupError(f"等待 {service.name} 响应超时；日志：{service.display_log_path}")


class Service:
    def __init__(self, name: str, command: list[str], environment: dict[str, str], cwd: Path, log_directory: Path | None = None):
        self.name = name
        directory = log_directory or LOG_DIR
        directory.mkdir(parents=True, exist_ok=True)
        self.log_path = directory / f"{name}.log"
        self.log_handle = self.log_path.open("a", encoding="utf-8")
        try:
            self.process = subprocess.Popen(
                command,
                cwd=cwd,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=self.log_handle,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
                start_new_session=os.name != "nt",
            )
        except Exception as error:
            self.log_handle.close()
            raise StartupError(f"{name} 无法启动：{error}") from error

    @property
    def display_log_path(self) -> str:
        try:
            return str(self.log_path.relative_to(ROOT))
        except ValueError:
            return str(self.log_path)

    def stop(self) -> None:
        try:
            if self.process.poll() is None:
                if os.name == "nt":
                    try:
                        self.process.send_signal(signal.CTRL_BREAK_EVENT)
                    except OSError:
                        self.process.terminate()
                else:
                    os.killpg(self.process.pid, signal.SIGTERM)
                try:
                    self.process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=False,
                        )
                    else:
                        os.killpg(self.process.pid, signal.SIGKILL)
                    self.process.wait(timeout=5)
        finally:
            self.log_handle.close()


def fincuge_ready(base_url: str) -> bool:
    try:
        response = httpx.get(
            f"{base_url.rstrip('/')}/api/health", timeout=2, trust_env=False
        )
        return response.status_code == 200 and response.json().get("ok") is True
    except (httpx.HTTPError, ValueError, OSError):
        return False


def wait_for_fincuge(base_url: str, service: Service, timeout_seconds: int = 180) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if service.process.poll() is not None:
            raise StartupError(
                f"FinCUGE 启动失败，退出码 {service.process.returncode}；日志：{service.display_log_path}"
            )
        if fincuge_ready(base_url):
            return
        time.sleep(0.5)
    raise StartupError(f"等待 FinCUGE 模型就绪超时；日志：{service.display_log_path}")


def ensure_fincuge(mode: str, environment: dict[str, str], services: list[Service]) -> str:
    if mode == "off":
        return "disabled"
    base_url = environment.get("FIP_FINCUGE_BASE_URL", "http://127.0.0.1:7860").rstrip("/")
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise StartupError("FIP_FINCUGE_BASE_URL 必须是不含凭据的 HTTP/HTTPS 地址")
    if fincuge_ready(base_url):
        print("FinCUGE 已有健康实例，直接复用，不重复加载模型。", flush=True)
        return "reused"
    if parsed.hostname not in {"127.0.0.1", "localhost"}:
        if mode == "required":
            raise StartupError("远程 FinCUGE 不可用；启动器不会擅自启动远程服务")
        print("FinCUGE 远程地址当前不可用；保留已有数据，平台按 partial 启动。", flush=True)
        return "unavailable"

    root = Path(environment.get("FIP_FINCUGE_ROOT", str(ROOT.parent / "ai"))).expanduser().resolve()
    python = root / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        python = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file() or not (root / "webui.py").is_file():
        if mode == "required":
            raise StartupError("未找到 FinCUGE 本地环境；请配置 FIP_FINCUGE_ROOT，或改用 --fincuge auto/off")
        print("未发现 FinCUGE 本地安装；保留已有分析，新增模型任务将显示不可用。", flush=True)
        return "not_installed"

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    with socket.socket() as connection:
        occupied = connection.connect_ex((HOST, port)) == 0
    if occupied:
        raise StartupError(
            f"端口 {port} 已有进程，但 FinCUGE 健康检查未通过；未重复启动或停止该进程"
        )
    model_environment = environment.copy()
    model_environment.update({
        "HF_HOME": str(root / "hf"),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_DATASETS_OFFLINE": "1",
        "TOKENIZERS_PARALLELISM": "false",
    })
    service = Service(
        "fincuge",
        [
            str(python), "-u", str(ROOT / "scripts" / "fincuge_bridge.py"),
            "--root", str(root), "--host", HOST, "--port", str(port),
        ],
        model_environment,
        root,
    )
    services.append(service)
    wait_for_fincuge(base_url, service)
    print("FinCUGE 已启动并通过模型就绪检查；单实例串行推理。", flush=True)
    return "started"


def run(argv=None) -> int:
    args = arguments(argv)
    check_ports(args.api_port, args.web_port)
    python = ensure_python(args.skip_install)
    node, npm = ensure_node(args.skip_install)
    prepare_frontend(npm, args.dev, args.skip_build, args.skip_install)
    environment = os.environ.copy()
    environment.update({
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "NEXT_TELEMETRY_DISABLED": "1",
        "FINSIGHT_API_BASE_URL": f"http://{HOST}:{args.api_port}",
    })
    api_url = f"http://{HOST}:{args.api_port}"
    web_url = f"http://{HOST}:{args.web_port}"
    services = []
    fincuge_state = "disabled"
    try:
        fincuge_state = ensure_fincuge(args.fincuge, environment, services)
        api = Service(
            "api",
            [python, "-m", "uvicorn", "app.main:app", "--host", HOST, "--port", str(args.api_port)],
            environment,
            ROOT,
        )
        services.append(api)
        health_status = wait_for_http(f"{api_url}/api/health", api)
        print(f"API 已响应：{api_url}/docs；模型与外部数据可用性以 /api/health 为准", flush=True)
        web = Service(
            "web",
            [node, str(WEB_ROOT / "node_modules" / "next" / "dist" / "bin" / "next"),
             "dev" if args.dev else "start", "--hostname", HOST, "--port", str(args.web_port)],
            environment,
            WEB_ROOT,
        )
        services.append(web)
        web_status = wait_for_http(web_url, web)
        print(f"FinSight 已启动：{web_url}", flush=True)
        if args.smoke_test:
            health = httpx.get(f"{api_url}/api/health", timeout=5, trust_env=False).json()
            print(json.dumps({
                "api_http_status": health_status,
                "api_health_status": health.get("status", "unknown"),
                "web_http_status": web_status,
                "mode": "development" if args.dev else "production",
                "fincuge_launch": fincuge_state,
                "fincuge_ready": fincuge_ready(environment.get(
                    "FIP_FINCUGE_BASE_URL", "http://127.0.0.1:7860"
                )),
            }, ensure_ascii=False), flush=True)
            return 0
        if not args.no_browser:
            webbrowser.open(web_url, new=1)
        print("按 Ctrl+C 停止本次启动的 API 与 Web。", flush=True)
        while True:
            for service in services:
                if service.process.poll() is not None:
                    raise StartupError(
                        f"{service.name} 已停止，退出码 {service.process.returncode}；日志：{service.display_log_path}"
                    )
            time.sleep(0.5)
    except KeyboardInterrupt:
        return 0
    finally:
        for service in reversed(services):
            service.stop()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        return run()
    except (StartupError, subprocess.CalledProcessError, subprocess.TimeoutExpired,
            json.JSONDecodeError, httpx.HTTPError, OSError) as error:
        print(f"启动失败：{error}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
