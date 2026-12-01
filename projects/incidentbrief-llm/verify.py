"""Black-box serving check for a local vLLM instance. Reports latency and returned labels."""
import json
import os
import time
from urllib.request import Request, urlopen

from dataset import messages, examples

endpoint = os.getenv("INCIDENTBRIEF_URL", "http://127.0.0.1:18082")
key = os.environ["VLLM_API_KEY"]
headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
with urlopen(Request(endpoint + "/v1/models", headers=headers), timeout=15) as response:
    assert "incidentbrief" in {row["id"] for row in json.load(response)["data"]}
rows = []
for note, expected in examples("test")[:3]:
    payload = {"model": "incidentbrief", "messages": messages(note), "temperature": 0,
               "max_tokens": 40}
    started = time.monotonic()
    req = Request(endpoint + "/v1/chat/completions", data=json.dumps(payload).encode(), headers=headers)
    with urlopen(req, timeout=120) as response:
        raw = json.load(response)["choices"][0]["message"]["content"]
    try:
        obj = json.loads(raw)
    except ValueError:
        obj = None
    rows.append({"expected": expected, "raw": raw, "exact": obj == expected,
                 "latency_ms": round((time.monotonic() - started) * 1000)})
with urlopen(Request(endpoint + "/metrics", headers=headers), timeout=15) as response:
    assert b"vllm:" in response.read(), "Missing inference metrics"
with open("artifacts/serving.json", "w") as handle:
    json.dump(rows, handle, indent=2)
print(json.dumps(rows))
assert any(r["exact"] for r in rows), "Serving quality smoke failed"
