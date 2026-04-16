"""Text and visual embedders for the AutoDiag ingestion pipeline.

Both classes use **lazy model loading** — import them freely without pulling
in heavy ML weights.  Call ``embedder.load()`` once at application startup
when GPU/model cache is ready.  If ``load()`` has not been called, embed()
returns deterministic random stub vectors so unit tests stay fast.

TextEmbedder  — BGE-M3 (FlagEmbedding): dense 1024-d + sparse lexical vectors.
VisualEmbedder — ColQwen2.5: 128 multi-vectors × 128-d per page image (MaxSim).
"""
from __future__ import annotations

import logging
import warnings
from typing import Any, Optional

import numpy as np

logger = logging.getLogger(__name__)

# ── constants ─────────────────────────────────────────────────────────────────
_TEXT_DENSE_DIM = 1024
_VISUAL_DENSE_DIM = 128
_VISUAL_VECS_PER_PAGE = 128

# Seeded RNG for reproducible stubs in tests
_RNG = np.random.default_rng(seed=42)


# ── device helper ─────────────────────────────────────────────────────────────

def _auto_device(label: str) -> str:
    """Return 'cuda' if a GPU is visible, else 'cpu' with a warning."""
    try:
        import torch  # type: ignore[import]

        if torch.cuda.is_available():
            return "cuda"
    except ImportError:
        pass
    warnings.warn(
        f"CUDA not available — {label} will run on CPU (performance will be degraded).",
        stacklevel=3,
    )
    return "cpu"


# ── TextEmbedder ──────────────────────────────────────────────────────────────


class TextEmbedder:
    """Wrap BGE-M3 (FlagEmbedding) for dense 1024-d + sparse lexical vectors.

    Args:
        model_name: HuggingFace model ID. Default: ``BAAI/bge-m3``.
        device: ``"cuda"`` | ``"cpu"`` | ``None`` for auto-detect.
        batch_size: Texts per inference batch. Default: 32.
    """

    DENSE_DIM: int = _TEXT_DENSE_DIM

    def __init__(
        self,
        model_name: str = "BAAI/bge-m3",
        device: Optional[str] = None,
        batch_size: int = 32,
    ) -> None:
        self._model_name = model_name
        self._device = device or _auto_device("BGE-M3")
        self._batch_size = batch_size
        self._model: Any = None

    @property
    def is_loaded(self) -> bool:
        """True if the real model weights are in memory."""
        return self._model is not None

    def load(self) -> None:
        """Load BGE-M3 model weights.  Call once at startup before ingesting.

        Raises:
            ImportError: If ``FlagEmbedding`` package is not installed.
        """
        try:
            from FlagEmbedding import BGEM3FlagModel  # type: ignore[import]
        except ImportError as exc:
            raise ImportError(
                "FlagEmbedding is not installed.  Add it to your environment: "
                "'pip install FlagEmbedding'."
            ) from exc

        logger.info("Loading BGE-M3 (%s) on %s …", self._model_name, self._device)
        self._model = BGEM3FlagModel(
            self._model_name,
            use_fp16=(self._device == "cuda"),
            device=self._device,
        )
        logger.info("BGE-M3 ready.")

    def embed(self, texts: list[str]) -> list[dict[str, Any]]:
        """Embed texts into dense + sparse vectors.

        Args:
            texts: Strings to embed.

        Returns:
            One dict per input string with keys:

            - ``dense``: ``np.ndarray`` shape ``(1024,)`` float32
            - ``sparse``: ``dict[int, float]`` token-id → weight (empty when stub)
        """
        if not texts:
            return []

        if self._model is None:
            logger.debug("TextEmbedder: model not loaded — returning stub vectors (%d)", len(texts))
            return [
                {
                    "dense": _RNG.standard_normal(_TEXT_DENSE_DIM).astype(np.float32),
                    "sparse": {},
                }
                for _ in texts
            ]

        results: list[dict[str, Any]] = []
        for i in range(0, len(texts), self._batch_size):
            batch = texts[i : i + self._batch_size]
            output = self._model.encode(
                batch,
                return_dense=True,
                return_sparse=True,
                return_colbert_vecs=False,
            )
            for j in range(len(batch)):
                lw: dict[str, float] = output["lexical_weights"][j]
                results.append(
                    {
                        "dense": np.array(output["dense_vecs"][j], dtype=np.float32),
                        # Convert str keys to int for Qdrant sparse vector format
                        "sparse": {int(k): float(v) for k, v in lw.items()},
                    }
                )
        return results


