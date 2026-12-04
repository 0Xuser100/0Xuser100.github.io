# IncidentBrief LLM

A local model converts short English service-incident notes into two fields: the affected service and its impact. The four services and three impact categories are defined in `dataset.py`. The output is for operator review. A downstream consumer should validate the two labels before using them.

## Reproduce a release

Use Python 3.11 and an empty output directory. The first run downloads public weights. A CPU is sufficient for training. For the vLLM CPU image, use a compatible Linux x86 host.

```sh
python -m venv .venv
. .venv/bin/activate
pip install --index-url https://download.pytorch.org/whl/cpu torch==2.6.0
pip install -r requirements.txt
python train.py --output artifacts
export VLLM_API_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(32))')"
docker compose up -d --wait
python verify.py
docker compose down
```

The trainer resolves the public SmolLM2-135M-Instruct model to a commit SHA. Pass that SHA to `--revision` to replay the run. Retain `artifacts/adapter/` for the small PEFT weights, `artifacts/model/` for merged weights and tokenizer, and `artifacts/report.json` for both sets of predictions. The base checkpoint remains separate. The server loads the merged release. For repeat deployments set `VLLM_CPU_IMAGE` to the digest recorded by CI.

## What to study

1. Follow one synthetic note through `dataset.py`. Training contains 48 notes from 12 descriptions crossed with four services. The 12 held-out notes use three independently written descriptions. Service names and output categories intentionally overlap. Exact note overlap is checked.
2. In `train.py`, only answer tokens and EOS contribute to the loss. The base stays frozen while rank-16 LoRA adapters update query, value and output projections. Greedy decoding runs on the same held-out notes before and after training. Examine JSON validity, exact field matches and individual failures.
3. In `compose.yaml`, vLLM exposes authenticated OpenAI-format inference on loopback, a health endpoint, and Prometheus metrics. `verify.py` calls the actual model endpoint, records three per-request latencies and validates output. These three samples are an integration check; they do not establish throughput under load.
4. Before promoting a release, inspect the CI report and synthetic-domain limitations. Production traffic needs a representative independent evaluation set, sensitive-data handling and workload-specific limits. To roll back, retain the previous merged model directory and serving image digest, point the read-only mount to them and recreate the service. Keep raw incident text out of operational logs.

The source weights are [SmolLM2-135M-Instruct](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct). This project uses generated fixtures and ships no customer data.
