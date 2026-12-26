"""Tiny LoRA / QLoRA trainer for invoice extraction (Colab T4, Kaggle or CPU).

    pip install -r eval/finetune/requirements-finetune.txt
    python -m eval.finetune.train_lora --data eval/dataset/train.jsonl \
        --model Qwen/Qwen2.5-1.5B-Instruct --output-dir finetune-out --epochs 2 --qlora

Custom loop: computes completion-only loss and asks the model for logits only on the
completion tokens (``logits_to_keep``), which keeps CPU runs viable for small models.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import torch
import torch.nn.functional as F
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig


def load_examples(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def encode(tokenizer, messages: list[dict]) -> tuple[list[int], int, list[int]]:
    """Return (full_ids, prompt_len, completion_ids)."""
    prompt_text = tokenizer.apply_chat_template(messages[:-1], add_generation_prompt=True,
                                                tokenize=False)
    completion = messages[-1]["content"] + tokenizer.eos_token
    prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
    completion_ids = tokenizer(completion, add_special_tokens=False)["input_ids"]
    return prompt_ids + completion_ids, len(prompt_ids), completion_ids


def main() -> None:
    parser = argparse.ArgumentParser(description="LoRA fine-tune an open-weight model on invoice JSONL")
    parser.add_argument("--data", default="eval/dataset/train.jsonl")
    parser.add_argument("--model", default="Qwen/Qwen2.5-1.5B-Instruct")
    parser.add_argument("--output-dir", default="finetune-out")
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--max-length", type=int, default=4096)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--threads", type=int, default=0, help="CPU threads (0 = library default)")
    parser.add_argument("--qlora", action="store_true", help="4-bit base model (needs a CUDA GPU)")
    parser.add_argument("--merge", action="store_true", help="merge adapter into a standalone HF model")
    args = parser.parse_args()

    if args.threads:
        torch.set_num_threads(args.threads)
    tokenizer = AutoTokenizer.from_pretrained(args.model)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model_kwargs: dict = {}
    if args.qlora:
        model_kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16 if not torch.cuda.is_bf16_supported() else torch.bfloat16,
            bnb_4bit_use_double_quant=True,
        )
        model_kwargs["device_map"] = "auto"
    model = AutoModelForCausalLM.from_pretrained(args.model, **model_kwargs)
    if args.qlora:
        model = prepare_model_for_kbit_training(model)
    lora = LoraConfig(
        r=args.lora_r, lora_alpha=args.lora_alpha, lora_dropout=0.05, bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
    )
    model = get_peft_model(model, lora)
    model.print_trainable_parameters()
    device = next(model.parameters()).device

    rows = load_examples(Path(args.data))
    encoded = []
    for row in rows:
        ids, prompt_len, completion_ids = encode(tokenizer, row["messages"])
        if len(ids) > args.max_length:
            keep = max(0, args.max_length - prompt_len)
            completion_ids = completion_ids[:keep]
            ids = (ids[:prompt_len] + completion_ids)[:args.max_length]
        if completion_ids:
            encoded.append((ids, prompt_len, completion_ids))
    if not encoded:
        raise SystemExit("no usable training examples (all empty or truncated)")
    print(f"training on {len(encoded)} examples, max len {max(len(x[0]) for x in encoded)}")

    trainable = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(trainable, lr=args.lr, weight_decay=0.01)
    steps_per_epoch = math.ceil(len(encoded) / args.grad_accum)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, args.epochs * steps_per_epoch))

    for epoch in range(1, args.epochs + 1):
        model.train()
        optimizer.zero_grad()
        epoch_loss = 0.0
        for index, (ids, prompt_len, completion_ids) in enumerate(encoded, start=1):
            x = torch.tensor([ids], dtype=torch.long, device=device)
            completion_len = len(completion_ids)
            out = model(input_ids=x, logits_to_keep=completion_len + 1)
            logits = out.logits[:, :-1, :]              # positions predicting completion tokens
            target = torch.tensor([completion_ids], dtype=torch.long, device=device)
            loss = F.cross_entropy(logits.reshape(-1, logits.shape[-1]).float(),
                                   target.reshape(-1))
            (loss / args.grad_accum).backward()
            epoch_loss += float(loss.detach())
            if index % args.grad_accum == 0 or index == len(encoded):
                torch.nn.utils.clip_grad_norm_(trainable, 1.0)
                optimizer.step()
                optimizer.zero_grad()
                scheduler.step()
                print(f"epoch {epoch} step {index}/{len(encoded)} loss {epoch_loss / index:.4f}", flush=True)
        print(f"epoch {epoch} mean loss {epoch_loss / len(encoded):.4f}", flush=True)

    adapter_dir = Path(args.output_dir) / "adapter"
    adapter_dir.parent.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)
    print(f"saved LoRA adapter to {adapter_dir}")

    if args.merge:
        merged = model.merge_and_unload()
        merged_dir = Path(args.output_dir) / "merged"
        merged.save_pretrained(merged_dir)
        tokenizer.save_pretrained(merged_dir)
        print(f"saved merged model to {merged_dir}  (convert to GGUF for Ollama/llama.cpp)")


if __name__ == "__main__":
    main()
