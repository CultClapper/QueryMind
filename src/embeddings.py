"""Local MiniLM embeddings using an explicitly provisioned CPU ONNX model."""

from __future__ import annotations

from hashlib import file_digest
from pathlib import Path
from typing import Protocol, Sequence


class Embedder(Protocol):
    def encode(self, texts: Sequence[str]) -> list[list[float]]: ...


class MiniLMEmbedder:
    """Encode at most 128 wordpieces per text without network access."""

    def __init__(self, directory: Path) -> None:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        for name, digest in (
            ("tokenizer.json", "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0"),
            ("model_uint8.onnx", "57097fb267dcffb2a9f12fba945201c76ae99b7640ed1c6389cc9e0341c71ee6"),
        ):
            with (directory / name).open("rb") as artifact:
                if file_digest(artifact, "sha256").hexdigest() != digest:
                    raise ValueError("MiniLM artifact failed integrity verification")
        self._np = np
        self._tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self._tokenizer.enable_truncation(max_length=128)
        self._tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(directory / "model_uint8.onnx"), sess_options=options,
            providers=["CPUExecutionProvider"],
        )

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        tokens = self._tokenizer.encode_batch(list(texts))
        ids = self._np.array([entry.ids for entry in tokens], dtype=self._np.int64)
        mask = self._np.array([entry.attention_mask for entry in tokens], dtype=self._np.int64)
        types = self._np.array([entry.type_ids for entry in tokens], dtype=self._np.int64)
        hidden = self._session.run(["last_hidden_state"], {
            "input_ids": ids, "attention_mask": mask, "token_type_ids": types,
        })[0]
        weights = mask[..., None]
        pooled = (hidden * weights).sum(axis=1) / weights.sum(axis=1).clip(1)
        norms = self._np.linalg.norm(pooled, axis=1, keepdims=True)
        return (pooled / norms.clip(1e-12)).tolist()
