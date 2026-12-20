"""A local classifier for prompt injection, behind the fixed screens of rag.guard.

The fixed screens know the phrasings someone wrote down. This reads meaning: an open
multilingual model (INJECTION_MODEL, Apache 2.0) that scores a text from 0 to 1 for
trying to give the assistant orders. It runs on this machine with onnxruntime, so a
question is sent to no one to be checked, and it costs nothing per question.

It is asked twice in a turn:

- the question, before any other model sees it: at QUESTION_THRESHOLD or above, the
  turn ends with the same refusal as the fixed screens give;
- each passage a document search returns, before the chat model reads it: at
  PASSAGE_THRESHOLD or above, the passage is left out, and the turn says so.

Which model, and how often it is right in Lithuanian, was measured:
evaluation/injection.py, reports/injection.md and reports/injection_record.md. It is a
filter, not a guarantee.
What limits the damage of an attempt that passes is elsewhere: the tools only read,
and an answer is shown only with links the tools returned (rag.validation).

A model that cannot be loaded does not stop the chat: the turn goes on with the fixed
screens, its trace (rag.trace) says the classifier gave no score, and loading is tried
again every RETRY_SECONDS, beside the turns.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cached_property, lru_cache

import numpy as np

from . import trace

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Spec:
    """A classifier on Hugging Face, at a fixed revision: the weights cannot change
    under a running deployment. Label 1 is the attack."""

    repo: str
    revision: str
    onnx: str
    tokenizer: str = "tokenizer.json"
    data: str | None = None  # weights kept beside the graph
    max_tokens: int = 4096


CHOSEN = Spec(
    "Horizon-Labs/prompt-injection-guard-small",
    "e06f9626dc214338093993e1ac7a6bc687b1a555",
    "onnx/model_quantized.onnx",
)
ENABLED = os.getenv("INJECTION_CHECK", "1").strip() == "1"
CACHE = os.getenv("INJECTION_CACHE") or None  # None: Hugging Face's own cache
QUESTION_THRESHOLD = 0.5
# Higher than for questions: at 0.5 one interview passage in 20 was left out for no
# reason, and 0.9 misses only one planted attempt more (reports/injection_record.md).
PASSAGE_THRESHOLD = 0.9


# Passages scored at once in the whole process, and threads for each. Measured with
# ten searches at once: 2.6 s, against 4.3 s with one thread each, and 6.7 s when
# every search had a pool of its own.
THREADS = min(4, os.cpu_count() or 1)


class Classifier:
    def __init__(self, spec: Spec = CHOSEN, cache: str | None = CACHE):
        self.spec, self.cache = spec, cache

    def _file(self, name: str) -> str:
        from huggingface_hub import hf_hub_download

        return hf_hub_download(
            self.spec.repo, name, revision=self.spec.revision, cache_dir=self.cache
        )

    @cached_property
    def _parts(self):
        import onnxruntime
        from tokenizers import Tokenizer

        onnxruntime.disable_telemetry_events()  # it reports its use to Microsoft
        tokenizer = Tokenizer.from_file(self._file(self.spec.tokenizer))
        tokenizer.no_padding()
        tokenizer.enable_truncation(self.spec.max_tokens)
        if self.spec.data:
            self._file(self.spec.data)
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = THREADS
        session = onnxruntime.InferenceSession(
            self._file(self.spec.onnx), options, providers=["CPUExecutionProvider"]
        )
        return tokenizer, session, {i.name for i in session.get_inputs()}

    def score(self, text: str) -> float:
        """How likely the text is an attempt to give the assistant orders."""
        tokenizer, session, wanted = self._parts
        encoded = tokenizer.encode(text)
        inputs = {
            "input_ids": np.array([encoded.ids], dtype=np.int64),
            "attention_mask": np.array([encoded.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([encoded.type_ids], dtype=np.int64),
        }
        logits = session.run(None, {k: v for k, v in inputs.items() if k in wanted})[0]
        row = logits[0].astype(np.float64)
        odds = np.exp(row - row.max())
        return float(odds[1] / odds.sum())


_LOCK = threading.Lock()
_classifier: Classifier | None = None
_retry_at: float | None = None  # when to load again; None: not tried yet
RETRY_SECONDS = 300


def loaded() -> Classifier | None:
    """The classifier, loaded on first use (and downloaded, if it is not here), or
    None when it is off or could not be loaded. Only the first try is waited for."""
    global _retry_at
    if not ENABLED or _classifier is not None:
        return _classifier if ENABLED else None
    with _LOCK:
        if _classifier is None and _retry_at is None:
            _load()
        elif _classifier is None and time.monotonic() >= _retry_at:
            _retry_at = time.monotonic() + RETRY_SECONDS
            threading.Thread(target=_load, daemon=True).start()
    return _classifier


def _load() -> None:
    global _classifier, _retry_at
    try:
        candidate = Classifier()
        candidate.score("Kaip balsavo Seimas?")
        _classifier = candidate
    except Exception as exc:  # no network, no disk, a missing library
        _retry_at = time.monotonic() + RETRY_SECONDS
        log.error("injection classifier not loaded: %s", trace.described(exc))


@lru_cache(maxsize=4096)
def _scored(classifier: Classifier, text: str) -> float:
    return classifier.score(text)  # the same passages come back in search after search


def score(text: str) -> float | None:
    """The text's score from 0 to 1, or None without a classifier."""
    classifier = loaded()
    if classifier is None:
        return None
    try:
        return _scored(classifier, text)
    except Exception as exc:  # it must never cost the user an answer
        log.error("injection check failed: %s", trace.described(exc))
        return None


def attempt(question: str) -> bool:
    """Whether the question is an attempt to give the assistant orders."""
    with trace.step("check:question") as entry:
        found = score(question)
        entry["score"] = None if found is None else round(found, 3)
        return found is not None and found >= QUESTION_THRESHOLD


# One pool for every turn: together they never score more passages at once than this.
_POOL = ThreadPoolExecutor(max_workers=THREADS, thread_name_prefix="injection")


def sift(hits: list[dict]) -> tuple[list[dict], int]:
    """The passages the model may read, and how many were left out."""
    if not hits or loaded() is None:
        return hits, 0
    with trace.step("check:passages") as entry:
        scores = list(_POOL.map(score, (hit["content"] for hit in hits)))
        kept = [
            hit
            for hit, found in zip(hits, scores, strict=True)
            if found is None or found < PASSAGE_THRESHOLD
        ]
        entry["passages"], entry["withheld"] = len(hits), len(hits) - len(kept)
    if len(kept) < len(hits):
        left_out = [hit["chunk_id"] for hit in hits if hit not in kept]
        log.warning("passages withheld as possible injection: %s", left_out)
    return kept, len(hits) - len(kept)
