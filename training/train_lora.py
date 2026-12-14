"""Train a LoRA adapter on a small local NVIDIA card (written for a 6 GB GTX 1060).

It needs only torch, transformers and safetensors. The adapter is saved in the PEFT
layout, so llama.cpp's convert_lora_to_gguf.py can read it. Only the SQL answer
contributes to the loss: the model is not trained to repeat schemas.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import sys
import time

# Everything is local: without this, transformers may fetch and run GPU kernels from the Hub.
os.environ.update(USE_HUB_KERNELS="NO", HF_HUB_OFFLINE="1")
# A second environment may hold transformers while this one holds CUDA torch.
if os.environ.get("EXTRA_SITE"):
    sys.path.append(os.environ["EXTRA_SITE"])

import torch
from torch import nn
import torch.nn.functional as F
from safetensors.torch import save_file
from transformers import AutoModelForCausalLM, AutoTokenizer

TARGETS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")


class LoraLinear(nn.Module):
    """base(x) + B(A(x)) * alpha / r, with the base weights frozen."""

    def __init__(self, base: nn.Linear, rank: int, alpha: int):
        super().__init__()
        self.base, self.scale = base, alpha / rank
        self.a = nn.Parameter(torch.empty(rank, base.in_features, device=base.weight.device, dtype=torch.float32))
        self.b = nn.Parameter(torch.zeros(base.out_features, rank, device=base.weight.device, dtype=torch.float32))
        nn.init.kaiming_uniform_(self.a, a=math.sqrt(5))

    def forward(self, x):
        return self.base(x) + F.linear(F.linear(x, self.a), self.b) * self.scale


def add_lora(model: nn.Module, rank: int, alpha: int) -> dict[str, LoraLinear]:
    for parameter in model.parameters():
        parameter.requires_grad_(False)
    layers = {}
    for name, module in list(model.named_modules()):
        if isinstance(module, nn.Linear) and name.split(".")[-1] in TARGETS:
            parent = model.get_submodule(name.rsplit(".", 1)[0])
            layers[name] = LoraLinear(module, rank, alpha)
            setattr(parent, name.rsplit(".", 1)[1], layers[name])
    return layers


def save_adapter(layers: dict[str, LoraLinear], out: Path, base: str, rank: int, alpha: int) -> None:
    out.mkdir(parents=True, exist_ok=True)
    tensors = {}
    for name, layer in layers.items():
        tensors[f"base_model.model.{name}.lora_A.weight"] = layer.a.detach().float().cpu().contiguous()
        tensors[f"base_model.model.{name}.lora_B.weight"] = layer.b.detach().float().cpu().contiguous()
    save_file(tensors, str(out / "adapter_model.safetensors"))
    (out / "adapter_config.json").write_text(json.dumps({
        "peft_type": "LORA", "task_type": "CAUSAL_LM", "base_model_name_or_path": base, "r": rank, "lora_alpha": alpha,
        "lora_dropout": 0.0, "bias": "none", "target_modules": list(TARGETS), "use_rslora": False, "use_dora": False}, indent=2), encoding="utf-8")


def encode(path: Path, tokenizer, max_tokens: int) -> list[tuple[list[int], int]]:
    """Token ids and the position where the answer starts."""
    rows, dropped = [], 0
    for line in path.read_text(encoding="utf-8").splitlines():
        messages = json.loads(line)["messages"]
        prompt = tokenizer.apply_chat_template(messages[:2], tokenize=False, add_generation_prompt=True)
        head = tokenizer(prompt, add_special_tokens=False)["input_ids"]
        answer = tokenizer(messages[2]["content"] + "<|im_end|>", add_special_tokens=False)["input_ids"]
        if len(head) + len(answer) > max_tokens:
            dropped += 1
            continue
        rows.append((head + answer, len(head)))
    print(f"{path.name}: {len(rows)} examples, {dropped} too long, longest {max(len(r[0]) for r in rows)} tokens", flush=True)
    return rows


def batches(rows, size: int, rng: random.Random):
    """Similar lengths together, so little of the card's work goes to padding."""
    order = list(range(len(rows)))
    rng.shuffle(order)
    groups = []
    for start in range(0, len(order), size * 50):
        chunk = sorted(order[start:start + size * 50], key=lambda i: len(rows[i][0]))
        groups += [chunk[i:i + size] for i in range(0, len(chunk), size)]
    rng.shuffle(groups)
    return groups


