"""CPU-only, offline MiniLM sentence embeddings. No query or resume cache."""

from pathlib import Path

import numpy as np


class MiniLM:
    def __init__(self, path):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        root = Path(path)
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=256)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        self.session = ort.InferenceSession(
            str(root / "model_quint8_avx2.onnx"),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )

    def encode(self, texts, normalize_embeddings=True):
        vectors = []
        for doc in texts:
            encoded = self.tokenizer.encode(doc)
            ids = np.array([encoded.ids], dtype=np.int64)
            feeds = {
                "input_ids": ids,
                "attention_mask": np.ones_like(ids),
                "token_type_ids": np.zeros_like(ids),
            }
            # One input per inference keeps dynamic quantization independent of neighbours.
            vec = self.session.run(None, feeds)[0][0].mean(axis=0)
            if normalize_embeddings:
                vec /= max(float(np.linalg.norm(vec)), 1e-12)
            vectors.append(vec)
        return np.asarray(vectors)
