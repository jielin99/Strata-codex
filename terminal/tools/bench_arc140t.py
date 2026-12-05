"""Measure the Arc 140T Qwen4 API with a fixed context and recorded input/output digests."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import time
from urllib.parse import urlsplit


PROMPTS = (
    ("en-1", "Explain how tides form to a curious adult. Write about 300 words of connected prose with examples from different coastlines."),
    ("en-2", "Describe how a city can improve its bus network. Write about 300 words of connected prose explaining concrete decisions and tradeoffs."),
    ("zh", "请用中文写一篇关于城市公交优化的文章，需要具体举例，约八百字。"),
)


@contextmanager
def request(base, endpoint, body=None):
    for attempt in range(3):
        conn = HTTPConnection(base.hostname, base.port, timeout=5)
        try:
            conn.connect()
            break
        except OSError:
            conn.close()
            if attempt == 2:
                raise
            time.sleep(0.5)
    try:
        conn.sock.settimeout(1800 if body is not None else 10)
        data = json.dumps(body).encode() if body is not None else None
        conn.request("POST" if data is not None else "GET", base.path.rstrip("/") + endpoint, data,
                     {"Content-Type": "application/json"})
        with conn.getresponse() as response:
            if response.status != 200:
                raise RuntimeError(f"HTTP {response.status} for {endpoint}: {response.read(1000).decode(errors='replace')}")
            yield response
    finally:
        conn.close()


def status(base):
    with request(base, "/status") as response:
        return json.load(response)


def measure(base, model, prompt, max_tokens):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0,
            "reasoning_effort": "off", "max_tokens": max_tokens, "stream": True}
    start = time.perf_counter()
    first = None
    tokens = []
    finish = None
    with request(base, "/chat/completions", body) as response:
        for line in response:
            if not line.startswith(b"data: "):
                continue
            data = line[6:].strip()
            if data == b"[DONE]":
                break
            event = json.loads(data)
            if event.get("error"):
                raise RuntimeError(event["error"])
            for choice in event.get("choices", []):
                finish = choice.get("finish_reason") or finish
                content = choice.get("delta", {}).get("content")
                if content:
                    if first is None:
                        first = time.perf_counter() - start
                    tokens.append(content)
    elapsed = time.perf_counter() - start
    if first is None or finish not in ("stop", "length"):
        raise RuntimeError(f"incomplete generation, finish={finish!r}")
    text = "".join(tokens).strip()
    return {"prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "text": text, "finish": finish, "ttft_s": round(first, 3), "total_s": round(elapsed, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8088/v1")
    parser.add_argument("--context", type=int, default=131072)
    parser.add_argument("--input", type=Path, help="one UTF-8 prompt file in place of the three short prompts")
    parser.add_argument("--expect", help="exact answer for the supplied prompt (ignoring trailing . or !)")
    parser.add_argument("--cold", action="store_true", help="require zero tokens reused by the engine")
    args = parser.parse_args()
    base = urlsplit(args.url)
    if args.expect is not None and args.input is None:
        parser.error("--expect requires --input")
    if base.scheme != "http" or not base.hostname:
        parser.error("--url needs an http:// server URL")
    current = status(base)
    if not current["loaded"] or current["context"]["max_positions"] != args.context:
        raise RuntimeError(f"expected a loaded model at {args.context} context")
    if current["activity"]["in_flight"]:
        raise RuntimeError("another request is in progress")
    model = current["model"]
    cases = ((args.input.name, args.input.read_text(encoding="utf-8")),) if args.input else PROMPTS
    cap = 32 if args.expect is not None else 128
    for label, prompt in cases:
        outcome = measure(base, model, prompt, cap)
        final = status(base)
        if final["activity"]["requests"] != current["activity"]["requests"] + 1:
            raise RuntimeError("another request made the server timings ambiguous")
        timing = final["last_timings"]
        if args.cold and timing["cache_n"]:
            raise RuntimeError(f"not a cold run: {timing['cache_n']} tokens reused")
        if not args.input and timing["predicted_n"] != cap:
            raise RuntimeError(f"short test did not generate {cap} tokens")
        if args.expect is not None and outcome["text"].rstrip(".!") != args.expect:
            raise RuntimeError(f"expected {args.expect!r}, received {outcome['text']!r}")
        print(json.dumps({"label": label, "model": model, "engine": final["engine"], "context": args.context,
                          **outcome, "timing": timing}, ensure_ascii=True), flush=True)
        current = final


if __name__ == "__main__":
    main()
