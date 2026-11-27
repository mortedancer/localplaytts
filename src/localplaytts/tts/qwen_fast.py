"""Speed-ups for qwen-tts 0.1.x on a single consumer GPU.

1. attention_kwargs(): flash_attention_2 when the flash_attn package imports
   and matches the running torch, otherwise sdpa.
2. enable_fast_code_predictor(): qwen-tts samples the 15 residual codebooks of
   every 12 Hz frame with a nested ``GenerationMixin.generate`` call on the
   5-layer code predictor. That is ~180 HF ``generate`` steps per second of
   audio, dominated by Python/HF overhead (logits processors, stopping
   criteria, cache bookkeeping) rather than GPU work. The replacement runs the
   same forward passes in a plain loop with the same sampling (temperature ->
   top-k -> top-p -> multinomial), so the output distribution is unchanged.
"""
from __future__ import annotations

import types
from typing import Any, Dict, Optional


def flash_attn_usable() -> bool:
    try:
        import torch  # type: ignore

        if not torch.cuda.is_available():
            return False
        import flash_attn  # type: ignore  # noqa: F401
        from flash_attn import flash_attn_func  # type: ignore  # noqa: F401

        return True
    except Exception:
        return False


def attention_kwargs(preferred: str = "auto") -> Dict[str, Any]:
    pref = (preferred or "auto").strip().lower()
    if pref in {"eager", "sdpa"}:
        return {"attn_implementation": pref}
    if pref in {"auto", "flash_attention_2", "flash"} and flash_attn_usable():
        return {"attn_implementation": "flash_attention_2"}
    return {"attn_implementation": "sdpa"}


def _sample(logits, do_sample: bool, temperature: Optional[float], top_k: Optional[int], top_p: Optional[float]):
    import torch  # type: ignore

    logits = logits.float()
    if not do_sample:
        return torch.argmax(logits, dim=-1)
    if temperature is not None and temperature > 0 and temperature != 1.0:
        logits = logits / float(temperature)
    if top_k is not None and 0 < int(top_k) < logits.shape[-1]:
        kth = torch.topk(logits, int(top_k), dim=-1).values[..., -1, None]
        logits = logits.masked_fill(logits < kth, float("-inf"))
    if top_p is not None and float(top_p) < 1.0:
        sorted_logits, sorted_idx = torch.sort(logits, descending=False, dim=-1)
        cum = sorted_logits.softmax(dim=-1).cumsum(dim=-1)
        remove = cum <= (1 - float(top_p))
        remove[..., -1:] = False
        mask = remove.scatter(-1, sorted_idx, remove)
        logits = logits.masked_fill(mask, float("-inf"))
    probs = torch.softmax(logits, dim=-1)
    return torch.multinomial(probs, num_samples=1).squeeze(-1)


def _fast_generate(self, inputs_embeds=None, max_new_tokens: int = 15, do_sample=None, top_p=None,
                   top_k=None, temperature=None, **_ignored):
    import torch  # type: ignore
    from transformers.cache_utils import DynamicCache  # type: ignore

    gc = getattr(self, "generation_config", None)

    def pick(val, name, default):
        if val is not None:
            return val
        g = getattr(gc, name, None) if gc is not None else None
        return default if g is None else g

    do_sample = bool(pick(do_sample, "do_sample", True))
    temperature = pick(temperature, "temperature", 1.0)
    top_k = pick(top_k, "top_k", 50)
    top_p = pick(top_p, "top_p", 1.0)

    with torch.inference_mode():
        cache = DynamicCache()
        length = inputs_embeds.shape[1]
        out = self(inputs_embeds=inputs_embeds, past_key_values=cache, use_cache=True,
                   cache_position=torch.arange(length, device=inputs_embeds.device))
        step = out.generation_steps
        tokens = []
        for i in range(int(max_new_tokens)):
            tok = _sample(out.logits[:, -1, :], do_sample, temperature, top_k, top_p)
            tokens.append(tok)
            if i == int(max_new_tokens) - 1:
                break
            pos = torch.arange(length + i, length + i + 1, device=inputs_embeds.device)
            out = self(input_ids=tok[:, None], past_key_values=cache, use_cache=True,
                       generation_steps=step, cache_position=pos)
            step = out.generation_steps
    return types.SimpleNamespace(sequences=torch.stack(tokens, dim=1))


