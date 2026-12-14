#!/usr/bin/env python3
"""
Start or restart the Home Assistant dev container.

This script:
1. Makes sure the HA image meets IHM's minimum (hacs.json); pulls if not
2. If the container is running on that image -> restart it
3. Otherwise -> (re)create it
4. Waits for HA to be ready
5. Verifies the integration is mounted

Usage:
    python scripts/dev/ha-sync-run.py           # info logging (default)
    python scripts/dev/ha-sync-run.py --debug    # debug logging
"""

import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

# Color codes
GREEN = "\033[0;32m"
RED = "\033[0;31m"
YELLOW = "\033[1;33m"
BLUE = "\033[0;34m"
NC = "\033[0m"


def supports_unicode():
    """Check if the terminal supports Unicode output."""
    try:
        "\u2713".encode(sys.stdout.encoding or "utf-8")
        return True
    except (UnicodeEncodeError, AttributeError):
        return False


USE_UNICODE = supports_unicode()
CHECK = "\u2713" if USE_UNICODE else "OK"
CROSS = "\u2717" if USE_UNICODE else "X"
WARN = "\u26a0" if USE_UNICODE else "!"
SYNC = "\U0001f504" if USE_UNICODE else "~"

CONTAINER_NAME = "ha-internet-health-test"
COMPOSE_FILE = "docker-compose.test.yml"
HA_PORT = 8123
# Must match docker-compose.test.yml; installs Core before HA starts.
ENTRYPOINT = "/workspace/scripts/dev/ha-entrypoint.sh"

# Image label carrying the Home Assistant version
HA_VERSION_LABEL = "io.hass.version"

# Other projects' HA test containers that bind the same port
OTHER_HA_CONTAINERS = [
    "ha-cable-modem-test",
]


def print_header(message: str):
    """Print a header line."""
    print(f"\n{BLUE}{'━' * 60}{NC}")
    print(f"{BLUE}  {message}{NC}")
    print(f"{BLUE}{'━' * 60}{NC}\n")


def print_success_header(message: str):
    """Print a success header."""
    print(f"\n{GREEN}{'━' * 60}{NC}")
    print(f"{GREEN}  {CHECK} {message}{NC}")
    print(f"{GREEN}{'━' * 60}{NC}\n")


def print_error_header(message: str):
    """Print an error header."""
    print(f"\n{RED}{'━' * 60}{NC}")
    print(f"{RED}  {CROSS} {message}{NC}")
    print(f"{RED}{'━' * 60}{NC}\n")


def print_step(num: int, total: int, message: str):
    """Print a step indicator."""
    print(f"{YELLOW}Step {num}/{total}:{NC} {message}")


def print_success(message: str):
    """Print success message."""
    print(f"   {GREEN}{CHECK}{NC} {message}")


def print_error(message: str):
    """Print error message."""
    print(f"   {RED}{CROSS}{NC} {message}")


def print_warning(message: str):
    """Print warning message."""
    print(f"   {YELLOW}{WARN}{NC} {message}")


def print_info(message: str):
    """Print info message."""
    print(f"   {message}")


def get_project_dir() -> Path:
    """Get the project root directory."""
    return Path(__file__).parent.parent.parent


def fix_paths_for_docker_in_docker():
    """Fix volume paths when running inside a devcontainer."""
    if os.path.exists("/.dockerenv") or os.environ.get("REMOTE_CONTAINERS"):
        os.environ.pop("HOST_WORKSPACE_FOLDER", None)


def docker_compose_cmd() -> list:
    """Get the docker compose command."""
    result = subprocess.run(["docker", "compose", "version"], capture_output=True, timeout=10)
    if result.returncode == 0:
        return ["docker", "compose"]
    if shutil.which("docker-compose"):
        return ["docker-compose"]
    return ["docker", "compose"]


