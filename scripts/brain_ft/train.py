"""Fine-tune the brain (Qwen3.6-35B-A3B, MLX 4-bit) with LoRA on this Mac: `mlx_lm lora` plus one memory fix.

Run with the OpenJarvis venv (its mlx_lm knows this model):
    ~/Projects/OpenJarvis/.venv/bin/python scripts/brain_ft/train.py --config scripts/brain_ft/lora.yaml

Why the fix: 30 of the model's 40 layers are linear attention (Gated DeltaNet). For training, mlx_lm runs them as
a Python loop over time steps and autograd keeps every step's 32x128x128 float32 state and its intermediates,
about 20 GB per layer for a 2,048-token example: out of memory on 48 GB even with gradient checkpointing. Here
the loop runs in blocks of 64 steps under mx.checkpoint, so only the state between blocks is kept and each block
is recomputed in the backward pass. Same maths, a fraction of the memory, roughly the same speed.
"""
from __future__ import annotations

import sys

import mlx.core as mx
from mlx_lm.models import gated_delta as gd

BLOCK = 64


def _run_block(q, k, v, g, beta, state):
    ys = []
    for t in range(q.shape[1]):
        y, state = gd._gated_delta_step_ops(q[:, t], k[:, t], v[:, t], g[:, t], beta[:, t], state, None)
        ys.append(y)
    return mx.stack(ys, axis=1), state


_run_block_ckpt = mx.checkpoint(_run_block)
_orig_ops = gd.gated_delta_ops


def gated_delta_ops_blocked(q, k, v, g, beta, state=None, mask=None):
    if mask is not None or q.shape[1] <= BLOCK:
        return _orig_ops(q, k, v, g, beta, state, mask)
    B, T, Hk, Dk = q.shape
    Hv, Dv = v.shape[-2:]
    if state is None:
        state = mx.zeros((B, Hv, Dv, Dk), dtype=mx.float32)
    if (r := Hv // Hk) > 1:
        q = mx.repeat(q, r, -2)
        k = mx.repeat(k, r, -2)
    ys = []
    for s in range(0, T, BLOCK):
        e = s + BLOCK
        y, state = _run_block_ckpt(q[:, s:e], k[:, s:e], v[:, s:e], g[:, s:e], beta[:, s:e], state)
        ys.append(y)
    return mx.concatenate(ys, axis=1), state


gd.gated_delta_ops = gated_delta_ops_blocked
mx.set_cache_limit(2 << 30)    # don't hoard freed buffers: peak use is ~35 GB of the ~37 GB Metal allows

if __name__ == "__main__":
    from mlx_lm import lora

    sys.argv[0] = "mlx_lm.lora"
    lora.main()