class _GraphedCodePredictor:
    """CUDA-graph replay of the code predictor's fixed-shape 15-step decode.

    Every 12 Hz frame runs the 5-layer code predictor with exactly the same
    shapes: a 2-token prefill and 14 single-token steps. With a StaticCache
    those 15 forwards can be captured once and replayed, which removes nearly
    all per-kernel launch cost. Sampling stays eager (same function as the
    plain loop). Batch size 1 only.
    """

    def __init__(self, cp: Any, example_embeds: Any, n_tokens: int) -> None:
        import torch  # type: ignore
        from transformers.cache_utils import StaticCache  # type: ignore

        self.cp = cp
        self.n = int(n_tokens)
        self.L0 = int(example_embeds.shape[1])
        dev = example_embeds.device
        self.cache = StaticCache(config=cp.config, max_cache_len=self.L0 + self.n)
        self.in_embeds = example_embeds.detach().clone()
        self.in_tok = torch.zeros((example_embeds.shape[0], 1), dtype=torch.long, device=dev)
        self.pos = [torch.arange(self.L0, device=dev)] + [
            torch.arange(self.L0 + i - 1, self.L0 + i, device=dev) for i in range(1, self.n)
        ]
        side = torch.cuda.Stream()
        side.wait_stream(torch.cuda.current_stream())
        with torch.inference_mode(), torch.cuda.stream(side):
            for _ in range(2):
                for i in range(self.n):
                    self._step(i)
        torch.cuda.current_stream().wait_stream(side)
        torch.cuda.synchronize()
        self.graphs = []
        self.outs = []
        pool = None
        with torch.inference_mode():
            for i in range(self.n):
                g = torch.cuda.CUDAGraph()
                with torch.cuda.graph(g, pool=pool):
                    out = self._step(i)
                pool = g.pool()
                self.graphs.append(g)
                self.outs.append(out)
        torch.cuda.synchronize()

    def _step(self, i: int):
        if i == 0:
            o = self.cp(inputs_embeds=self.in_embeds, past_key_values=self.cache, use_cache=True,
                        cache_position=self.pos[0])
        else:
            o = self.cp(input_ids=self.in_tok, past_key_values=self.cache, use_cache=True,
                        generation_steps=i, cache_position=self.pos[i])
        return o.logits[:, -1, :]

    def run(self, inputs_embeds: Any, do_sample, temperature, top_k, top_p):
        import torch  # type: ignore

        self.in_embeds.copy_(inputs_embeds)
        tokens = []
        for i in range(self.n):
            self.graphs[i].replay()
            tok = _sample(self.outs[i], do_sample, temperature, top_k, top_p)
            tokens.append(tok)
            if i + 1 < self.n:
                self.in_tok.copy_(tok.view(-1, 1))
        return torch.stack(tokens, dim=1)


def _graphed_generate(self, inputs_embeds=None, max_new_tokens: int = 15, do_sample=None, top_p=None,
                      top_k=None, temperature=None, **kw):
    import torch  # type: ignore

    runner = getattr(self, "_localplaytts_graph", None)
    shape_ok = (
        inputs_embeds is not None and inputs_embeds.is_cuda and inputs_embeds.shape[0] == 1
        and (runner is None or (runner.L0 == inputs_embeds.shape[1] and runner.n == int(max_new_tokens)
                                and runner.in_embeds.dtype == inputs_embeds.dtype))
    )
    if not shape_ok or getattr(self, "_localplaytts_graph_failed", False):
        return _fast_generate(self, inputs_embeds=inputs_embeds, max_new_tokens=max_new_tokens, do_sample=do_sample,
                              top_p=top_p, top_k=top_k, temperature=temperature, **kw)
    if runner is None:
        try:
            runner = _GraphedCodePredictor(self, inputs_embeds, int(max_new_tokens))
            # Greedy self-check against the plain eager loop on the same input.
            with torch.inference_mode():
                ref = _fast_generate(self, inputs_embeds=inputs_embeds, max_new_tokens=max_new_tokens,
                                     do_sample=False).sequences
                got = runner.run(inputs_embeds, False, None, None, None)
            same = int((ref == got).sum().item())
            self._localplaytts_graph_check = "%d/%d greedy tokens match eager" % (same, ref.numel())
            if same < ref.numel() - 2:
                raise RuntimeError("graph output differs from eager: " + self._localplaytts_graph_check)
            self._localplaytts_graph = runner
        except Exception as exc:  # capture failed: stay on the plain loop
            self._localplaytts_graph_failed = True
            self._localplaytts_graph_error = "%s: %s" % (type(exc).__name__, exc)
            return _fast_generate(self, inputs_embeds=inputs_embeds, max_new_tokens=max_new_tokens,
                                  do_sample=do_sample, top_p=top_p, top_k=top_k, temperature=temperature, **kw)
    gc = getattr(self, "generation_config", None)

    def pick(val, name, default):
        if val is not None:
            return val
        g = getattr(gc, name, None) if gc is not None else None
        return default if g is None else g

    with torch.inference_mode():
        seq = runner.run(inputs_embeds, bool(pick(do_sample, "do_sample", True)), pick(temperature, "temperature", 1.0),
                         pick(top_k, "top_k", 50), pick(top_p, "top_p", 1.0))
    return types.SimpleNamespace(sequences=seq)


