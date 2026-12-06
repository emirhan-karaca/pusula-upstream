"""Dinamik simülasyon görselleştirme arayüzü için sıfır bağımlılıklı yerel HTTP sunucusu."""

from __future__ import annotations

import argparse
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import webbrowser

from simulation.dynamic_sim import (
    DynamicConfig,
    dynamic_config_to_dict,
    load_dynamic_config,
    run_dynamic_simulation_with_timeline,
    validate_dynamic_config,
)

WEB_DIR = Path(__file__).resolve().parent / "web"
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


class SimulationState:
    """Thread-safe aktif konfigürasyon ve zaman çizelgesi önbelleği."""

    def __init__(self, initial_config: DynamicConfig) -> None:
        self._lock = threading.Lock()
        self._config = initial_config
        self._timeline_bytes: bytes | None = None
        self._market_bytes: bytes | None = None

    def get_config_bytes(self) -> bytes:
        with self._lock:
            payload = dynamic_config_to_dict(self._config)
            return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _encode_timeline_locked(self, timeline: dict[str, object]) -> bytes:
        market_data = timeline.pop("market_prices", {})
        self._market_bytes = json.dumps(market_data, ensure_ascii=False).encode("utf-8")
        return json.dumps(timeline, ensure_ascii=False).encode("utf-8")

    def get_simulation_bytes(self) -> bytes:
        with self._lock:
            if self._timeline_bytes is None:
                timeline = run_dynamic_simulation_with_timeline(self._config)
                self._timeline_bytes = self._encode_timeline_locked(timeline)
            return self._timeline_bytes

    def get_market_bytes(self) -> bytes:
        with self._lock:
            if self._market_bytes is None:
                timeline = run_dynamic_simulation_with_timeline(self._config)
                self._timeline_bytes = self._encode_timeline_locked(timeline)
            assert self._market_bytes is not None
            return self._market_bytes

    def update_and_run(self, body: dict[str, object]) -> bytes:
        with self._lock:
            flat: dict[str, object] = {}
            for key, val in body.items():
                if key.startswith("_") or key == "kobi_segmentleri":
                    continue
                if isinstance(val, dict):
                    for sk, sv in val.items():
                        if not sk.startswith("_"):
                            flat[sk] = sv
                else:
                    flat[key] = val

            defaults = self._config
            valid_scalar_fields = {
                f_name
                for f_name in defaults.__dataclass_fields__
                if f_name not in ("segment_kucuk", "segment_orta", "segment_buyuk")
            }
            overrides: dict[str, object] = {}
            for k, v in flat.items():
                if k not in valid_scalar_fields:
                    continue
                cur_val = getattr(defaults, k)
                if isinstance(cur_val, bool):
                    overrides[k] = bool(v)
                elif isinstance(cur_val, int):
                    overrides[k] = int(v)
                elif isinstance(cur_val, float):
                    overrides[k] = float(v)
                elif isinstance(cur_val, str):
                    overrides[k] = str(v)
                else:
                    overrides[k] = v

            new_cfg = replace(defaults, **overrides)
            validate_dynamic_config(new_cfg)
            timeline = run_dynamic_simulation_with_timeline(new_cfg)
            encoded = self._encode_timeline_locked(timeline)
            self._config = new_cfg
            self._timeline_bytes = encoded
            return encoded


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    config_path: Path | str | None = DEFAULT_CONFIG_PATH,
    days: int | None = None,
    neural_model: str | None = None,
) -> ThreadingHTTPServer:
    """Yerel görselleştirme sunucusunu oluşturur."""
    if config_path is not None and Path(config_path).exists():
        initial_cfg = load_dynamic_config(config_path)
    else:
        initial_cfg = DynamicConfig()
    if days is not None:
        initial_cfg = replace(initial_cfg, gun_sayisi=days)
    if neural_model:
        initial_cfg = replace(
            initial_cfg,
            olasiliksal_secim_aktif=True,
            neural_model_yolu=str(neural_model),
        )
    if days is not None or neural_model:
        validate_dynamic_config(initial_cfg)

    state = SimulationState(initial_cfg)

    class SimulationHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            # Konsol gürültüsünü azalt
            return

        def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            path_only = self.path.split("?", 1)[0]
            if path_only in ("/", "/index.html"):
                index_file = WEB_DIR / "index.html"
                if not index_file.exists():
                    self._send_bytes(
                        HTTPStatus.NOT_FOUND,
                        "text/plain; charset=utf-8",
                        b"index.html bulunamadi.",
                    )
                    return
                self._send_bytes(
                    HTTPStatus.OK,
                    "text/html; charset=utf-8",
                    index_file.read_bytes(),
                )
                return

            if path_only == "/api/config":
                self._send_bytes(
                    HTTPStatus.OK,
                    "application/json; charset=utf-8",
                    state.get_config_bytes(),
                )
                return

            if path_only == "/api/simulation":
                self._send_bytes(
                    HTTPStatus.OK,
                    "application/json; charset=utf-8",
                    state.get_simulation_bytes(),
                )
                return

            if path_only == "/api/market-bundle":
                self._send_bytes(
                    HTTPStatus.OK,
                    "application/json; charset=utf-8",
                    state.get_market_bytes(),
                )
                return

            self._send_bytes(
                HTTPStatus.NOT_FOUND,
                "application/json; charset=utf-8",
                json.dumps({"error": "Bulunamadı"}).encode("utf-8"),
            )

        def do_POST(self) -> None:
            path_only = self.path.split("?", 1)[0]
            if path_only != "/api/simulate":
                self._send_bytes(
                    HTTPStatus.NOT_FOUND,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "Bulunamadı"}).encode("utf-8"),
                )
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length) if length > 0 else b"{}"
                payload = json.loads(raw_body.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("JSON gövdesi bir nesne olmalıdır.")
                result_bytes = state.update_and_run(payload)
                self._send_bytes(
                    HTTPStatus.OK,
                    "application/json; charset=utf-8",
                    result_bytes,
                )
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                err = json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
                self._send_bytes(HTTPStatus.BAD_REQUEST, "application/json; charset=utf-8", err)

    return ThreadingHTTPServer((host, port), SimulationHandler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dinamik KOBİ satın alma simülasyonu görsel arayüzü")
    parser.add_argument("--host", default="127.0.0.1", help="Sunucu adresi (varsayılan: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port (varsayılan: 8765)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH, help="Başlangıç config.json yolu")
    parser.add_argument("--days", type=int, default=None, help="Simülasyon gün sayısı geçersiz kılma (ör. 365)")
    parser.add_argument(
        "--neural-model",
        type=str,
        default=None,
        help="Başlangıçta etkinleştirilecek PyTorch .pt sınıflandırıcı yolu",
    )
    parser.add_argument("--no-browser", action="store_true", help="Tarayıcıyı otomatik açma")
    args = parser.parse_args(argv)

    server = create_server(
        host=args.host,
        port=args.port,
        config_path=args.config,
        days=args.days,
        neural_model=args.neural_model,
    )
    url = f"http://{args.host}:{args.port}"
    print(f"Simülasyon arayüzü çalışıyor: {url} (çıkmak için Ctrl+C)")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
