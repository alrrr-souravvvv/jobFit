"""Explicit, optional installation of pinned public model files."""

import hashlib
import sys
from pathlib import Path
from urllib.request import urlopen

FILES = {
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    "onnx/model_quint8_avx2.onnx": "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21",
}


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".models/minilm")
    root.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        path = root / Path(name).name
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest() == digest:
                continue
            raise ValueError("Choose a new folder to avoid replacing " + str(path))
        with urlopen(
            "https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/main/"
            + name,
            timeout=120,
        ) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Model revision differs from the tested file")
        path.write_bytes(data)
    print("Set JOBFIT_MODEL_DIR to", root.resolve())


if __name__ == "__main__":
    main()
