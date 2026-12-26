"""Serve a LoRA adapter as an OpenAI-compatible /v1/chat/completions endpoint.

    uvicorn eval.finetune.serve_adapter:app --port 8080
    # then run docint with:
    # LLM_PROVIDER=openai_compat LLM_BASE_URL=http://localhost:8080/v1 LLM_MODEL=qwen-invoice

Use llama.cpp/Ollama with the merged GGUF instead if you need CPU speed.
"""
from __future__ import annotations

import os
import time
import uuid

import torch
from fastapi import FastAPI
from pydantic import BaseModel
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE_MODEL = os.environ.get("BASE_MODEL", "Qwen/Qwen2.5-1.5B-Instruct")
ADAPTER = os.environ.get("ADAPTER_DIR", "finetune-out/adapter")
MAX_NEW_TOKENS = int(os.environ.get("SERVER_MAX_NEW_TOKENS", "1024"))

app = FastAPI(title="docint lora server")
_state: dict = {}


def _load() -> None:
    if _state:
        return
    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)
    model = AutoModelForCausalLM.from_pretrained(BASE_MODEL)
    if ADAPTER:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, ADAPTER)
    model.eval()
    _state.update(tokenizer=tokenizer, model=model)


class ChatRequest(BaseModel):
    model: str = "qwen-invoice"
    messages: list[dict]
    temperature: float = 0.0
    max_tokens: int = 4096
    response_format: dict | None = None
    tools: list | None = None
    tool_choice: str | None = None


@app.post("/v1/chat/completions")
def chat(body: ChatRequest):
    _load()
    tokenizer, model = _state["tokenizer"], _state["model"]
    prompt = tokenizer.apply_chat_template(body.messages, add_generation_prompt=True, tokenize=False)
    inputs = tokenizer(prompt, return_tensors="pt", add_special_tokens=False)
    with torch.no_grad():
        output = model.generate(
            **inputs, max_new_tokens=min(body.max_tokens, MAX_NEW_TOKENS), do_sample=body.temperature > 0,
            temperature=max(body.temperature, 1e-5), pad_token_id=tokenizer.eos_token_id,
        )
    content = tokenizer.decode(output[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": body.model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": int(inputs["input_ids"].shape[1]),
                  "completion_tokens": len(output[0]) - int(inputs["input_ids"].shape[1]),
                  "total_tokens": len(output[0])},
    }
