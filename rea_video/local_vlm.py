"""Opt-in CPU vision reader for Linux x86-64. Model inputs stay on loopback."""
from __future__ import annotations

import atexit
import json
import logging
import os
import platform
import secrets
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from .util import fetch, sha256_file

LOG = logging.getLogger(__name__)
BUILD = "b13345"
REV = "52d6c8ffea26cc873ac5ad116f8631268d7eb503"
MODEL = "Qwen3-VL-2B-Instruct"
BACKEND = f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/llama-{BUILD}-bin-ubuntu-x64.tar.gz"
REPO = f"https://huggingface.co/Qwen/{MODEL}-GGUF/resolve/{REV}"
ARCHIVE_SHA = "8e30551ffcb09e50fd4cff1581b0354f1f4d7a6cc6e4aa31eb1329524aef9156"
WEIGHTS = {
    "Qwen3VL-2B-Instruct-Q4_K_M.gguf": "089d75c52f4b7ffc56ba998ffc50aae89fcafc755f9e7208aacca281dca6c2ae",
    "mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf": "f9a68fabba69c3b81e153367b2c7521030b0fa8bb0de400c9599c8e6725f9c82",
}
_lock = threading.Lock()
_child = None
_config = None


def _verified(path: Path, url: str, expected: str) -> Path:
    if path.is_file() and sha256_file(path) == expected:
        return path
    if os.getenv("REA_LOCAL_VLM_OFFLINE") == "1":
        raise RuntimeError(f"Local VLM offline, missing or corrupt file: {path.name}")
    LOG.info("Downloading %s, verifying SHA-256", path.name)
    for attempt in range(3):
        part = path.with_suffix("." + secrets.token_hex(8) + ".part")
        try:
            fetch(url, part, timeout=180)
            if sha256_file(part) != expected:
                raise OSError(f"SHA-256 mismatch for {path.name}")
            part.replace(path)
            return path
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
        finally:
            part.unlink(missing_ok=True)
    raise RuntimeError("Could not verify local VLM")


def prepare():
    if sys.platform != "linux" or platform.machine() != "x86_64" or not hasattr(tarfile, "data_filter"):
        raise RuntimeError("Local VLM requires Linux x86-64 and Python with tarfile.data_filter (use 3.12+)")
    root = Path(os.getenv("REA_LOCAL_VLM_DIR", "~/.cache/rea-video/vlm")).expanduser().resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    archive = _verified(root / f"llama-{BUILD}.tar.gz", BACKEND, ARCHIVE_SHA)
    weights = [_verified(root / name, f"{REPO}/{name}", sha) for name, sha in WEIGHTS.items()]
    return archive, *weights


def _stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _start():
    from .vlm import VLMConfig

    import fcntl

    archive, model, projector = prepare()
    # Do not let a second analysis exhaust RAM by loading another copy of this model.
    guard = (archive.parent / ".inference.lock").open("a")
    try:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        guard.close()
        raise RuntimeError("The local VLM is busy. Finish the running analysis before starting another.") from exc
    atexit.register(guard.close)
    # Execute only a fresh extraction of the verified release. Discard its key on shutdown.
    tmp = tempfile.TemporaryDirectory(prefix="rea-llama-", dir=archive.parent)
    atexit.register(tmp.cleanup)
    folder = Path(tmp.name)
    with tarfile.open(archive, "r:gz") as tg:
        tg.extractall(folder, filter="data")
    binary = folder / f"llama-{BUILD}" / "llama-server"
    key = secrets.token_hex(32)
    keyfile = folder / "auth"
    keyfile.write_text(key + "\n", encoding="ascii")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    addr = f"http://127.0.0.1:{port}"
    threads = str(min(8, len(os.sched_getaffinity(0))))
    command = [
        str(binary), "-m", str(model), "--mmproj", str(projector), "--alias", MODEL,
        "--host", "127.0.0.1", "--port", str(port), "--api-key-file", str(keyfile),
        "--offline", "--no-ui", "--no-slots", "--reasoning", "off", "--seed", "20",
        "--parallel", "1", "--threads", threads, "-c", "40960", "--image-max-tokens", "1024",
        "--cache-ram", "256", "--flash-attn", "on", "--cache-type-k", "q8_0", "--cache-type-v", "q8_0",
        "--verbosity", "1",
    ]
    proc = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            env={"PATH": os.defpath, "HOME": str(folder), "LANG": "C.UTF-8"})
    atexit.register(_stop, proc)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        until = time.monotonic() + 150
        while time.monotonic() < until:
            if proc.poll() is not None:
                raise RuntimeError(f"llama-server exited at startup ({proc.returncode})")
            try:
                req = urllib.request.Request(addr + "/v1/models", headers={"Authorization": "Bearer " + key})
                with opener.open(req, timeout=3) as r:
                    if any(m.get("id") == MODEL for m in json.load(r)["data"]):
                        break
            except OSError:
                pass
            time.sleep(0.5)
        else:
            raise TimeoutError("Local vision model did not become ready in 150 seconds")
        keyfile.unlink()
        cfg = VLMConfig(addr + "/v1", key, [MODEL], timeout=1800, media="frames",
                        max_tokens_ceiling=8192, local_id=f"{BUILD}/{REV}/q4km-q8-v1")
        return proc, cfg
    except BaseException:
        _stop(proc)
        raise


def client(cache_dir=None):
    """Share one isolated local process across the survey, shot and whole-video passes."""
    from .vlm import VLMClient

    global _child, _config
    with _lock:
        if _child is None or _child.poll() is not None:
            _child, _config = _start()
    return VLMClient(_config, cache_dir)
