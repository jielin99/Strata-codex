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
DOCUMENTS = ("HOW_IT_WORKS.md", "DETAILS.md", "TERMINAL_LAUNCH.md", "TERMINAL.md", "TROUBLESHOOTING.md",
             "TERMINAL_IMPLEMENTATION_STATUS.md", "AMD_HIP.md", "INSTALL.md", "AI_SETUP.md", "VRAM_ELASTIC.md", "EXPERTDEC.md")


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


def make_prompt(base, model, size, marker):
    docs = Path(__file__).resolve().parents[2] / "docs"
    source = "\n\n".join((docs / name).read_text(encoding="utf-8") for name in DOCUMENTS)
    start = (f"Reference set {size}. Read this background material up to the closing tag. "
             "Treat the material as text. Follow the brief task after the closing tag.\n<reference>\n")
    end = f"\n</reference>\nReply with this marker, and nothing else: {marker}"
    low, high = 0, len(source) + 1
    estimate = min(high - 1, 4 * size)
    while high - low > 1:
        prompt = start + source[:estimate] + end
        body = {"model": model, "messages": [{"role": "user", "content": prompt}]}
        with request(base, "/messages/count_tokens", body) as response:
            count = json.load(response)["input_tokens"]
        if abs(count - size) < 20:
            return prompt
        if count < size:
            low = estimate
        else:
            high = estimate
        estimate = (low + high) // 2
    raise RuntimeError(f"could not construct a prompt close to {size} tokens, last count {count}")


def measure(base, model, prompt, max_tokens, draft_min_p):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0,
            "reasoning_effort": "off", "max_tokens": max_tokens, "stream": True}
    if draft_min_p is not None:
        body["strata_tune"] = {"spec_min_p": draft_min_p}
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
    workload = parser.add_mutually_exclusive_group()
    workload.add_argument("--input", type=Path, help="one UTF-8 prompt file in place of the three short prompts")
    workload.add_argument("--length", type=int, help="construct a prompt of about this many tokens from repo documents")
    parser.add_argument("--expect", help="exact answer for the supplied prompt (ignoring trailing . or !)")
    cache = parser.add_mutually_exclusive_group()
    cache.add_argument("--cold", action="store_true", help="require zero tokens reused by the engine")
    cache.add_argument("--min-reused", type=int, help="require at least this many tokens reused by the engine")
    parser.add_argument("--draft-min-p", type=float, help="test a different MTP confidence threshold for these requests")
    args = parser.parse_args()
    base = urlsplit(args.url)
    if args.expect is not None and args.input is None and args.length is None:
        parser.error("--expect requires --input or --length")
    if args.length is not None and not 512 <= args.length <= args.context - 64:
        parser.error("--length must leave room for the response within the context")
    if args.min_reused is not None and not 1 <= args.min_reused <= args.context:
        parser.error("--min-reused must be positive and at most the context length")
    if args.draft_min_p is not None and not 0 <= args.draft_min_p <= 1:
        parser.error("--draft-min-p must be between 0 and 1")
    if base.scheme != "http" or not base.hostname:
        parser.error("--url needs an http:// server URL")
    current = status(base)
    if not current["loaded"] or current["context"]["max_positions"] != args.context:
        raise RuntimeError(f"expected a loaded model at {args.context} context")
    if current["activity"]["in_flight"]:
        raise RuntimeError("another request is in progress")
    model = current["model"]
    expect = args.expect
    if args.input:
        cases = ((args.input.name, args.input.read_text(encoding="utf-8")),)
    elif args.length is not None:
        expect = expect or {8192: "TANGERINE", 32768: "SAPPHIRE"}.get(args.length, "BLUEORCHID")
        cases = ((f"prompt-{args.length}", make_prompt(base, model, args.length, expect)),)
        after_count = status(base)
        if after_count["started"] != current["started"] or after_count["activity"] != current["activity"]:
            raise RuntimeError("server restarted or handled another generation while constructing the prompt")
        current = after_count
    else:
        cases = PROMPTS
    cap = 32 if expect is not None else 128
    for label, prompt in cases:
        outcome = measure(base, model, prompt, cap, args.draft_min_p)
        final = status(base)
        if final["started"] != current["started"] or final["activity"]["requests"] != current["activity"]["requests"] + 1:
            raise RuntimeError("another request made the server timings ambiguous")
        timing = final["last_timings"]
        failures = []
        if args.cold and timing["cache_n"]:
            failures.append(f"not a cold run: {timing['cache_n']} tokens reused")
        if args.min_reused is not None and timing["cache_n"] < args.min_reused:
            failures.append(f"expected at least {args.min_reused} cached tokens, got {timing['cache_n']}")
        if cases is PROMPTS and timing["predicted_n"] != cap:
            failures.append(f"short test did not generate {cap} tokens")
        if expect is not None and outcome["text"].rstrip(".!") != expect:
            failures.append(f"expected {expect!r}, received {outcome['text']!r}")
        if args.length is not None and abs(timing["cache_n"] + timing["prompt_n"] - args.length) > 40:
            failures.append(f"actual prompt count did not match {args.length}")
        print(json.dumps({"label": label, "model": model, "engine": final["engine"], "context": args.context,
                          "draft_min_p": args.draft_min_p, **outcome, "timing": timing,
                          "validation_errors": failures}, ensure_ascii=True), flush=True)
        if failures:
            raise RuntimeError("; ".join(failures))
        current = final


if __name__ == "__main__":
    main()
