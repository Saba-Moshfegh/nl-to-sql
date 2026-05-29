import argparse
import json
import logging
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = Path(__file__).resolve().parent
sys.path = [
    str(PROJECT_ROOT),
    *[path for path in sys.path if path not in {str(PROJECT_ROOT), str(APP_DIR)}],
]

logger = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = argparse.ArgumentParser(description="Check local dependencies for the SQL agent.")
    parser.add_argument(
        "--start-ollama",
        action="store_true",
        help="Start `ollama serve` in the background if the LLM endpoint is not reachable.",
    )
    parser.add_argument(
        "--pull-model",
        action="store_true",
        help="Run `ollama pull <configured model>` if the configured model is missing.",
    )
    args = parser.parse_args()

    try:
        from app.config import get_settings

        settings = get_settings()
    except Exception as exc:
        logger.error("[fail] config: %s", exc)
        raise SystemExit(1) from exc

    checks: list[tuple[str, bool, str]] = []

    llm_ok, llm_message = _check_llm_endpoint(settings.llm_base_url)
    if not llm_ok and args.start_ollama:
        started, start_message = _start_ollama()
        checks.append(("start ollama", started, start_message))
        if started:
            time.sleep(2)
        llm_ok, llm_message = _check_llm_endpoint(settings.llm_base_url)
    checks.append(("llm endpoint", llm_ok, llm_message))

    model_ok, model_message = _check_model(settings.llm_base_url, settings.agent_model)
    if not model_ok and args.pull_model:
        pulled, pull_message = _pull_model(settings.agent_model)
        checks.append(("pull model", pulled, pull_message))
        model_ok, model_message = _check_model(settings.llm_base_url, settings.agent_model)
    checks.append(("llm model", model_ok, model_message))

    checks.append(("postgres", *_check_postgres_socket(settings.database_uri)))
    checks.append(("mcp endpoint", *_check_mcp_endpoint(settings.mcp_server_url)))

    for name, ok, message in checks:
        status = "ok" if ok else "fail"
        log = logger.info if ok else logger.error
        log("[%s] %s: %s", status, name, message)

    if not all(ok for _, ok, _ in checks):
        raise SystemExit(1)


def _check_llm_endpoint(base_url: str) -> tuple[bool, str]:
    models_url = _models_url(base_url)
    try:
        with urllib.request.urlopen(models_url, timeout=5) as response:
            if response.status == 200:
                return True, f"reachable at {models_url}"
            return False, f"unexpected HTTP status {response.status} from {models_url}"
    except urllib.error.URLError as exc:
        return False, f"not reachable at {models_url}: {exc.reason}"
    except OSError as exc:
        return False, f"not reachable at {models_url}: {exc}"


def _check_model(base_url: str, model_name: str) -> tuple[bool, str]:
    models_url = _models_url(base_url)
    try:
        with urllib.request.urlopen(models_url, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        return False, f"could not read model list: {exc}"

    model_ids = {
        item.get("id")
        for item in payload.get("data", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    if _model_is_available(model_name, model_ids):
        return True, f"{model_name} is installed"
    return False, f"{model_name} is missing; run `ollama pull {model_name}`"


def _check_postgres_socket(database_uri: str) -> tuple[bool, str]:
    parsed = urlparse(database_uri)
    host = parsed.hostname
    port = parsed.port or 5432
    if not host:
        return False, f"database URI has no host: {database_uri}"

    try:
        with socket.create_connection((host, port), timeout=5):
            return True, f"reachable at {host}:{port}"
    except OSError as exc:
        return False, f"not reachable at {host}:{port}: {exc}"


def _check_mcp_endpoint(server_url: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(server_url, timeout=5) as response:
            if response.status == 200:
                return True, f"reachable at {server_url}"
            return False, f"unexpected HTTP status {response.status} from {server_url}"
    except urllib.error.URLError as exc:
        return False, f"not reachable at {server_url}: {exc.reason}"
    except OSError as exc:
        return False, f"not reachable at {server_url}: {exc}"


def _model_is_available(model_name: str, model_ids: set[str]) -> bool:
    normalized_model_name = model_name.removesuffix(":latest")
    normalized_model_ids = {model_id.removesuffix(":latest") for model_id in model_ids}
    return normalized_model_name in normalized_model_ids


def _start_ollama() -> tuple[bool, str]:
    log_path = "/tmp/ollama.log"
    try:
        with open(log_path, "ab") as log_file:
            subprocess.Popen(
                ["ollama", "serve"],
                stdout=log_file,
                stderr=log_file,
                start_new_session=True,
            )
    except FileNotFoundError:
        return False, "`ollama` was not found on PATH"
    except OSError as exc:
        return False, f"could not start `ollama serve`: {exc}"
    return True, f"started `ollama serve`; logs at {log_path}"


def _pull_model(model_name: str) -> tuple[bool, str]:
    try:
        subprocess.run(
            ["ollama", "pull", model_name],
            check=True,
        )
    except FileNotFoundError:
        return False, "`ollama` was not found on PATH"
    except subprocess.CalledProcessError as exc:
        return False, f"`ollama pull {model_name}` failed with exit code {exc.returncode}"
    except OSError as exc:
        return False, f"could not run `ollama pull {model_name}`: {exc}"

    return True, f"pulled {model_name}"


def _models_url(base_url: str) -> str:
    return f"{base_url.rstrip('/')}/models"


if __name__ == "__main__":
    main()
