# Fine-tuning an open-weight extractor (LoRA / QLoRA)

Goal: improve structured invoice extraction with an open-weight model, evaluated honestly
against the same held-out `eval/dataset/test` split as `heuristic-v1` and Anthropic.

## 1. Build training data (reuses the synthetic generator + labels)

```bash
cd backend
python -m eval.gen.generate --out eval/dataset/train --count 150 --seed 11 --degraded
python -m eval.finetune.build_dataset \
  --dataset eval/dataset/train --out eval/dataset/train.jsonl
```

`build_dataset` runs the real ingestion (text layer/OCR) to produce `<document>` text and
converts each label JSON into the `invoice_extraction.schema.json` shape with verbatim
`evidence` lines copied from the document. Multi-invoice files (e.g. the register CSV) are
skipped. Pass `--prompt-version extract_finetune_v1.md` to train with the compact prompt
(~3x shorter) and set the same `PROMPT_VERSION` during evaluation.

The trainer (`train_lora.py`) uses a custom completion-only loop with `logits_to_keep` so it
works on CPU for very small models and on GPU with `--qlora`; see `docs/LORA_RUNBOOK.md` for
the measured CPU note and a step-by-step Colab runbook.

## 2. Train on a free GPU (Colab T4 / Kaggle) or locally

```bash
pip install -r eval/finetune/requirements-finetune.txt
python -m eval.finetune.train_lora \
  --data eval/dataset/train.jsonl \
  --model Qwen/Qwen2.5-3B-Instruct \
  --output-dir finetune-out \
  --epochs 2 --qlora --merge
```

- 1.5B: plain LoRA fits ~8 GB RAM/VRAM (CPU works, slow).
- 3B: use `--qlora` on a free T4 (4-bit base + LoRA adapter).
- `--merge` writes a standalone HF model for conversion to GGUF.

## 3. Serve it OpenAI-compatible and point docint at it

**Option A — adapter server (Python):**

```bash
BASE_MODEL=Qwen/Qwen2.5-3B-Instruct ADAPTER_DIR=finetune-out/adapter \
  uvicorn eval.finetune.serve_adapter:app --port 8080
```

**Option B — GGUF + llama.cpp / Ollama (CPU server):**

```bash
python llama.cpp/convert_hf_to_gguf.py finetune-out/merged --outfile qwen-invoice.gguf
llama-quantize qwen-invoice.gguf qwen-invoice-q4.gguf Q4_K_M
llama-server -m qwen-invoice-q4.gguf --port 8080          # or `ollama create` from a Modelfile
```

Then either eval path uses the normal pipeline (evidence check + validation unchanged):

```bash
export LLM_PROVIDER=openai_compat LLM_BASE_URL=http://localhost:8080/v1 \
       LLM_API_KEY=x LLM_MODEL=qwen-invoice
python -m eval.run_eval --split test --out docs/eval-report-finetuned.md

# baseline open-weight model without the adapter (before/after)
LLM_MODEL=Qwen/Qwen2.5-3B-Instruct python -m eval.run_eval \
  --split test --out docs/eval-report-base-qwen.md
```

## 4. Report

Compare in README / `docs/AI_USAGE.md`: field exact-match, JSON-valid rate, hallucination
(evidence-rejected), line-item F1, review rate and latency for heuristic vs base open model vs
LoRA model. Keep the test split untouched during training; note dataset size and seed.