# ── VisualEmbedder ────────────────────────────────────────────────────────────


class VisualEmbedder:
    """Wrap ColQwen2.5 for multi-vector page image embeddings.

    Each page image produces ``VECTORS_PER_PAGE`` (128) vectors of ``DIM``
    (128) dimensions, suitable for Qdrant's MaxSim scoring.

    Args:
        model_name: HuggingFace model ID. Default: ``vidore/colqwen2.5-v0.2``.
        device: ``"cuda"`` | ``"cpu"`` | ``None`` for auto-detect.
        batch_size: Images per inference batch. Default: 4.
    """

    VECTORS_PER_PAGE: int = _VISUAL_VECS_PER_PAGE
    DIM: int = _VISUAL_DENSE_DIM

    def __init__(
        self,
        model_name: str = "vidore/colqwen2.5-v0.2",
        device: Optional[str] = None,
        batch_size: int = 4,
    ) -> None:
        self._model_name = model_name
        self._device = device or _auto_device("ColQwen2.5")
        self._batch_size = batch_size
        self._model: Any = None
        self._processor: Any = None

    @property
    def is_loaded(self) -> bool:
        """True if the real model weights are in memory."""
        return self._model is not None

    def load(self) -> None:
        """Load ColQwen2.5 model weights.  Call once at startup.

        Raises:
            ImportError: If ``colpali-engine`` package is not installed.
        """
        try:
            import torch  # type: ignore[import]
            from colpali_engine.models import ColQwen2, ColQwen2Processor  # type: ignore[import]
        except ImportError as exc:
            raise ImportError(
                "colpali-engine is not installed.  Run: 'pip install colpali-engine'."
            ) from exc

        logger.info("Loading ColQwen2.5 (%s) on %s …", self._model_name, self._device)
        self._processor = ColQwen2Processor.from_pretrained(self._model_name)
        self._model = ColQwen2.from_pretrained(
            self._model_name,
            torch_dtype=torch.bfloat16 if self._device == "cuda" else torch.float32,
            device_map=self._device,
        )
        self._model.eval()
        logger.info("ColQwen2.5 ready.")

    def embed(self, images: list[Any]) -> list[np.ndarray]:
        """Embed PIL Images into multi-vector arrays.

        Args:
            images: List of ``PIL.Image.Image`` objects, one per page.

        Returns:
            One ``np.ndarray`` of shape ``(128, 128)`` float32 per image.
            Returns stub random arrays when the model is not loaded.
        """
        if not images:
            return []

        if self._model is None:
            logger.debug(
                "VisualEmbedder: model not loaded — returning stub vectors (%d)", len(images)
            )
            return [
                _RNG.standard_normal((_VISUAL_VECS_PER_PAGE, _VISUAL_DENSE_DIM)).astype(np.float32)
                for _ in images
            ]

        import torch  # type: ignore[import]

        results: list[np.ndarray] = []
        for i in range(0, len(images), self._batch_size):
            batch = images[i : i + self._batch_size]
            inputs = self._processor.process_images(batch).to(self._device)
            with torch.no_grad():
                vecs = self._model(**inputs)  # shape: (batch, seq_len, dim)
            for v in vecs:
                arr = v.cpu().to(torch.float32).numpy()
                # Pad or trim to exactly VECTORS_PER_PAGE
                if arr.shape[0] >= _VISUAL_VECS_PER_PAGE:
                    arr = arr[:_VISUAL_VECS_PER_PAGE]
                else:
                    pad = np.zeros(
                        (_VISUAL_VECS_PER_PAGE - arr.shape[0], arr.shape[1]),
                        dtype=np.float32,
                    )
                    arr = np.vstack([arr, pad])
                results.append(arr)
        return results
