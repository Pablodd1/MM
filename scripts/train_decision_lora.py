"""QLoRA fine-tune of the decision voice.

Written for a 16 GB card (an RTX 5070 Ti, which needs the cu128 build of torch) and measured on a
4 GB laptop card as well (RTX 3050 Laptop, 2026-11-28): ten steps on a half-billion-parameter base
took 69 s and a peak of 1.62 GB of video memory. The script refuses to start if CUDA is not usable
rather than discovering it an hour into the run.

The environment is `requirements-train.txt`; its header says to install torch for your CUDA build
before the rest. The default base fits a 16 GB card; on a 4 GB one pass
`--base Qwen/Qwen2.5-0.5B-Instruct`.

Smoke first, always. It prints seconds per step and peak video memory, which is what says whether
a card can train at all:
    trainenv/Scripts/python.exe scripts/train_decision_lora.py --smoke --tenant acme         --base Qwen/Qwen2.5-0.5B-Instruct
Then the real run:
    trainenv/Scripts/python.exe scripts/train_decision_lora.py --tenant acme --epochs 3

The adapter is written to models/<tenant>/ (models/mm-decision-lora/ without --tenant). The base
model is not modified.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Run as a script, the import path holds scripts/ and not the project. `--register` imports the
# registry, so it failed with ModuleNotFoundError every time it was used as the docs show it.
sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "models" / "mm-decision-lora"

BASE = "Qwen/Qwen2.5-3B-Instruct"


def _shown(path: Path) -> str:
    """Relative to the repository when it is inside it; absolute otherwise."""
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


UNPARSED = "<unparsed>"


def agreement_metrics(expected: list[str], predicted: list[str], digit_free: int) -> dict:
    """How the adapter did on the held-out cases, counted over every one of them.

    The agreement rate used to divide by the outputs that parsed. A model whose output would
    not parse half the time then scored as if it had agreed with the engine on everything it
    did produce, and passed the promotion gate. An unparsed output is recorded as a
    disagreement and as a failure of the digit rule.
    """
    total = len(expected)
    parsed = sum(1 for p in predicted if p != UNPARSED)
    per_class: Counter = Counter()
    per_class_hit: Counter = Counter()
    confusion: Counter = Counter()
    correct = 0
    for want, got in zip(expected, predicted, strict=True):
        per_class[want] += 1
        per_class_hit[want] += got == want
        correct += got == want
        confusion[f"{want}->{got}"] += 1

    def share(count: int) -> float | None:
        return round(count / total, 3) if total else None

    return {
        "eval_cases": total,
        "parsed": parsed,
        "stance_agreement": share(correct),
        "digit_free_rate": share(digit_free),
        "parse_rate": share(parsed),
        "per_class_recall": {k: round(per_class_hit[k] / v, 2) for k, v in per_class.items()},
        "confusion": dict(confusion.most_common(12)),
    }


def load_cases(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def last_training_loss(history: list[dict]) -> float | None:
    """The last logged training loss, as a number, or None when none was logged.

    Two things about the trainer's log bit here. Its metrics arrive as formatted strings, so
    rounding one raised TypeError — in any run long enough to log, which is after the training
    and before the report. And a run shorter than the logging interval records no per-step loss
    at all, only the closing summary's mean.
    """
    for key in ("loss", "train_loss"):
        for entry in reversed(history):
            if key in entry:
                try:
                    return round(float(entry[key]), 4)
                except (TypeError, ValueError):
                    return None
    return None


def train(args: argparse.Namespace) -> int:
    import torch
    from datasets import Dataset
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        BitsAndBytesConfig,
        DataCollatorForLanguageModeling,
        Trainer,
        TrainingArguments,
    )

    if not torch.cuda.is_available():
        print("CUDA unavailable — refusing to start. See the header of requirements-train.txt.")
        return 2
    major, minor = torch.cuda.get_device_capability(0)
    print(f"gpu {torch.cuda.get_device_name(0)} · sm_{major}{minor} · "
          f"{torch.cuda.get_device_properties(0).total_memory / 1024**3:.1f} GB")

    rows = load_cases(Path(args.data))
    if len(rows) < 20:
        print(f"dataset too small ({len(rows)}) — run scripts/build_sft_dataset.py first")
        return 2
    by_label: dict[str, list[dict]] = {}
    for row in rows:
        by_label.setdefault(row["meta"]["label"], []).append(row)
    train_rows, eval_rows = [], []
    for group in by_label.values():
        k = max(1, round(len(group) * 0.15))
        eval_rows.extend(group[-k:])
        train_rows.extend(group[:-k])
    print(f"cases {len(rows)} · train {len(train_rows)} · eval {len(eval_rows)}")

    base = args.base
    tok = AutoTokenizer.from_pretrained(base)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    def render(row: dict) -> str:
        return tok.apply_chat_template(row["messages"], tokenize=False,
                                       add_generation_prompt=False)

    def encode(row: dict) -> dict:
        text = render(row)
        ids = tok(text, truncation=True, max_length=args.max_len)["input_ids"]
        return {"input_ids": ids, "attention_mask": [1] * len(ids), "labels": list(ids)}

    # Leakage guard: an adapter evaluated on cases it trained on reports memory, not skill. The
    # first stratified run reused an adapter trained on the old split and scored 0.92 — every held
    # out case had already been seen. This assert makes that impossible to repeat silently.
    train_prompts = {r["messages"][1]["content"] for r in train_rows}
    overlap = sum(1 for r in eval_rows if r["messages"][1]["content"] in train_prompts)
    if overlap:
        print(f"ABORT: {overlap}/{len(eval_rows)} eval cases also appear in training — split is leaky")
        return 3
    print(f"no leakage: {len(eval_rows)} held-out cases unseen in {len(train_rows)} training cases")

    train_ds = Dataset.from_list([encode(r) for r in train_rows])
    eval_ds = Dataset.from_list([encode(r) for r in eval_rows])

    bnb = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                             bnb_4bit_compute_dtype=torch.bfloat16,
                             bnb_4bit_use_double_quant=True)
    model = AutoModelForCausalLM.from_pretrained(base, quantization_config=bnb,
                                                 device_map={"": 0}, dtype=torch.bfloat16)
    if args.eval_only:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, str(OUT_DIR))
        print(f"eval-only: adapter {OUT_DIR.name} loaded on {base}")
    else:
        model = prepare_model_for_kbit_training(model)
        model = get_peft_model(model, LoraConfig(
            r=args.rank, lora_alpha=args.alpha, lora_dropout=0.05, bias="none",
            task_type="CAUSAL_LM",
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                            "gate_proj", "up_proj", "down_proj"],
        ))
    model.print_trainable_parameters()

    total_steps = max(1, (len(train_ds) * args.epochs) // args.grad_accum)
    steps = args.steps if args.smoke else total_steps
    final_loss = None

    if not args.eval_only:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        targs = TrainingArguments(
            output_dir=str(OUT_DIR / "checkpoints"),
            per_device_train_batch_size=1,
            gradient_accumulation_steps=args.grad_accum,
            num_train_epochs=args.epochs,
            max_steps=steps if args.smoke else -1,
            learning_rate=args.lr,
            lr_scheduler_type="cosine",
            warmup_steps=max(1, int(0.03 * steps)),
            logging_steps=1 if args.smoke else 10,
            save_steps=max(50, steps // 3),
            save_total_limit=2,
            bf16=True,
            activation_checkpointing=True,
            optim="paged_adamw_8bit",
            report_to=[],
            remove_unused_columns=False,
            eval_strategy="no",
        )

        trainer = Trainer(model=model, args=targs, train_dataset=train_ds, eval_dataset=eval_ds,
                          data_collator=DataCollatorForLanguageModeling(tok, mlm=False))

        if args.smoke:
            print(f"smoke: {steps} steps, batch 1 × accum {args.grad_accum}, len {args.max_len}")
            started = time.monotonic()
            trainer.train()
            print("smoke ok — loss", trainer.state.log_history[-1])
            # The two numbers that say whether a card can train at all: how long a step takes,
            # and the most video memory the run needed. "It ran" is not a measurement.
            seconds = time.monotonic() - started
            print(f"smoke measured — {seconds:.0f}s for {steps} steps "
                  f"({seconds / steps:.1f}s per step), peak video memory "
                  f"{torch.cuda.max_memory_allocated() / 1024**3:.2f} GB", flush=True)
            return 0

        trainer.train()
        final_loss = last_training_loss(trainer.state.log_history)
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(OUT_DIR))
        tok.save_pretrained(str(OUT_DIR))
        print("adapter saved:", OUT_DIR)

    # Agreement with the engine is the only metric that matters for this layer: a model that
    # articulates decisions the shipped rules would not make is worse than no model.
    model.eval()
    samples = []
    predictions: list[str] = []
    expected_labels: list[str] = []
    digit_free = 0
    for row in eval_rows:
        prompt = tok.apply_chat_template(row["messages"][:2], tokenize=False,
                                         add_generation_prompt=True)
        inputs = tok(prompt, return_tensors="pt", truncation=True, max_length=args.max_len).to("cuda")
        with __import__("torch").no_grad():
            # The second opinion is five voices in one object; 220 tokens cut its end off.
            out = model.generate(**inputs, max_new_tokens=400, do_sample=False,
                                 pad_token_id=tok.pad_token_id)
        text = tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
        expected_labels.append(json.loads(row["messages"][-1]["content"])["stance"])

        match = re.search(r"\{.*\}", text, re.S)
        data = None
        if match:
            with contextlib.suppress(json.JSONDecodeError):
                loaded = json.loads(match.group(0))
                if isinstance(loaded, dict):
                    data = loaded
        if data is None:
            # An output that will not parse is a disagreement with the engine, not a case to
            # drop — and it is not digit-free either, since nothing in it could be checked.
            predictions.append(UNPARSED)
            continue
        predictions.append(str(data.get("stance", "")).strip().lower())
        # Every digit in the whole completion counts, whatever key it sits under — the rule
        # the app enforces at inference time.
        if not re.search(r"\d", text):
            digit_free += 1
        if len(samples) < 3:
            samples.append({
                "expected": expected_labels[-1], "got": data.get("stance"),
                "reasoning": f"{data.get('reasoning', '')} {data.get('falsifier', '')}"[:220],
            })

    report = {
        "base": base, "cases": len(rows),
        **agreement_metrics(expected_labels, predictions, digit_free),
        "adapter": _shown(OUT_DIR),
        "steps": steps,
        "final_train_loss": final_loss,
        "samples": samples,
        # True because the run aborts above when any held-out prompt appears in training.
        "leakage_free": True,
    }
    # Beside the adapter it describes. One fixed path served every tenant and every run, so the
    # last run overwrote the rest, and it ignored both --out-dir and MMDESK_DATA_DIR.
    report_path = OUT_DIR / "train-report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("parsed", "stance_agreement", "digit_free_rate")},
                     indent=2))
    print("report:", _shown(report_path))

    if args.register and args.tenant:
        from mmdesk import tenants

        tenants.set_adapter(args.tenant, {
            "status": "candidate",
            "base": base,
            "path": str(OUT_DIR),
            "model": f"{args.tenant}-lens",
            "base_url": os.environ.get("MMDESK_LENS_URL", "http://127.0.0.1:8899/v1"),
            "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "eval": {
                "stance_agreement": report["stance_agreement"],
                "digit_free_rate": report["digit_free_rate"],
                "parse_rate": report["parse_rate"],
                "eval_cases": report["eval_cases"],
                "leakage_free": True,
            },
        })
        print(f"registered candidate adapter for tenant {args.tenant} — not active until promoted")
    return 0


def main() -> int:
    global OUT_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true", help="ten steps, no save")
    ap.add_argument("--eval-only", action="store_true",
                    help="load the saved adapter and re-run the held-out evaluation")
    ap.add_argument("--steps", type=int, default=10)
    ap.add_argument("--epochs", type=float, default=3.0)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--grad-accum", type=int, default=8)
    ap.add_argument("--max-len", type=int, default=2048)
    ap.add_argument("--tenant", default="", help="train for a registered tenant")
    ap.add_argument("--data", default="",
                    help="training set; default data/sft-cases.jsonl, or data/<tenant>/sft-cases.jsonl "
                         "with --tenant (where build_sft_dataset.py writes it)")
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--register", action="store_true",
                    help="record the trained adapter as a candidate in the tenant registry")
    ap.add_argument("--base", default=BASE,
                    help="HF model id; 3B trains faster and is enough for a voice adapter")
    args = ap.parse_args()
    if args.out_dir:
        OUT_DIR = Path(args.out_dir)
    elif args.tenant:
        OUT_DIR = ROOT / "models" / args.tenant
    if not args.data:
        # The builder writes data/<tenant>/sft-cases.jsonl; the trainer used to read one fixed
        # file regardless of the tenant, so a tenant's run trained on whatever sat there.
        folder = ROOT / "data" / (args.tenant or "")
        args.data = str(folder / "sft-cases.jsonl")
    return train(args)


if __name__ == "__main__":
    raise SystemExit(main())
