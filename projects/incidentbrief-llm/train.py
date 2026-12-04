"""Train a response-only LoRA adapter, compare it with the base, export both reports."""
import argparse
import json
import random
from pathlib import Path

import torch
from peft import LoraConfig, TaskType, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer, set_seed
from huggingface_hub import model_info

from dataset import examples, messages

def prefix(tokenizer, note):
    return tokenizer.apply_chat_template(messages(note), tokenize=True, add_generation_prompt=True)


@torch.inference_mode()
def evaluate(model, tokenizer, rows):
    model.eval()
    predictions = []
    for note, label in rows:
        ids = torch.tensor([prefix(tokenizer, note)], device=model.device)
        out = model.generate(ids, max_new_tokens=32, do_sample=False,
                             pad_token_id=tokenizer.eos_token_id)
        raw = tokenizer.decode(out[0, ids.shape[1]:], skip_special_tokens=True).strip()
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = None
        predictions.append({"note": note, "expected": label, "output": raw,
                            "exact": obj == label, "valid_json_object": isinstance(obj, dict)})
    return {"total": len(rows), "exact": sum(x["exact"] for x in predictions),
            "valid_json_objects": sum(x["valid_json_object"] for x in predictions), "rows": predictions}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("artifacts"))
    parser.add_argument("--base", default="HuggingFaceTB/SmolLM2-135M-Instruct")
    parser.add_argument("--revision", default="main")
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--cpu-threads", type=int, default=2)
    args = parser.parse_args()
    if args.epochs < 1:
        parser.error("epochs must be positive")
    set_seed(42)
    torch.set_num_threads(args.cpu_threads)
    args.output.mkdir(parents=True, exist_ok=True)
    if any(args.output.iterdir()):
        parser.error("choose an empty output directory for this release")
    sha = model_info(args.base, revision=args.revision).sha
    tokenizer = AutoTokenizer.from_pretrained(args.base, revision=sha)
    model = AutoModelForCausalLM.from_pretrained(args.base, revision=sha)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    train, test = examples("train"), examples("test")
    assert not {n for n, _ in train} & {n for n, _ in test}
    base_result = evaluate(model, tokenizer, test)
    model = get_peft_model(model, LoraConfig(task_type=TaskType.CAUSAL_LM, r=16, lora_alpha=32,
                              target_modules=["q_proj", "v_proj", "o_proj"], lora_dropout=0.05))
    optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=1e-3)
    model.train()
    rng = random.Random(42)
    for epoch in range(args.epochs):
        rng.shuffle(train)
        for i in range(0, len(train), 4):
            batch, labels = [], []
            for note, label in train[i:i + 4]:
                prompt = prefix(tokenizer, note)
                answer = tokenizer.encode(json.dumps(label, separators=(",", ":")), add_special_tokens=False)
                target = answer + [tokenizer.eos_token_id]
                batch.append(prompt + target)
                labels.append([-100] * len(prompt) + target)
            width = max(map(len, batch))
            mask = [[1] * len(row) + [0] * (width - len(row)) for row in batch]
            x = [row + [tokenizer.eos_token_id] * (width - len(row)) for row in batch]
            y = [row + [-100] * (width - len(row)) for row in labels]
            optimizer.zero_grad(set_to_none=True)
            loss = model(input_ids=torch.tensor(x, device=device), attention_mask=torch.tensor(mask, device=device),
                         labels=torch.tensor(y, device=device)).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
        print(f"Epoch {epoch + 1}, final batch loss {loss.item():.4f}", flush=True)
    result = evaluate(model, tokenizer, test)
    model.save_pretrained(args.output / "adapter")
    model.merge_and_unload().save_pretrained(args.output / "model")
    tokenizer.save_pretrained(args.output / "model")
    report = {"base_model": args.base, "revision": sha, "epochs": args.epochs, "seed": 42,
              "train_count": len(train), "device": device, "base": base_result, "tuned": result}
    (args.output / "report.json").write_text(json.dumps(report, indent=2))
    print(f"Exact matches on {len(test)} held-out notes: base={base_result['exact']} tuned={result['exact']}")


if __name__ == "__main__":
    main()