def enable_fast_code_predictor(wrapper: Any, cuda_graphs: bool = True) -> bool:
    """Patch the code predictor of a loaded Qwen3TTSModel. Returns True if patched."""
    root = getattr(wrapper, "model", wrapper)
    talker = getattr(root, "talker", None)
    cp = getattr(talker, "code_predictor", None) if talker is not None else None
    if cp is None or not hasattr(cp, "generate"):
        return False
    if getattr(cp, "_localplaytts_fast", False):
        return True
    cp._localplaytts_orig_generate = cp.generate
    fn = _graphed_generate if cuda_graphs else _fast_generate
    cp.generate = types.MethodType(fn, cp)
    cp._localplaytts_fast = True
    return True


def disable_fast_code_predictor(wrapper: Any) -> None:
    root = getattr(wrapper, "model", wrapper)
    cp = getattr(getattr(root, "talker", None), "code_predictor", None)
    if cp is not None and getattr(cp, "_localplaytts_fast", False):
        cp.generate = cp._localplaytts_orig_generate
        cp._localplaytts_fast = False
        cp._localplaytts_graph = None
        cp._localplaytts_graph_failed = False


# --------------------------------------------------------------------------
# Talker (28-layer) decode with a StaticCache + one CUDA graph.
#
# HF generate keeps driving the loop (sampling, repetition penalty, stopping)
# and keeps its own DynamicCache; only the transformer body for single-token
# decode steps is replaced. After the eager prefill, its KV is copied into a
# fixed-size StaticCache, every decode step is one graph replay, and if the
# static cache would overflow the KV is copied back and decoding continues
# eagerly. Batch size 1 only; anything else goes through the stock forward.
# --------------------------------------------------------------------------

TALKER_GRAPH_MAX_LEN = 4096


class _TalkerGraphState:
    def __init__(self, model: Any, max_len: int) -> None:
        self.model = model
        self.max_len = int(max_len)
        self.cache = None
        self.graph = None
        self.emb = None
        self.pos = None
        self.cpos = None
        self.out = None
        self.dyn = None  # the HF DynamicCache of the request being served
        self.seeded_len = 0
        self.cur = 0
        self.failed = None
        self.replays = 0
        self.use_graph = True  # False: same StaticCache path, eager (for A/B debugging)

    def _alloc(self, emb: Any) -> None:
        import torch  # type: ignore
        from transformers.cache_utils import StaticCache  # type: ignore

        dev = emb.device
        self.cache = StaticCache(config=self.model.config, max_cache_len=self.max_len)
        self.emb = torch.zeros_like(emb)
        self.pos = torch.zeros((3, 1, 1), dtype=torch.long, device=dev)
        self.cpos = torch.full((1,), self.max_len - 1, dtype=torch.long, device=dev)
        self.pos.fill_(self.max_len - 1)
        # Lazy StaticCache layers are created on the first update: run once.
        self._fwd()
        torch.cuda.synchronize()

    def _fwd(self):
        return self.model._localplaytts_orig_forward(
            inputs_embeds=self.emb, position_ids=self.pos, past_key_values=self.cache,
            use_cache=True, cache_position=self.cpos,
        ).last_hidden_state

    def _capture(self) -> None:
        import torch  # type: ignore

        side = torch.cuda.Stream()
        side.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(side):
            for _ in range(2):
                self._fwd()
        torch.cuda.current_stream().wait_stream(side)
        torch.cuda.synchronize()
        g = torch.cuda.CUDAGraph()
        with torch.cuda.graph(g):
            self.out = self._fwd()
        self.graph = g
        torch.cuda.synchronize()

    def seed(self, dyn: Any) -> None:
        length = int(dyn.get_seq_length())
        for li, layer in enumerate(dyn.layers):
            dst = self.cache.layers[li]
            dst.keys[:, :, :length].copy_(layer.keys)
            dst.values[:, :, :length].copy_(layer.values)
        self.dyn = dyn
        self.seeded_len = length
        self.cur = length

    def spill_back(self) -> None:
        """Copy graph-written KV back into the HF cache so eager decode can continue."""
        if self.dyn is None or self.cur <= self.seeded_len:
            self.dyn = None
            return
        a, b = self.seeded_len, self.cur
        for li in range(len(self.dyn.layers)):
            src = self.cache.layers[li]
            self.dyn.update(src.keys[:, :, a:b].clone(), src.values[:, :, a:b].clone(), li)
        self.dyn = None


