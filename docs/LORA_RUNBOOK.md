# LoRA runbook — actually training + before/after evaluation

Goal: train a small LoRA adapter on the synthetic invoice data, evaluate **base model** and
**fine-tuned adapter** with the same harness, and commit both reports. No numbers should be
written into the README until the harness produces them.

## Recommended environment

| Option | Model | Notes |
|---|---|---|
| **Google Colab free T4** (recommended) | `Qwen/Qwen2.5-3B-Instruct` + QLoRA | ~20–45 min for 100–150 examples; free GPU; notebook disconnects after idle |
| Kaggle Notebook (free, 30 h/week GPU) | same | Use T4 x2 accelerator; more stable for long runs |
| Local CPU/8 GB RAM | `Qwen/Qwen2.5-1.5B-Instruct` plain LoRA | works but slow (hours); good fallback |
| Local CUDA ≥8 GB VRAM | 1.5B plain LoRA or 3B QLoRA | same commands without Colab |

## Step 1 — Colab setup (all cells in one notebook)

```python
# Cell 1: get the repo + free T4
!nvidia-smi -L
%cd /content
# either clone your repo:
!git clone <your-repo-url> docint
# or upload the project and unzip it to /content/docint
%cd /content/docint/backend

!apt-get -qq install -y tesseract-ocr tesseract-ocr-eng > /dev/null
!pip -q install -r requirements.txt -r eval/finetune/requirements-finetune.txt
```

```python
# Cell 2: generate training data (fresh split; committed test split stays held out)
!python -m eval.gen.generate --out eval/dataset/train --count 120 --seed 11 --degraded
!python -m eval.finetune.build_dataset \
    --dataset eval/dataset/train --out eval/dataset/train.jsonl
# check example count and inspect one target
!wc -l eval/dataset/train.jsonl
```

```python
# Cell 3: train + merge adapter
!python -m eval.finetune.train_lora \
    --data eval/dataset/train.jsonl \
    --model Qwen/Qwen2.5-3B-Instruct \
    --output-dir finetune-out \
    --epochs 2 --qlora --merge \
    --batch-size 1 --grad-accum 8 --max-length 3072
```

If you hit OOM: lower `--max-length 2048` (system prompt + document is long) or use
`Qwen/Qwen2.5-1.5B-Instruct` with `--qlora`. If loss does not move, check
`train_lora.py` printed trainable params and that `train.jsonl` is non-empty.

```python
# Cell 4: serve the adapter on localhost:8080 (OpenAI-compatible)
import os, subprocess, sys, time, urllib.request

def start_server(adapter_dir, port=8080):
    env = dict(os.environ, BASE_MODEL="Qwen/Qwen2.5-3B-Instruct", ADAPTER_DIR=adapter_dir)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "eval.finetune.serve_adapter:app",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        env=env,
    )
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/docs", timeout=1)
            return proc
        except Exception:
            time.sleep(2)
    raise RuntimeError("adapter server did not start")

# fine-tuned model
proc = start_server("/content/docint/backend/finetune-out/adapter")
!LLM_PROVIDER=openai_compat LLM_BASE_URL=http://127.0.0.1:8080/v1 \
LLM_API_KEY=x LLM_MODEL=qwen-invoice \
python -m eval.run_eval --split test --out docs/eval-report-finetuned.md
proc.terminate(); time.sleep(3)

# base model baseline (same server, no adapter)
proc = start_server("")
!LLM_PROVIDER=openai_compat LLM_BASE_URL=http://127.0.0.1:8080/v1 \
LLM_API_KEY=x LLM_MODEL=Qwen/Qwen2.5-3B-Instruct \
python -m eval.run_eval --split test --out docs/eval-report-base-qwen.md
proc.terminate()
```

```python
# Cell 5: download reports from Colab
from google.colab import files
files.download("/content/docint/backend/docs/eval-report-finetuned.md")
files.download("/content/docint/backend/docs/eval-report-base-qwen.md")
```

Copy the two reports + the newest files in `eval/results/` back into the repo and commit.

