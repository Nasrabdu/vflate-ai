"""Remote Local-GPU Bridge Agent.

Run this on your local Windows/Linux PC that has an NVIDIA GPU + Surya/Qari installed.
It connects OUTBOUND to your VPS (no open ports or port-forwarding required), advertises
your local GPU engines, and processes GPU OCR tasks when the VPS is in 'hybrid' mode.

Usage:
  python -m app.remote_gpu_agent --server http://185.117.73.27 --token <TOKEN>
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import logging
import os
import signal
import socket
import threading
import time

import httpx
from PIL import Image

from .ocr.router import run_ocr_batch

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("vflate.remote_gpu")

_stop = threading.Event()


def detect_local_engines() -> tuple[list[str], str]:
    engines: list[str] = []
    if importlib.util.find_spec("surya") is not None:
        engines.append("surya")
    if importlib.util.find_spec("transformers") is not None and importlib.util.find_spec("torch") is not None:
        engines.append("qari_hybrid")

    gpu_name = "Local CPU"
    if importlib.util.find_spec("torch") is not None:
        try:
            import torch

            if torch.cuda.is_available():
                gpu_name = torch.cuda.get_device_name(0)
        except Exception:  # noqa: BLE001
            pass
    return engines, gpu_name


def run_agent(server_url: str, token: str, batch_size: int = 2, poll_interval: float = 2.0) -> None:
    base = server_url.rstrip("/")
    headers = {"X-Worker-Token": token.strip()}
    engines, gpu_name = detect_local_engines()
    if not engines:
        raise RuntimeError(
            "لم يتم العثور على محركات GPU المحلية (surya / transformers+torch) في بيئة Python الحالية. "
            "شغّل backend\\install_gpu_models.ps1 أولاً."
        )

    hostname = socket.gethostname()
    worker_id = f"remote-gpu-{hostname}-{os.getpid()}"
    log.info("Starting Vflate Remote GPU Bridge -> %s | GPU=%s | engines=%s", base, gpu_name, engines)

    def _sig(*_):
        log.info("Stopping Remote GPU Bridge...")
        _stop.set()

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)

    last_hb = 0.0
    with httpx.Client(timeout=120.0, headers=headers) as client:
        while not _stop.is_set():
            now = time.monotonic()
            if now - last_hb >= 10.0:
                try:
                    r = client.post(
                        f"{base}/api/v1/remote-gpu/heartbeat",
                        json={
                            "worker_id": worker_id,
                            "hostname": hostname,
                            "gpu_name": gpu_name,
                            "engines": engines,
                        },
                    )
                    if r.status_code == 401:
                        log.error("رمز الربط (Token) غير صحيح — تحقق من الرمز المنسوخ من إعدادات الخادم.")
                        _stop.wait(10.0)
                        continue
                    r.raise_for_status()
                    info = r.json()
                    if last_hb == 0.0:
                        log.info(
                            "Connected to VPS! ocr_mode=%s (active=%s)",
                            info.get("ocr_mode"),
                            info.get("active"),
                        )
                    last_hb = now
                except Exception as e:  # noqa: BLE001
                    log.warning("Heartbeat failed (%s) — retrying in 5s...", e)
                    _stop.wait(5.0)
                    continue

            try:
                claim_r = client.post(
                    f"{base}/api/v1/remote-gpu/claim",
                    json={"worker_id": worker_id, "engines": engines, "limit": batch_size},
                )
                claim_r.raise_for_status()
                tasks = claim_r.json().get("tasks") or []
            except Exception as e:  # noqa: BLE001
                log.warning("Claim error: %s", e)
                _stop.wait(3.0)
                continue

            if not tasks:
                _stop.wait(poll_interval)
                continue

            # Group claimed tasks by engine so Surya/Qari batch efficiently on local GPU
            by_engine: dict[str, list[dict]] = {}
            for t in tasks:
                by_engine.setdefault(t["engine"], []).append(t)

            for eng, items in by_engine.items():
                pil_images: list[Image.Image] = []
                valid_items: list[dict] = []
                for item in items:
                    tid = item["task_id"]
                    try:
                        img_r = client.get(f"{base}/api/v1/remote-gpu/tasks/{tid}/image")
                        img_r.raise_for_status()
                        im = Image.open(io.BytesIO(img_r.content)).convert("RGB")
                        pil_images.append(im)
                        valid_items.append(item)
                    except Exception as e:  # noqa: BLE001
                        log.error("Failed downloading image for task %s: %s", tid, e)
                        try:
                            client.post(
                                f"{base}/api/v1/remote-gpu/tasks/{tid}/fail",
                                json={"worker_id": worker_id, "error": f"Image download failed: {e}"},
                            )
                        except Exception:  # noqa: BLE001
                            pass

                if not valid_items:
                    continue

                t0 = time.perf_counter()
                try:
                    langs = valid_items[0].get("languages") or ["ar", "en"]
                    log.info("Running local GPU OCR (%s) on %d page(s)...", eng, len(valid_items))
                    results = run_ocr_batch(eng, pil_images, languages=langs)
                    elapsed_each = (time.perf_counter() - t0) / max(1, len(valid_items))
                    for item, res in zip(valid_items, results):
                        tid = item["task_id"]
                        comp_r = client.post(
                            f"{base}/api/v1/remote-gpu/tasks/{tid}/complete",
                            json={"worker_id": worker_id, "result": res.to_dict(), "elapsed_s": elapsed_each},
                        )
                        comp_r.raise_for_status()
                        log.info("Completed task %s via %s in %.2fs", tid, eng, elapsed_each)
                except Exception as e:  # noqa: BLE001
                    log.error("Local GPU OCR failed (%s): %s", eng, e)
                    for item in valid_items:
                        try:
                            client.post(
                                f"{base}/api/v1/remote-gpu/tasks/{item['task_id']}/fail",
                                json={"worker_id": worker_id, "error": str(e)},
                            )
                        except Exception:  # noqa: BLE001
                            pass
                finally:
                    for im in pil_images:
                        im.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Vflate Local GPU Bridge Agent")
    parser.add_argument("--server", required=True, help="VPS base URL (e.g. http://185.117.73.27)")
    parser.add_argument("--token", required=True, help="Remote GPU token generated in Vflate settings")
    parser.add_argument("--batch-size", type=int, default=2, help="Pages to batch per GPU pass (1-4)")
    parser.add_argument("--poll", type=float, default=2.0, help="Idle poll interval in seconds")
    args = parser.parse_args()
    run_agent(args.server, args.token, batch_size=max(1, min(4, args.batch_size)), poll_interval=max(0.5, args.poll))


if __name__ == "__main__":
    main()