def is_container_running() -> bool:
    """Check if the HA container is running."""
    try:
        result = subprocess.run(
            ["docker", "inspect", CONTAINER_NAME, "--format", "{{.State.Running}}"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return result.returncode == 0 and result.stdout.strip().lower() == "true"
    except subprocess.SubprocessError:
        return False


def has_current_entrypoint() -> bool:
    """Check the container was created with the Core-installing entrypoint."""
    try:
        result = subprocess.run(
            ["docker", "inspect", CONTAINER_NAME, "--format", '{{join .Config.Entrypoint " "}}'],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return result.returncode == 0 and result.stdout.strip() == ENTRYPOINT
    except subprocess.SubprocessError:
        return False


def parse_version(version: str) -> tuple[int, ...]:
    """'2026.10.4' -> (2026, 10, 4); a missing patch counts as 0."""
    match = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", version)
    if not match:
        raise ValueError(f"not a Home Assistant version: {version!r}")
    return tuple(int(part or 0) for part in match.groups())


def minimum_ha_version() -> str:
    """IHM's minimum Home Assistant, from hacs.json (ADR-008)."""
    return str(json.loads((get_project_dir() / "hacs.json").read_text(encoding="utf-8"))["homeassistant"])


def compose_image() -> str:
    """The HA image named in the compose file."""
    text = (get_project_dir() / COMPOSE_FILE).read_text(encoding="utf-8")
    match = re.search(r"^\s*image:\s*(\S+)", text, re.M)
    if not match:
        raise RuntimeError(f"no image: line in {COMPOSE_FILE}")
    return match.group(1)


def image_ha_version(image: str) -> str | None:
    """HA version of the local image, from its label; None if the image is not pulled."""
    result = subprocess.run(
        ["docker", "image", "inspect", image, "--format", f'{{{{index .Config.Labels "{HA_VERSION_LABEL}"}}}}'],
        capture_output=True,
        text=True,
        timeout=15,
    )
    version = result.stdout.strip()
    return version if result.returncode == 0 and version and version != "<no value>" else None


def is_supported(version: str | None, minimum: str) -> bool:
    """True when an image version is known and at least the minimum."""
    return version is not None and parse_version(version) >= parse_version(minimum)


def ensure_supported_image() -> bool:
    """Pull the HA image when it is missing or older than IHM's minimum."""
    image, minimum = compose_image(), minimum_ha_version()
    version = image_ha_version(image)
    if not is_supported(version, minimum):
        print_info(f"Local image is HA {version or 'not pulled'}; IHM needs {minimum} or newer. Pulling {image}")
        pull = subprocess.run(
            docker_compose_cmd() + ["-f", str(get_project_dir() / COMPOSE_FILE), "pull"],
            cwd=get_project_dir(),
        )
        if pull.returncode != 0:
            print_error("Image pull failed (see output above)")
            report_docker_engine()
            return False
        version = image_ha_version(image)
    if not is_supported(version, minimum):
        print_error(f"{image} is HA {version}, below IHM's minimum {minimum}")
        return False
    print_success(f"Home Assistant {version} (IHM minimum {minimum})")
    return True


def container_uses_image(image: str) -> bool:
    """True when the container was created from the current local image."""
    container = subprocess.run(
        ["docker", "inspect", CONTAINER_NAME, "--format", "{{.Image}}"], capture_output=True, text=True, timeout=10
    )
    local = subprocess.run(
        ["docker", "image", "inspect", image, "--format", "{{.Id}}"], capture_output=True, text=True, timeout=10
    )
    return container.returncode == 0 and local.returncode == 0 and container.stdout.strip() == local.stdout.strip()


def container_exists() -> bool:
    """Check if the HA container exists (running or stopped)."""
    try:
        result = subprocess.run(
            ["docker", "inspect", CONTAINER_NAME],
            capture_output=True,
            timeout=10,
        )
        return result.returncode == 0
    except subprocess.SubprocessError:
        return False


def run_with_progress(
    label: str,
    cmd: list,
    timeout: int,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess:
    """Run a command with output captured, printing a dot per second while it works.

    Docker calls here can stall for a minute or more when the engine is slow to
    respond. With output captured there is nothing on screen to distinguish that
    from a hang, so emit the same dot ticker Step 2 uses.
    """
    print(f"   {label}", end="", flush=True)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd)
    start = time.time()
    timed_out = False
    while proc.poll() is None:
        if time.time() - start > timeout:
            proc.kill()
            timed_out = True
            break
        time.sleep(1)
        print(".", end="", flush=True)
    stdout, stderr = proc.communicate()
    print()
    if timed_out:
        stderr = f"{stderr}\nTimed out after {timeout}s waiting for: {' '.join(cmd)}"
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def wait_for_http(port: int, timeout: int = 60) -> bool:
    """Wait for HTTP to respond on the given port."""
    start = time.time()
    while time.time() - start < timeout:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                s.connect(("localhost", port))
                s.send(b"GET / HTTP/1.0\r\n\r\n")
                response = s.recv(100)
                if b"HTTP" in response:
                    return True
        except (TimeoutError, OSError):
            pass  # not listening yet: wait and try again until the timeout
        time.sleep(1)
        print(".", end="", flush=True)
    return False


def check_integration_mounted() -> bool:
    """Check if the Internet Health Monitor integration is mounted in the container."""
    try:
        result = subprocess.run(
            ["docker", "exec", CONTAINER_NAME, "ls", "/config/custom_components/internet_health_monitor/__init__.py"],
            capture_output=True,
            timeout=10,
        )
        return result.returncode == 0
    except subprocess.SubprocessError:
        return False


def check_port_in_use(port: int) -> tuple[bool, str]:
    """Check if a port is in use and try to identify what's using it."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        in_use = s.connect_ex(("localhost", port)) == 0

    if not in_use:
        return False, ""

    process_info = ""
    system = platform.system()

    try:
        if system == "Windows":
            result = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=10)
            for line in result.stdout.splitlines():
                if f":{port}" in line and "LISTENING" in line:
                    process_info = line.strip()
                    break
        elif system == "Darwin":
            result = subprocess.run(["lsof", "-i", f":{port}"], capture_output=True, text=True, timeout=10)
            process_info = result.stdout.strip()
        else:
            result = subprocess.run(["ss", "-tulpn"], capture_output=True, text=True, timeout=10)
            for line in result.stdout.splitlines():
                if f":{port}" in line:
                    process_info = line.strip()
                    break
    except (subprocess.SubprocessError, FileNotFoundError):
        process_info = "(could not identify process)"

    return True, process_info


def stop_other_ha_containers() -> list[str]:
    """Stop other projects' HA test containers that hold port 8123."""
    stopped = []
    for container in OTHER_HA_CONTAINERS:
        result = subprocess.run(
            ["docker", "inspect", container, "--format", "{{.State.Running}}"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip().lower() == "true":
            print_info(f"Stopping {container} (30s grace period)...")
            subprocess.run(["docker", "stop", "-t", "30", container], capture_output=True, timeout=60)
            stopped.append(container)
    return stopped


_INTEGRATION_LOGGERS = [
    "custom_components.internet_health_monitor",
    "solentlabs.internet_health_monitor_core",
]


def _build_config(log_level: str) -> str:
    """Build a dev-friendly configuration.yaml."""
    logger_lines = "\n".join(f"    {ns}: {log_level}" for ns in _INTEGRATION_LOGGERS)
    return f"""\
# Development configuration for Internet Health Monitor

# Logger configuration - quiet HA core, verbose for our integration
logger:
  default: warning
  logs:
{logger_lines}
    # Suppress duplicate "custom integration not tested" warnings from HA loader
    homeassistant.loader: error

# Loads default set of integrations. Do not remove.
default_config:

# Load frontend themes from the themes folder
frontend:
  themes: !include_dir_merge_named themes

automation: !include automations.yaml
script: !include scripts.yaml
scene: !include scenes.yaml
"""


def _write_config(config_dir: Path, config_file: Path, content: str) -> None:
    """Write configuration.yaml, falling back to docker for root-owned files."""
    try:
        config_file.write_text(content)
    except PermissionError:
        print_info("Updating configuration.yaml via docker (root-owned file)...")
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{config_dir}:/config",
                "alpine",
                "sh",
                "-c",
                f"cat > /config/configuration.yaml << 'EOFCONFIG'\n{content}EOFCONFIG",
            ],
            capture_output=True,
            timeout=30,
        )


def ensure_dev_config(log_level: str = "info") -> None:
    """Ensure test-ha-config has a dev-friendly configuration.yaml.

    Creates the file if missing, or updates log levels if they don't
    match the requested level.
    """
    config_dir = get_project_dir() / "test-ha-config"
    config_file = config_dir / "configuration.yaml"

    config_dir.mkdir(exist_ok=True)

    if config_file.exists():
        try:
            content = config_file.read_text()
        except PermissionError:
            content = ""

        if "logger:" in content and "internet_health_monitor" in content:
            # Config exists — reconcile log levels
            updated = content
            for ns in _INTEGRATION_LOGGERS:
                pattern = re.compile(rf"({re.escape(ns)}:\s*)\w+")
                if pattern.search(updated):
                    updated = pattern.sub(rf"\g<1>{log_level}", updated)
                else:
                    # Logger added since the file was written: insert under logs:
                    updated = updated.replace("  logs:\n", f"  logs:\n    {ns}: {log_level}\n", 1)

            if updated != content:
                _write_config(config_dir, config_file, updated)
                print_success(f"Logger level set to {log_level}")
            else:
                print_success(f"Logger level already {log_level}")
            return

    # No config or missing logger block — write from scratch
    _write_config(config_dir, config_file, _build_config(log_level))
    print_success(f"Created configuration.yaml (logger: {log_level})")


def report_docker_engine() -> None:
    """Print the Docker Desktop hint only when the engine is actually unreachable."""
    try:
        result = subprocess.run(["docker", "info"], capture_output=True, timeout=15)
        responding = result.returncode == 0
    except subprocess.SubprocessError:
        responding = False
    if not responding:
        print_info("Docker engine isn't responding. Check Docker Desktop is running.")


def start_container() -> bool:
    """Start the HA container from scratch."""
    fix_paths_for_docker_in_docker()
    compose_cmd = docker_compose_cmd()
    compose_file = str(get_project_dir() / COMPOSE_FILE)

    # Check for port conflicts
    port_in_use, process_info = check_port_in_use(HA_PORT)
    if port_in_use:
        print_warning(f"Port {HA_PORT} is in use")
        if process_info:
            print_info(f"Process: {process_info}")
        stopped = stop_other_ha_containers()
        if stopped:
            print_info(f"Stopped: {', '.join(stopped)}")
        else:
            print_info("If HA fails to start, stop it (task '🩺 HA: Diagnose Port 8123' shows what it is).")

    # Clean up any existing container
    if container_exists():
        run_with_progress("Removing existing container", ["docker", "stop", "-t", "30", CONTAINER_NAME], timeout=60)
        subprocess.run(["docker", "rm", "-f", CONTAINER_NAME], capture_output=True, timeout=30)

    # Pull only a missing image, with live output and no timeout. A first
    # download is network-bound and can take minutes; inside the up -d
    # timeout it gets killed mid-pull and leaves nothing cached.
    print_info("Checking image (downloads only if missing)")
    pull = subprocess.run(
        compose_cmd + ["-f", compose_file, "pull", "--policy", "missing"],
        cwd=get_project_dir(),
    )
    if pull.returncode != 0:
        print_error("Image pull failed (see output above)")
        report_docker_engine()
        return False

    # Start container
    result = run_with_progress(
        "Creating container",
        compose_cmd + ["-f", compose_file, "up", "-d"],
        timeout=120,
        cwd=get_project_dir(),
    )

    if result.returncode != 0:
        print_error("Docker compose failed")
        if result.stderr:
            print(result.stderr)
        report_docker_engine()
        return False

    # Give it a moment to start
    time.sleep(2)
    if not is_container_running():
        print_error("Container exited right after starting")
        print_info(f"Check logs: docker logs {CONTAINER_NAME}")
        return False
    return True


def restart_container() -> bool:
    """Restart the existing HA container."""
    result = run_with_progress("Restarting container", ["docker", "restart", CONTAINER_NAME], timeout=60)
    return result.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Start or restart HA dev container")
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging for the integration",
    )
    args = parser.parse_args()
    log_level = "debug" if args.debug else "info"

    mode_label = f" ({YELLOW}DEBUG{NC})" if args.debug else ""
    print_header(f"Start Home Assistant{mode_label}")

    total_steps = 3

    # Step 1: The image must meet IHM's minimum HA (hacs.json, ADR-008).
    print_step(1, total_steps, "Checking Home Assistant version...")
    if not ensure_supported_image():
        print_error_header("UNSUPPORTED HOME ASSISTANT")
        return 1

    # Step 2: Restart only a container that matches the current compose file
    # and image; anything older is recreated (a restart keeps both).
    current = is_container_running() and has_current_entrypoint() and container_uses_image(compose_image())
    if current:
        print_step(2, total_steps, "Restarting Home Assistant...")
        ensure_dev_config(log_level)
        if not restart_container():
            print_error_header("RESTART FAILED")
            return 1
        print_success("Container restarted")
    else:
        print_step(2, total_steps, "Starting Home Assistant...")
        ensure_dev_config(log_level)
        if not start_container():
            print_error_header("START FAILED")
            return 1
        print_success("Container started")

    # Step 3: Wait for HA to be ready
    print()
    print_step(3, total_steps, "Waiting for Home Assistant...")
    print("   ", end="")

    if wait_for_http(HA_PORT, timeout=90):
        print()
        print_success("HTTP responding")
    else:
        print()
        print_warning("HTTP not responding after 90s (may still be initializing)")
        print_info(f"Check logs: docker logs -f {CONTAINER_NAME}")

    # Verify integration
    if check_integration_mounted():
        print_success("Internet Health Monitor integration mounted")
    else:
        print_warning("Integration not found in container")

    # Success
    print_success_header("READY")
    print(f"   URL: {BLUE}http://localhost:{HA_PORT}{NC}")
    if args.debug:
        print(f"   Logging: {YELLOW}DEBUG{NC}\n")
    else:
        print("   Logging: INFO\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
