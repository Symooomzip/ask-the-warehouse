"""Run a small, reproducible QLoRA pilot on a Colab NVIDIA GPU.

Input: training/processed/{train,dev}.jsonl from build_sft.py.
Output: a LoRA adapter and a manifest. This script does not upload anything.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import random


BASE_MODEL = "Qwen/Qwen2.5-Coder-0.5B-Instruct"
BASE_REVISION = "ea3f2471cf1b1f0db85067f1ef93848e38e88c25"
SEED = 42


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_records(path: Path, limit: int) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as source:
        for line in source:
            item = json.loads(line)
            messages = item["messages"]
            if [message["role"] for message in messages] != ["system", "user", "assistant"]:
                raise ValueError(f"Unexpected chat record: {item['id']}")
            rows.append({"id": item["id"], "prompt": messages[:2],
                         "completion": messages[2:]})
    random.Random(SEED).shuffle(rows)
    return rows[:limit]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("training/processed"))
    parser.add_argument("--output-dir", type=Path, default=Path("training/output/pilot-001"))
    parser.add_argument("--train-limit", type=int, default=4000)
    parser.add_argument("--dev-limit", type=int, default=256)
    parser.add_argument("--steps", type=int, default=200)
    parser.add_argument("--learning-rate", type=float, default=1e-4)
    args = parser.parse_args()
    if min(args.train_limit, args.dev_limit, args.steps) < 1:
        parser.error("limits and steps must be positive")

    import torch
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    if not torch.cuda.is_available():
        raise RuntimeError("A CUDA GPU is required. In Colab choose Runtime > Change runtime type > T4 GPU.")

    train_path = args.data_dir / "train.jsonl"
    dev_path = args.data_dir / "dev.jsonl"
    train_rows = load_records(train_path, args.train_limit)
    dev_rows = load_records(dev_path, args.dev_limit)
    if not train_rows or not dev_rows:
        raise ValueError("The train and dev files must contain records")
    train_ids = {row["id"] for row in train_rows}
    if train_ids & {row["id"] for row in dev_rows}:
        raise ValueError("The selected train and dev IDs overlap")

    torch.manual_seed(SEED)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL, revision=BASE_REVISION)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    def fits_context(row: dict) -> bool:
        # Truncating from the end could hide the reference SQL from training.
        return len(tokenizer.apply_chat_template(
            row["prompt"] + row["completion"], tokenize=True
        )) <= 1024
    train_before = len(train_rows)
    dev_before = len(dev_rows)
    train_rows = [row for row in train_rows if fits_context(row)]
    dev_rows = [row for row in dev_rows if fits_context(row)]
    if not train_rows or not dev_rows:
        raise ValueError("No selected examples fit the 1,024-token context limit")
    print(f"Examples fitting context: train {len(train_rows)}/{train_before}, "
          f"dev {len(dev_rows)}/{dev_before}")

    # QLoRA keeps the original model in four-bit NF4 and trains only LoRA weights.
    quantization = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL,
        revision=BASE_REVISION,
        quantization_config=quantization,
        dtype=torch.float16,
        device_map={"": 0},
    )
    adapter = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        target_modules="all-linear",
        bias="none",
        task_type="CAUSAL_LM",
    )
    settings = SFTConfig(
        output_dir=str(args.output_dir),
        max_steps=args.steps,
        learning_rate=args.learning_rate,
        lr_scheduler_type="linear",
        warmup_steps=6,
        per_device_train_batch_size=1,
        gradient_accumulation_steps=8,
        per_device_eval_batch_size=1,
        max_length=1024,
        completion_only_loss=True,
        packing=False,
        gradient_checkpointing=True,
        fp16=True,
        bf16=False,
        optim="adamw_torch",
        eval_strategy="steps",
        eval_steps=100,
        save_strategy="steps",
        save_steps=100,
        save_total_limit=2,
        logging_steps=10,
        report_to="none",
        seed=SEED,
        data_seed=SEED,
    )
    trainer = SFTTrainer(
        model=model,
        args=settings,
        train_dataset=Dataset.from_list(train_rows).remove_columns("id"),
        eval_dataset=Dataset.from_list(dev_rows).remove_columns("id"),
        processing_class=tokenizer,
        peft_config=adapter,
    )

    manifest = {
        "base_model": BASE_MODEL,
        "base_revision": BASE_REVISION,
        "train_sha256": sha256(train_path),
        "dev_sha256": sha256(dev_path),
        "train_examples_selected": len(train_rows),
        "dev_examples_selected": len(dev_rows),
        "train_examples_before_length_filter": train_before,
        "dev_examples_before_length_filter": dev_before,
        "train_ids_sha256": hashlib.sha256(json.dumps([r["id"] for r in train_rows]).encode()).hexdigest(),
        "gpu": torch.cuda.get_device_name(0),
        "seed": SEED,
        "lora": adapter.to_dict(),
        "training": settings.to_dict(),
        "versions": {name: importlib.metadata.version(name) for name in
                     ("torch", "transformers", "trl", "peft", "datasets", "bitsandbytes")},
    }
    (args.output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8"
    )
    result = trainer.train()
    trainer.save_model(str(args.output_dir / "adapter"))
    tokenizer.save_pretrained(str(args.output_dir / "adapter"))
    (args.output_dir / "train_result.json").write_text(
        json.dumps(result.metrics, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Adapter saved to {args.output_dir / 'adapter'}")
    print("Training loss is not execution accuracy. Run the SQL evaluator before claiming an improvement.")


if __name__ == "__main__":
    main()
