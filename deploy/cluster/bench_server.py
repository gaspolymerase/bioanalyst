"""Smoke test and speed of an OpenAI-compatible model server, for comparing engines on one GPU (vLLM vs Basalt).

    BENCH_URL=http://127.0.0.1:30000 BENCH_KEY_FILE=~/a4/serve.key BENCH_LABEL=vllm python3 bench_server.py

Prints one JSON line per measurement: a chat, a tool call, decode speed for 1 and 8 simultaneous requests (600 tokens
each, thinking off so the count is comparable), and the time to first token for an agent-sized prompt (~20k tokens of
tool output) with 1 output token. Standard library only; the key is read from a file and never printed.
"""
import json
import os
import threading
import time
import urllib.request

U = os.environ["BENCH_URL"].rstrip("/")
K = open(os.path.expanduser(os.environ["BENCH_KEY_FILE"])).read().strip()
LABEL = os.environ.get("BENCH_LABEL", "server")
MODEL = os.environ.get("BENCH_MODEL") or json.load(urllib.request.urlopen(urllib.request.Request(
    U + "/v1/models", headers={"Authorization": "Bearer " + K}), timeout=30))["data"][0]["id"]   # Basalt: its own name
NOTHINK = {"chat_template_kwargs": {"enable_thinking": False}}


def post(body, timeout=900):
    r = urllib.request.Request(U + "/v1/chat/completions", json.dumps({"model": MODEL, **body}).encode(),
                               {"Content-Type": "application/json", "Authorization": "Bearer " + K})
    t = time.time()
    d = json.load(urllib.request.urlopen(r, timeout=timeout))
    return d, time.time() - t


def emit(**kw):
    print(json.dumps({"engine": LABEL, **kw}), flush=True)


try:
    d, dt = post({"messages": [{"role": "user", "content": "Say hello in five words."}], "max_tokens": 300})
    emit(test="chat", ok=bool(d["choices"][0]["message"].get("content")), s=round(dt, 1))
except Exception as e:  # noqa: BLE001
    emit(test="chat", ok=False, error=str(e)[:200])

tool = {"type": "function", "function": {"name": "list_files", "description": "List the files in a folder",
                                         "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                                                        "required": ["path"]}}}
try:
    d, dt = post({"messages": [{"role": "user", "content": "List the files in /data with the tool."}],
                  "tools": [tool], "max_tokens": 2000})
    tc = d["choices"][0]["message"].get("tool_calls") or []
    args = json.loads(tc[0]["function"]["arguments"]) if tc else None
    emit(test="tool_call", ok=bool(tc) and tc[0]["function"]["name"] == "list_files" and args == {"path": "/data"},
         s=round(dt, 1))
except Exception as e:  # noqa: BLE001
    emit(test="tool_call", ok=False, error=str(e)[:200])

prompt = [{"role": "user", "content": "Explain how a hash table works, with three worked examples."}]


EXTRA = {"ignore_eos": True, **NOTHINK}


def one(res):
    global EXTRA
    for extra in (EXTRA, {}):
        try:
            d, dt = post({"messages": prompt, "max_tokens": 600, "temperature": 0.7, **extra})
            res.append((d.get("usage", {}).get("completion_tokens", 0), dt))
            if extra != EXTRA:
                EXTRA = {}
                emit(test="decode", note="server refused ignore_eos/chat_template_kwargs; measured without them")
            return
        except Exception as e:  # noqa: BLE001
            err = str(e)[:200]
    res.append((0, 0))
    emit(test="decode", error=err)


for n in (1, 1, 8):
    res = []
    th = [threading.Thread(target=one, args=(res,)) for _ in range(n)]
    t = time.time()
    [x.start() for x in th]
    [x.join() for x in th]
    wall = time.time() - t
    toks = sum(a for a, _ in res)
    per = [a / b for a, b in res if b]
    emit(test="decode", concurrent=n, tokens=toks, wall_s=round(wall, 1), total_tok_s=round(toks / wall, 1),
         per_request_tok_s=round(sum(per) / max(len(per), 1), 1))

# an agent-sized prompt: ~20k tokens of tool-result-like text (prefill), 1 token out
rows = "\n".join(f"cell_{i},cluster_{i % 17},{(i * 37) % 1000 / 10:.1f},{(i * 53) % 977},CD{(i % 40) + 1}+"
                 for i in range(2600))
for attempt in (1, 2):
    try:
        d, dt = post({"messages": [{"role": "user", "content": f"Here is a table:\n{rows}\nReply with OK."}],
                      "max_tokens": 1, **NOTHINK})
        emit(test="prefill", attempt=attempt, prompt_tokens=d.get("usage", {}).get("prompt_tokens"), s=round(dt, 2))
    except Exception as e:  # noqa: BLE001
        emit(test="prefill", attempt=attempt, error=str(e)[:200])