def _talker_forward(self, input_ids=None, attention_mask=None, position_ids=None, past_key_values=None,
                    inputs_embeds=None, use_cache=None, output_attentions=None, output_hidden_states=None,
                    cache_position=None, **kw):
    from transformers.modeling_outputs import BaseModelOutputWithPast  # type: ignore

    st: _TalkerGraphState = self._localplaytts_graph_state
    orig = self._localplaytts_orig_forward
    eager = dict(input_ids=input_ids, attention_mask=attention_mask, position_ids=position_ids,
                 past_key_values=past_key_values, inputs_embeds=inputs_embeds, use_cache=use_cache,
                 output_attentions=output_attentions, output_hidden_states=output_hidden_states,
                 cache_position=cache_position, **kw)
    ok = (
        st.failed is None and inputs_embeds is not None and inputs_embeds.is_cuda
        and inputs_embeds.shape[0] == 1 and inputs_embeds.shape[1] == 1 and use_cache
        and past_key_values is not None and hasattr(past_key_values, "layers")
        and not output_attentions and not kw
        and position_ids is not None and position_ids.ndim == 3 and position_ids.shape[0] == 3
    )
    if not ok:
        if st.dyn is not None and st.dyn is past_key_values:
            st.spill_back()
        return orig(**eager)
    try:
        if st.dyn is not past_key_values:
            if st.dyn is not None:
                st.spill_back()
            if int(past_key_values.get_seq_length()) + 2 > st.max_len:
                return orig(**eager)
            if st.cache is None:
                st._alloc(inputs_embeds)
            st.seed(past_key_values)
        if st.cur + 1 > st.max_len:
            st.spill_back()
            return orig(**eager)
        st.emb.copy_(inputs_embeds)
        st.pos.copy_(position_ids)
        st.cpos.copy_(cache_position.view(-1)[:1])
        if not st.use_graph:
            hidden = st._fwd().clone()
        else:
            if st.graph is None:
                st._capture()
            st.graph.replay()
            hidden = st.out.clone()
        st.cur += 1
        st.replays += 1
    except Exception as exc:  # disable the graph and finish this request eagerly
        st.failed = "%s: %s" % (type(exc).__name__, exc)
        try:
            st.spill_back()
        except Exception:
            st.dyn = None
        return orig(**eager)
    return BaseModelOutputWithPast(
        last_hidden_state=hidden,
        past_key_values=past_key_values,
        hidden_states=(hidden,) if output_hidden_states else None,
        attentions=None,
    )


def enable_talker_graph(wrapper: Any, max_len: int = TALKER_GRAPH_MAX_LEN) -> bool:
    root = getattr(wrapper, "model", wrapper)
    talker = getattr(root, "talker", None)
    body = getattr(talker, "model", None) if talker is not None else None
    if body is None:
        return False
    if getattr(body, "_localplaytts_graph_state", None) is not None:
        return True
    body._localplaytts_orig_forward = body.forward
    body._localplaytts_graph_state = _TalkerGraphState(body, max_len)
    body.forward = types.MethodType(_talker_forward, body)
    return True


def disable_talker_graph(wrapper: Any) -> None:
    root = getattr(wrapper, "model", wrapper)
    body = getattr(getattr(root, "talker", None), "model", None)
    if body is not None and getattr(body, "_localplaytts_graph_state", None) is not None:
        body.forward = body._localplaytts_orig_forward
        body._localplaytts_graph_state = None


def talker_graph_info(wrapper: Any) -> str:
    root = getattr(wrapper, "model", wrapper)
    body = getattr(getattr(root, "talker", None), "model", None)
    st = getattr(body, "_localplaytts_graph_state", None) if body is not None else None
    if st is None:
        return "off"
    if st.failed:
        return "FAILED " + st.failed
    return "on (%d replays)" % st.replays