def loss_of(model, rows, pad: int):
    """Summed loss over answer tokens, and how many there are."""
    width = max(len(ids) for ids, _ in rows)
    ids = torch.full((len(rows), width), pad)
    attention = torch.zeros_like(ids)
    wanted = torch.zeros((len(rows), width), dtype=torch.bool)
    for i, (tokens, start) in enumerate(rows):
        ids[i, :len(tokens)] = torch.tensor(tokens)
        attention[i, :len(tokens)] = 1
        wanted[i, start:len(tokens)] = True
    ids, attention, wanted = ids.cuda(), attention.cuda(), wanted.cuda()
    with torch.autocast("cuda", dtype=torch.float16):
        hidden = model.model(input_ids=ids, attention_mask=attention, use_cache=False).last_hidden_state
        # Only the answer positions go through the 151,936-wide output layer.
        logits = model.lm_head(hidden[:, :-1][wanted[:, 1:]])
    target = ids[:, 1:][wanted[:, 1:]]
    return F.cross_entropy(logits.float(), target, reduction="sum"), target.numel()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch", type=int, default=4)
    parser.add_argument("--accumulate", type=int, default=4)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--rank", type=int, default=32)
    parser.add_argument("--alpha", type=int, default=64)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--checkpointing", action="store_true")
    parser.add_argument("--max-steps", type=int, default=0, help="stop early, to test the setup")
    parser.add_argument("--memory-fraction", type=float, default=0.87, help="share of the card PyTorch may use")
    parser.add_argument("--save-every", type=int, default=50, help="steps between resume points")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    torch.manual_seed(args.seed)
    # On Windows the driver spills into slow system RAM instead of failing. With a cap,
    # PyTorch frees its cached blocks and tries again, and the run stays on the card.
    torch.cuda.set_per_process_memory_fraction(args.memory_fraction)
    rng = random.Random(args.seed)
    tokenizer = AutoTokenizer.from_pretrained(args.base)
    train = encode(args.data / "train.jsonl", tokenizer, args.max_tokens)
    dev = encode(args.data / "dev.jsonl", tokenizer, args.max_tokens)
    model = AutoModelForCausalLM.from_pretrained(args.base, dtype=torch.float16, attn_implementation="sdpa").cuda()
    layers = add_lora(model, args.rank, args.alpha)
    if args.checkpointing:
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.train()
    weights = [p for layer in layers.values() for p in (layer.a, layer.b)]
    print(f"{len(layers)} LoRA layers, {sum(p.numel() for p in weights) / 1e6:.1f} M trainable weights", flush=True)
    optimizer = torch.optim.AdamW(weights, lr=args.lr, weight_decay=0.01)
    scaler = torch.amp.GradScaler("cuda", init_scale=1024.0)
    pad = tokenizer.pad_token_id

    per_epoch = math.ceil(len(train) / args.batch / args.accumulate)
    total = args.max_steps or per_epoch * args.epochs
    warmup = max(1, min(60, total // 10))

    def rate(step):
        if step < warmup:
            return (step + 1) / warmup
        return 0.05 + 0.95 * 0.5 * (1 + math.cos(math.pi * (step - warmup) / max(1, total - warmup)))

    @torch.no_grad()
    def dev_loss():
        model.eval()
        summed = count = 0
        for start in range(0, len(dev), 4):
            loss, n = loss_of(model, dev[start:start + 4], pad)
            summed, count = summed + loss.item(), count + n
        model.train()
        return summed / count

    args.out.mkdir(parents=True, exist_ok=True)
    resume, config = args.out / "resume.pt", {
        "data": hashlib.sha256((args.data / "train.jsonl").read_bytes()).hexdigest(), "total": total, "lr": args.lr, "batch": args.batch,
        "accumulate": args.accumulate, "rank": args.rank, "alpha": args.alpha, "seed": args.seed, "max_tokens": args.max_tokens}
    step = first_epoch = first_start = resumes = 0
    seconds_before = 0.0
    if resume.exists():
        state = torch.load(resume, map_location="cuda", weights_only=True)
        if state["config"] != config:
            raise SystemExit(f"{resume} belongs to a run with other settings or data; use a new --out")
        with torch.no_grad():
            for weight, saved in zip(weights, state["weights"], strict=True):
                weight.copy_(saved)
        optimizer.load_state_dict(state["optimizer"])
        scaler.load_state_dict(state["scaler"])
        version, internal, gauss = json.loads(state["epoch_rng"])
        rng.setstate((version, tuple(internal), gauss))
        step, first_epoch, first_start, history = state["step"], state["epoch"], state["next_start"], state["history"]
        seconds_before, resumes = state["seconds"], state["resumes"] + 1
        del state
        print(f"resumed at step {step}", flush=True)
    else:
        history = [{"step": 0, "dev_loss": dev_loss()}]
        print("before training, dev loss", round(history[0]["dev_loss"], 4), flush=True)

    def save_resume(epoch, next_start, epoch_rng):
        """Written beside the old file, then swapped: a power cut never leaves half a file."""
        partial = resume.with_suffix(".tmp")
        with partial.open("wb") as file:
            torch.save({"config": config, "weights": [w.detach() for w in weights], "optimizer": optimizer.state_dict(),
                        "scaler": scaler.state_dict(), "epoch_rng": epoch_rng, "step": step, "epoch": epoch, "next_start": next_start,
                        "history": history, "seconds": seconds_before + time.time() - started, "resumes": resumes}, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(partial, resume)

    started, recent, steps_before = time.time(), [], step
    for epoch in range(first_epoch, args.epochs):
        epoch_rng = json.dumps(rng.getstate())  # enough to rebuild this epoch's order
        groups = batches(train, args.batch, rng)
        for start in range(first_start if epoch == first_epoch else 0, len(groups), args.accumulate):
            part = groups[start:start + args.accumulate]
            answers = sum(len(train[i][0]) - train[i][1] for g in part for i in g)
            for group in part:
                loss, _ = loss_of(model, [train[i] for i in group], pad)
                scaler.scale(loss / answers).backward()
                recent.append(loss.item() / answers)
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(weights, 1.0)
            for group in optimizer.param_groups:
                group["lr"] = args.lr * rate(step)
            scaler.step(optimizer)
            scaler.update()
            optimizer.zero_grad(set_to_none=True)
            step += 1
            if step % 20 == 0 or step == total:
                done_now = step - steps_before
                speed = (time.time() - started) / done_now
                print(f"step {step}/{total} loss {sum(recent) / min(done_now, 20):.4f} | {speed:.2f} s/step | {speed * (total - step) / 60:.0f} min left"
                      f" | peak {torch.cuda.max_memory_allocated() / 2**30:.1f} GB", flush=True)
                recent = []
                torch.cuda.empty_cache()  # sentence lengths vary, so unused block sizes pile up
            if step % args.save_every == 0 and step < total:
                save_resume(epoch, start + args.accumulate, epoch_rng)
            if step >= total:
                break
        history.append({"step": step, "epoch": epoch + 1, "dev_loss": dev_loss()})
        print(f"epoch {epoch + 1}: dev loss {history[-1]['dev_loss']:.4f}", flush=True)
        save_adapter(layers, args.out / f"epoch-{epoch + 1}", str(args.base), args.rank, args.alpha)
        if step >= total:
            break
        save_resume(epoch + 1, 0, json.dumps(rng.getstate()))
    manifest = {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}, "steps": step, "history": history,
                "train_examples": len(train), "dev_examples": len(dev), "minutes": round((seconds_before + time.time() - started) / 60, 1), "resumed_times": resumes,
                "gpu": torch.cuda.get_device_name(0), "torch": torch.__version__,
                "train_sha256": hashlib.sha256((args.data / "train.jsonl").read_bytes()).hexdigest(),
                "dev_sha256": hashlib.sha256((args.data / "dev.jsonl").read_bytes()).hexdigest(),
                "base_sha256": hashlib.sha256((args.base / "model.safetensors").read_bytes()).hexdigest()}
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("done", flush=True)


if __name__ == "__main__":
    main()
