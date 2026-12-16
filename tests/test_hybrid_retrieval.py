"""Hybrid retrieval, bounded join paths, local cache, and API privacy."""

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app import create_app
from src.config import CHINOOK_PATH
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline
from src.retrieval import SchemaRetriever
from src.schema import ColumnInfo, DatabaseSchema, ForeignKey, TableSchema, extract_schema


def test_compound_identifiers_and_column_to_table_relevance():
    index = SchemaRetriever(extract_schema(CHINOOK_PATH))
    result = index.retrieve("Show unitprice")
    assert set(result.context.tables) == {"Track", "InvoiceLine"}
    assert all("column match" in why for why in result.selection_reasons.values())
    assert all("UnitPrice" in {col.name for col in t.columns} for t in result.context.tables.values())


def test_synonyms_and_bounded_multihop_keep_join_keys():
    index = SchemaRetriever(extract_schema(CHINOOK_PATH))
    result = index.retrieve("Which performers occur in a listening collection?")
    assert set(result.expanded_tables) == {"Album", "Track", "PlaylistTrack"}
    assert set(result.context.tables) == {"Artist", "Album", "Track", "PlaylistTrack", "Playlist"}
    assert len(result.fk_paths) == 1
    assert set(result.fk_paths[0][1:-1]) == set(result.expanded_tables)
    for name, table in result.context.tables.items():
        for fk in table.foreign_keys:
            assert fk.from_column in {col.name for col in table.columns}, name
            assert fk.column in {col.name for col in result.context.tables[fk.table].columns}
    assert "schema synonym" in result.selection_reasons["Artist"]


class TestEmbedder:
    __test__ = False

    def __init__(self):
        self.index_calls = 0

    def encode(self, texts):
        if len(texts) > 1:
            self.index_calls += 1
            return [[1.0, 0.0] if text.startswith("Employee ") else [0.0, 1.0] for text in texts]
        return [[1.0, 0.0]] if texts[0] != "Weather on Mars" else [[0.0, 0.0]]


def test_semantic_only_retrieval_and_concurrent_index_cache():
    embedder = TestEmbedder()
    index = SchemaRetriever(extract_schema(CHINOOK_PATH), embedder)
    question = "Who oversees the help desk?"
    assert not index.retrieve(question, mode="keyword").context.tables
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(index.retrieve, [question] * 4))
    assert embedder.index_calls == 1
    assert all(r.mode == "hybrid" and r.semantic_scores == {"Employee": 1.0} for r in results)
    assert index.retrieve(question, mode="semantic").selection_reasons == {
        "Employee": ["semantic similarity"]
    }
    assert not index.retrieve("Weather on Mars").context.tables


def test_fused_ranking_exposes_both_signals_without_samples():
    index = SchemaRetriever(extract_schema(CHINOOK_PATH), TestEmbedder())
    result = index.retrieve("Show staff")
    assert result.keyword_scores["Employee"] > 0
    assert result.semantic_scores["Employee"] == 1
    assert result.table_scores["Employee"] > index.retrieve("Show staff", mode="keyword").table_scores["Employee"]
    assert result.public_trace().context.tables["Employee"].sample_values == {}


def test_api_exposes_schema_reasons_and_no_sample_values():
    pipeline = QueryMindPipeline(
        client=FakeLLMClient(responses=["SELECT COUNT(*) FROM Track"]),
        executor=SQLExecutor(CHINOOK_PATH),
        enable_explanation=False,
    )
    with TestClient(create_app(pipeline=pipeline)) as client:
        result = client.post("/query", json={"question": "How many songs?"}).json()
    assert result["rows"] == [[3503]]
    trace = result["retrieval"]
    assert trace["selection_reasons"]["Track"] == ["schema synonym"]
    assert trace["keyword_scores"]["Track"] > 0
    assert trace["context"]["tables"]["Track"]["sample_values"] == {}
    assert "matched_values" not in trace


def test_path_hop_limit_leaves_distant_entities_without_unbounded_context():
    names = ["Alpha", "BridgeA", "BridgeB", "BridgeC", "BridgeD", "BridgeE", "Omega"]
    key = ColumnInfo(name="id", type="INTEGER", primary_key=True)
    tables = {}
    for i, name in enumerate(names):
        fks = [ForeignKey(table=names[i - 1], column="id", from_column="id")] if i else []
        tables[name] = TableSchema(columns=[key], foreign_keys=fks)
    index = SchemaRetriever(DatabaseSchema(tables=tables))
    result = index.retrieve("Show Alpha alongside Omega")
    assert set(result.context.tables) == {"Alpha", "Omega"}
    assert result.fk_paths == []
