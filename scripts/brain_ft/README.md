# Fine-tuning Sheru's brain on the Mac

The brain is OpenJarvis serving huihui Qwen3.6-35B-A3B (MLX 4-bit, 18 GB). This folder tests it and fine-tunes
it with LoRA on this Mac (48 GB, M5 Pro). Run everything with the OpenJarvis venv, whose `mlx_lm` knows the
model: `P=~/Projects/OpenJarvis/.venv/bin/python`. Stop the brain's model server first (training needs ~35 GB).

| File | What it is |
|---|---|
| `served_request.json` | the exact request `jarvis serve` sends the model (system prompt + 9 tools), captured with a stand-in server; the `## User Profile` text is shortened here because this repo is public, so put your own profile text back to match the scored runs exactly |
| `cases.py`, `cases_hard.py` | the tests: 37 everyday and 34 harder situations, each with a check on the model's next turn |
| `brain_eval.py` | scores a model (plus adapter) on a test set; `--samples 3 --temp 0.7` matches how the server samples |
| `rescore.py` | re-checks saved answers after changing a check (no model needed) |
| `SOUL_v2.md` | a sharper persona: what the brain can't do, honesty about tool results, no made-up addresses |
| `gen_train.py` | builds the training set (v1): exact tool calls, plus the model's own best spoken answers (checked) |
| `gen_v2.py` | v2 = v1 minus the "days till christmas" rows, plus calculator, web search and find-the-address examples |
| `train.py` + `lora.yaml`, `lora_v2.yaml` | `mlx_lm lora` with a memory fix for this model's linear-attention layers |

```bash
$P scripts/brain_ft/brain_eval.py --cases cases_hard --samples 3 --temp 0.7 --soul scripts/brain_ft/SOUL_v2.md
$P scripts/brain_ft/gen_train.py --out data/brain_ft/v1
$P scripts/brain_ft/gen_v2.py --v1 data/brain_ft/v1 --out data/brain_ft/v2
$P scripts/brain_ft/train.py -c scripts/brain_ft/lora_v2.yaml --data data/brain_ft/v2 --adapter-path data/brain_ft/adapter_v2 --iters 778
$P scripts/brain_ft/brain_eval.py --cases cases_hard --samples 3 --temp 0.7 --soul scripts/brain_ft/SOUL_v2.md --adapter data/brain_ft/sheru_brain_v2 --seed 1
```

Notes:
- The system prompt ends with a `## Now` line (today's date and time). OpenJarvis adds it when
  `[sheru] now_in_prompt = true` (fork: `src/openjarvis/sheru/now.py`); the tests and training data use the same
  wording, so they must stay in step.
- Memory: MLX trains this model's Gated DeltaNet layers as a step-by-step loop and keeps every step's state
  (~20 GB per layer at 2,048 tokens). `train.py` runs that loop in checkpointed blocks of 64 steps; values and
  gradients are identical. LoRA on attention + shared expert of the last 8 layers, up to 2,240 tokens: peak
  35.5 GB, ~14 s per example; one pass over the 660 examples takes about 2.6 hours. 16 layers fits too but runs
  ~2x slower; all 40 layers hits Metal's buffer-count limit.
- Test and training data never share names or dates. Some questions share a template ("what's on my calendar
  today" / "...tomorrow") and eight are near-identical ("what time is it", "how many days till christmas"), so
  results are also reported with those eight left out ("clean").

## Results (28 Nov 2026)

Each situation answered 8 times (seeds 0 and 1, temperature 0.7, SOUL_v2 persona, date line on), so the main set
is 296 answers and the hard set 272. The raw answers (`results/`) stay on the Mac and aren't in git.

| | main, all | main, clean | hard, all | hard, clean |
|---|---|---|---|---|
| untrained | 261/296 | 229/264 | 245/272 | 215/240 |
| v1 (660 steps) | 286 | 254 | 253 | 231 |
| **v2, step 650** (`data/brain_ft/sheru_brain_v2`) | **294** | **262** | **260** | **230** |

- v1 fixed the persona problems (claiming a denied draft was saved, emailing for WhatsApp, inventing addresses,
  "next Tuesday" as a date) but stopped using the calculator, said "I can't" to weather and "email X the notes",
  and learned "N days to go" with wrong numbers. v2's added examples fixed all of those.
- v2's remaining regression: "what's the date next monday" opens the calendar on the right date instead of just
  saying it (1/8). Rare misses (1-2 of 8): says "you're free" without checking, misses a 3 PM clash.
- Checkpoints matter less than noise: v1's step 550 scored 7 points above step 660 on one seed and 12 below
  on the other, which is why every comparison uses both.
- Serving: 15 MB adapter, +0.03 GB memory, generation ~92 tok/s vs ~102 without (M5 Pro).
  `mlx_lm.server --model <brain> --adapter-path data/brain_ft/sheru_brain_v2`.