## Step 2 — Sanity checks before trusting numbers

- `train.jsonl` was built from `--seed 11`; the committed test dataset (`eval/dataset/test`)
  was never used for training (no leakage).
- The harness writes `Model:` and `Prompt version:` in each report header — verify one says
  `qwen-invoice` and the other `Qwen/Qwen2.5-3B-Instruct`.
- Evidence check is still active: any hallucinated value is rejected → hallucination rate
  should stay near 0%; look at field accuracy, JSON-valid rate, line-item F1 and latency too.
- If `eval-report-finetuned.md` has many `HARNESS_ERROR`, check adapter server logs and the
  request timeout (`LLM` timeout in provider is 150 s; first call loads the model).

## Step 3 — Add the comparison table

Add a new section to `docs/AI_USAGE.md` or README with measured values only:

| Model | Field exact-match | Hallucination | Line-item F1 | Review rate | Latency p50 |
|---|---|---|---|---|---|
| `heuristic-v1` | from existing report | | | | |
| `Qwen/Qwen2.5-3B-Instruct` (base) | from `eval-report-base-qwen.md` | | | | |
| `qwen-invoice` (LoRA) | from `eval-report-finetuned.md` | | | | |

Also note: train examples count, epochs, LoRA r=16, seed, hardware (Colab T4), and an honest
sentence about whether fine-tuning helped or not. A well-reported negative result is still
strong interview material.

## Step 4 — Optional: deploy the fine-tuned model on the free Oracle VM

```bash
# after copying finetune-out/merged (or converting to GGUF)
git clone https://github.com/ggerganov/llama.cpp && cd llama.cpp && cmake -B build && cmake --build build -j
pip install -r requirements.txt
python convert_hf_to_gguf.py /path/to/finetune-out/merged --outfile qwen-invoice.gguf
./build/bin/llama-quantize qwen-invoice.gguf qwen-invoice-q4.gguf Q4_K_M
# either run llama-server:
./build/bin/llama-server -m qwen-invoice-q4.gguf --port 8080
# or register with Ollama and use it from docker-compose.prod.yml (LLM_MODEL=qwen-invoice)
```

Then point `LLM_BASE_URL` at the endpoint and re-run `eval.run_eval` on the VM to measure the
quantized deployed version.

## Local (no Colab) alternative

```bash
cd backend
python -m eval.gen.generate --out eval/dataset/train --count 60 --seed 11 --degraded
python -m eval.finetune.build_dataset --dataset eval/dataset/train --out eval/dataset/train.jsonl
pip install -r eval/finetune/requirements-finetune.txt
python -m eval.finetune.train_lora --data eval/dataset/train.jsonl \
  --model Qwen/Qwen2.5-1.5B-Instruct --output-dir finetune-out --epochs 2 --merge
# serve + eval the same way as Cell 4
```

**Measured CPU reality check (this machine: 4-core laptop CPU, no GPU):** downloading a
135M model and loading it works, but one training step on ~1,100-token sequences did not
finish within several minutes (backward through attention + LM head on CPU), so a real run
was not completed here and no fine-tuned numbers are claimed. Use free Colab T4 / Kaggle GPU
for the actual run. The trainer now supports a compact prompt and CPU-friendly knobs:

```bash
# faster local experiment: shorter prompt (must be used for eval too)
python -m eval.finetune.build_dataset --dataset eval/dataset/train \
  --out eval/dataset/train_compact.jsonl --prompt-version extract_finetune_v1.md
python -m eval.finetune.train_lora --data eval/dataset/train_compact.jsonl \
  --model HuggingFaceTB/SmolLM2-135M-Instruct --output-dir finetune-out-smol \
  --epochs 1 --lora-r 8 --lora-alpha 16 --grad-accum 4 --max-length 1400 --threads 4
# then eval with PROMPT_VERSION=extract_finetune_v1.md so the prompt matches training
```

Keep `PROMPT_VERSION=extract_finetune_v1.md` in both training (`build_dataset --prompt-version`)
and evaluation when using the compact prompt; the default stays `extract_v1.md`.
