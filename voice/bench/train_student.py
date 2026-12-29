"""Local sequence distillation from accepted teacher transcripts into Whisper Small."""
import argparse
import json
import math
from pathlib import Path
import shutil
import subprocess
import time

import numpy as np
from safetensors.torch import save_file
from tokenizers import Tokenizer
import torch
from torch import nn
from torch.nn import functional as F
from transformers import WhisperForConditionalGeneration


class LowRank(nn.Module):
    def __init__(self, layer, rank=8):
        super().__init__()
        self.base = layer
        self.down = nn.Linear(layer.in_features, rank, bias=False, device=layer.weight.device)
        self.up = nn.Linear(rank, layer.out_features, bias=False, device=layer.weight.device)
        nn.init.zeros_(self.up.weight)

    def forward(self, x):
        return self.base(x) + (2 * self.up(self.down(x.float()))).to(x.dtype)

    @torch.no_grad()
    def merge(self):
        delta = 2 * self.up.weight @ self.down.weight
        self.base.weight.copy_(self.base.weight.float() + delta)
        return self.base


def temperature():
    def read():
        return int(subprocess.check_output([
            "nvidia-smi", "-i", "0", "--query-gpu=temperature.gpu",
            "--format=csv,noheader,nounits"], timeout=5))

    if read() >= 81:
        for _ in range(60):
            time.sleep(2)
            if read() <= 70:
                return
        raise RuntimeError("GPU did not cool down")


def targets(base, rows):
    tok = Tokenizer.from_file(str(base / "tokenizer.json"))
    sequences = []
    for row in rows:
        prefix = [tok.token_to_id(f"<|{x}|>") for x in
                  ("startoftranscript", row["language"], "transcribe", "notimestamps")]
        text = tok.encode(" " + row["teacher"].strip(), add_special_tokens=False).ids
        if not text or len(text) > 440 or any(t >= tok.token_to_id("<|endoftext|>") for t in text):
            raise ValueError("invalid teacher output")
        sequences.append(prefix + text + [tok.token_to_id("<|endoftext|>")])
    batch = nn.utils.rnn.pad_sequence([torch.tensor(s) for s in sequences],
                                     batch_first=True, padding_value=-100)
    words = batch[:, 1:].clone()
    # At inference the worker supplies all four prefix tokens for generation.
    words[:, :3] = -100
    return batch[:, :-1].clamp_min(0).cuda(), words.cuda()


def train(base, labels, out, epochs):
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError("expected a CUDA device with bfloat16 support")
    torch.manual_seed(42)
    torch.set_num_threads(1)
    rows = json.loads((labels / "accepted.json").read_text(encoding="utf8"))
    if not rows or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("expected distinct labelled training examples")
    inputs, words = targets(base, rows)
    model = WhisperForConditionalGeneration.from_pretrained(
        base, local_files_only=True, use_safetensors=True, torch_dtype=torch.bfloat16,
        attn_implementation="sdpa").cuda().eval()
    model.requires_grad_(False)
    decoder = model.model.decoder
    layers = []
    for block in decoder.layers:
        for attn in (block.self_attn, block.encoder_attn):
            for name in ("q_proj", "v_proj"):
                setattr(attn, name, LowRank(getattr(attn, name)))
                layers.append((attn, name))
    params = [p for p in decoder.parameters() if p.requires_grad]
    print("Rows", len(rows), "trainable", sum(p.numel() for p in params), flush=True)
    # Each audio input is fixed. Compute the frozen encoder once and keep its
    # outputs in host memory for all epochs. Never read dev or test here.
    encoded = []
    with torch.no_grad():
        for i in range(0, len(rows), 8):
            temperature()
            features = np.stack([np.load(labels / f"{r['id']}.npy", allow_pickle=False)
                                 for r in rows[i:i+8]])
            x = torch.tensor(features, device="cuda", dtype=torch.bfloat16)
            encoded.extend(model.model.encoder(x).last_hidden_state.cpu().unbind())
    print("Frozen encoder ready", flush=True)
    opt = torch.optim.AdamW(params, lr=0.0005, weight_decay=0.01)
    steps = math.ceil(len(rows) / 8) * epochs
    step = 0
    losses = []
    for epoch in range(epochs):
        total, count = 0., 0
        for idx in torch.randperm(len(rows)).split(8):
            if step % 5 == 0:
                temperature()
            opt.param_groups[0]["lr"] = 0.0005 * min(1, (step + 1)/5) * (1 - 0.85*step/steps)
            step += 1
            states = torch.stack([encoded[j] for j in idx.tolist()]).cuda()
            ids, y = inputs[idx], words[idx]
            opt.zero_grad(set_to_none=True)
            hidden = decoder(input_ids=ids, encoder_hidden_states=states,
                             use_cache=False).last_hidden_state
            valid = y != -100
            loss = F.cross_entropy(model.proj_out(hidden[valid]).float(), y[valid])
            loss.backward()
            nn.utils.clip_grad_norm_(params, 1., error_if_nonfinite=True)
            opt.step()
            total += loss.item() * valid.sum().item()
            count += valid.sum().item()
        losses.append(round(total/count, 5))
        print("Epoch", epoch+1, "training loss", losses[-1], flush=True)
    out.mkdir(parents=True, exist_ok=False)
    save_file({k: v.detach().cpu() for k, v in decoder.named_parameters() if v.requires_grad},
              out / "adapter.safetensors", metadata={"rank":"8", "alpha":"16", "base":base.name})
    (out / "run.json").write_text(json.dumps({"rows": len(rows), "seed": 42,
        "epochs": epochs, "loss": losses, "trainable": sum(p.numel() for p in params),
        "peak_cuda_allocated": torch.cuda.max_memory_allocated()}, indent=2), encoding="utf8")
    for attn, name in layers:
        setattr(attn, name, getattr(attn, name).merge())
    merged = out / "merged"
    model.half().save_pretrained(merged, safe_serialization=True)
    for source in base.iterdir():
        if source.suffix in (".json", ".txt") and source.name != "config.json":
            shutil.copyfile(source, merged / source.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "labels", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--epochs", type=int, choices=range(1, 11), default=4)
    args = parser.parse_args()
    train(args.base, args.labels, args.out, args.epochs)
