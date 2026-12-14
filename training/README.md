# Training

## LoRA v3: the current model

```bash
python training/synth_v3.py --out <data>            # train, dev and the dev databases
python training/train_lora.py --base <qwen folder> --data <data> --out <run>
python training/score_dev.py --data <data> --out dev.jsonl   # llama-server with the adapter running
```

`train_lora.py` needs an NVIDIA card with 6 GB, and torch, transformers and
safetensors. It saves every 50 steps; run the same command again to resume.
Results and limits are in `docs/evaluation.md`. The rest of this page describes
the first pilot.

## Pilot 1: supervised training input

`python training/build_sft.py` converts the validated English examples into
chat records under `training/processed/`. It writes **train** and **dev** only.
The held-out test split stays in `data/processed/test.jsonl` for evaluation.

**Supervised fine-tuning** means showing a base model a question and the
desired answer so its weights learn that response pattern. In our record, the
user message contains table definitions and an English question. The assistant
message contains the reference SQLite query. The system message states the
output contract. The same contract must be used when testing and serving the
model, or results will be hard to compare.

**LoRA** is the planned training method. It learns a small set of additional
weights while leaving most base-model weights fixed. The first pilot is
prepared in `colab_train.py`; it has not yet run. Its settings are starting
values, not tuned results. See the table below.

The public source contains English questions. French warehouse questions in
`eval/warehouse_cases.json` are a holdout, not training data. We still need a
reviewed French training set before claiming bilingual model performance.

## First Colab pilot

Run `python training/make_colab_bundle.py` locally. This creates the ignored
`training/ask-the-warehouse-colab-input.zip` from the prepared train/dev
examples and `colab_train.py`. It deliberately excludes the held-out test set.
Open `training/ask_the_warehouse_colab.ipynb` in Google Colab, select a T4 GPU,
and run its cells. The notebook uploads the ZIP, installs the libraries,
trains, and downloads a result ZIP. Keep that result ZIP in
`D:\ask-the-warehouse\training\received\` for the next evaluation phase.
If you upload the ZIP more than once, Colab may rename the new copy with a
suffix such as `(2)`. The notebook accepts that name and checks the files
inside the archive before extracting it.
Do not upload access keys or customer data. This dataset is public synthetic
text-to-SQL data.

The pilot uses a pinned revision of the original Hugging Face model. The
local **GGUF** used for baseline inference is a compact *export* of that model;
training starts from the original Transformers weights. The pilot saves a
**LoRA adapter**, which is a small set of added weights. It is not yet a GGUF
file and cannot be put directly into Lambda. We will first evaluate the
adapter, then merge and export it.

| Setting | Pilot value | Plain-language meaning |
| --- | ---: | --- |
| Train examples considered | 4,000 | A seeded sample from the 46,963 prepared English train examples. Longer-than-1,024-token examples are skipped. |
| Dev examples considered | 256 | Separate examples used to monitor loss; never used to update weights. |
| Optimizer steps | 200 | Number of weight updates. A pilot limit to learn whether this setup works before a longer run. |
| Micro-batch | 1 | One example processed per GPU pass. |
| Gradient accumulation | 8 | Add eight passes before one update; effective batch size is eight. |
| Learning rate | 0.0001 | Update size. Too high can destabilize learning; too low can learn slowly. |
| LoRA rank `r` | 16 | Size of the trainable adapter matrices. Higher rank adds capacity and memory use. |
| LoRA alpha | 32 | Scales the adapter's change to the base model. |
| LoRA dropout | 0.05 | Randomly omits some adapter signals during training to reduce memorization. |
| Sequence length | 1,024 tokens | Maximum combined prompt and answer size. Longer records are excluded before training. |
| Precision | NF4 base, FP16 compute | Four-bit storage for fixed weights; 16-bit arithmetic on a T4 GPU. |
| Seed | 42 | Repeats dataset order and random initialization as closely as the libraries allow. |

The trainer computes loss on the **SQL completion** only, so it is rewarded for
predicting the answer rather than memorizing the schema text. It checks dev
loss at steps 100 and 200. A lower dev loss does not prove better SQL; the
next phase must execute generated SQL on untouched questions.

Implementation follows the official [TRL SFTTrainer](https://huggingface.co/docs/trl/en/sft_trainer),
[PEFT LoRA](https://huggingface.co/docs/peft/package_reference/lora), and
[Transformers bitsandbytes](https://huggingface.co/docs/transformers/quantization/bitsandbytes)
documentation. The run manifest records exact installed package versions,
GPU, source hashes, sample IDs hash, model revision, and settings. The Colab
GPU is an external service, so this repository cannot claim a completed
training run until its result is downloaded and inspected.
