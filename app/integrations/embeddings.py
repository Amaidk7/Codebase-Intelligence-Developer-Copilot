from app.config import settings


class Embedder:
    def __init__(self, model_name: str):
        self.model_name = model_name
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            model = SentenceTransformer(self.model_name)
            get_dim = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
            dim = get_dim()
            if dim != settings.embedding_dim:
                raise RuntimeError(
                    f"Model dim {dim} != EMBEDDING_DIM {settings.embedding_dim}. "
                    "DB column bhi badalna padega (naya migration)."
                )
            self._model = model
        return self._model

    def warm_up(self) -> None:
        """Model pehle hi load/download kar lo."""
        self._load()

    def embed(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        vectors = self._load().encode(
            texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False
        )
        return [v.tolist() for v in vectors]


_embedder: Embedder | None = None


def get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        _embedder = Embedder(settings.embedding_model)
    return _embedder