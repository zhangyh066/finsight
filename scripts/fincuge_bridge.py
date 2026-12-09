from __future__ import annotations

import argparse
import json
import sys
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4


def generate_base(webui, messages, max_new_tokens):
    import torch

    harness = webui.H
    if harness is None:
        raise RuntimeError("model_not_ready")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 8:
        raise ValueError("messages 必须包含 1–8 条消息")
    if not isinstance(max_new_tokens, int) or not 1 <= max_new_tokens <= 256:
        raise ValueError("max_new_tokens 必须在 1–256 之间")
    normalized = []
    for message in messages:
        if not isinstance(message, dict) or message.get("role") not in {"system", "user"}:
            raise ValueError("仅支持 system/user 消息")
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("消息内容不能为空")
        normalized.append({"role": message["role"], "content": content.strip()})
    if sum(len(message["content"]) for message in normalized) > 12000:
        raise ValueError("消息总长度超过 12000 字符")

    started = time.perf_counter()
    with webui.LOCK:
        kwargs = {
            "tokenize": True,
            "add_generation_prompt": True,
            "return_tensors": "pt",
        }
        if harness.has_think:
            kwargs["enable_thinking"] = False
        encoded = harness.tok.apply_chat_template(normalized, **kwargs)
        input_ids = encoded["input_ids"].to(harness.dev)
        with harness.model.disable_adapter():
            with torch.inference_mode():
                output = harness.model.generate(
                    input_ids,
                    max_new_tokens=max_new_tokens,
                    do_sample=False,
                    pad_token_id=harness.tok.pad_token_id,
                    eos_token_id=harness.tok.eos_token_id,
                )
        sequence = output[0][input_ids.shape[1]:]
        text = harness.tok.decode(sequence, skip_special_tokens=True).strip()
    return {
        "status": "completed",
        "task": "base_generate",
        "adapter": "none",
        "model": "qwen3-base-no-adapter",
        "text": text,
        "request_id": uuid4().hex,
        "latency_ms": round((time.perf_counter() - started) * 1000),
    }


def build_handler(webui):
    class FinSightBridgeHandler(webui.Handler):
        def do_GET(self):
            if urlparse(self.path).path == "/api/health":
                self._send(200, json.dumps({
                    "ok": webui.H is not None,
                    "batch": webui.BATCH is not None,
                    "base_generate": True,
                    "shared_base": True,
                    "serial_inference": True,
                }))
                return
            super().do_GET()

        def do_POST(self):
            if urlparse(self.path).path != "/api/base/generate":
                super().do_POST()
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 65536:
                    raise ValueError("请求为空或超过 64 KiB")
                payload = json.loads(self.rfile.read(size))
                result = generate_base(
                    webui,
                    payload.get("messages"),
                    payload.get("max_new_tokens", 220),
                )
                self._send(200, json.dumps(result, ensure_ascii=False))
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
                self._send(400, json.dumps({"error": str(error)}, ensure_ascii=False))
            except Exception as error:
                self._send(500, json.dumps(
                    {"error": f"{type(error).__name__}: {error}"}, ensure_ascii=False
                ))

    return FinSightBridgeHandler


def main():
    parser = argparse.ArgumentParser(description="复用 FinCUGE 单实例，增加无 LoRA 的本地查询改写接口")
    parser.add_argument("--root", required=True)
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1", "localhost"))
    parser.add_argument("--port", type=int, default=7860)
    args = parser.parse_args()
    root = Path(args.root).expanduser().resolve()
    if not (root / "webui.py").is_file():
        raise SystemExit("FinCUGE webui.py 不存在")
    sys.path.insert(0, str(root))
    import webui

    webui.H = webui.Harness()
    webui.BATCH = webui.BatchManager(webui.H, webui.LOCK)
    server = ThreadingHTTPServer((args.host, args.port), build_handler(webui))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        webui.BATCH.shutdown()
        server.shutdown()


if __name__ == "__main__":
    main()
