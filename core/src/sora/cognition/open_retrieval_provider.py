"""Provider request planning for the held-out open retrieval profile."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from sora.cognition.retrieval import PREDICATE_PROTOTYPES, query_needs_semantic_rewrite
from sora.evaluation_data import OpenMemoryRetrievalDataset
from sora.ports.embedding import EMBED_BATCH_SIZE


@dataclass(frozen=True, slots=True)
class OpenEmbeddingPlan:
    dataset_id: str
    dataset_version: int
    dataset_case_count: int
    semantic_query_count: int
    prototype_text_count: int
    embedding_inputs: int
    embedding_batch_size: int
    embedding_batches: tuple[int, ...]
    request_upper_bound: int

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def build_open_embedding_plan(
    dataset: OpenMemoryRetrievalDataset,
) -> OpenEmbeddingPlan:
    semantic_query_count = sum(
        query_needs_semantic_rewrite(case.query) for case in dataset.cases
    )
    prototype_text_count = sum(
        len(prototype.embed_texts) for prototype in PREDICATE_PROTOTYPES
    )
    embedding_inputs = semantic_query_count + prototype_text_count
    batches = tuple(
        min(EMBED_BATCH_SIZE, embedding_inputs - start)
        for start in range(0, embedding_inputs, EMBED_BATCH_SIZE)
    )
    return OpenEmbeddingPlan(
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.version,
        dataset_case_count=dataset.case_count,
        semantic_query_count=semantic_query_count,
        prototype_text_count=prototype_text_count,
        embedding_inputs=embedding_inputs,
        embedding_batch_size=EMBED_BATCH_SIZE,
        embedding_batches=batches,
        request_upper_bound=len(batches),
    )
