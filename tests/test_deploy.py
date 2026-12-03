"""Tests for deploying the chunks to Qdrant (kb/deploy.py). No Qdrant server is used:
FakeQdrant stands in for the async client, keeps the points in memory and records the
calls, so the tests can check what deploy_chunks() asks Qdrant to do."""

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from kb import deploy
from kb.deploy import BM25_MODEL, DENSE_VECTOR, SPARSE_VECTOR, build_points, deploy_chunks

COLLECTION = "serve_docs_test"


class FakeQdrant:
    """The AsyncQdrantClient methods deploy.py calls, in memory.

    existing:      True if the collection already exists before the deploy
    failed_upserts: how many upsert calls fail before they start to work
    lost_points:   how many points count() leaves out, to fake a failed upload
    """

    def __init__(self, existing=False, failed_upserts=0, lost_points=0):
        self.existing = existing
        self.failed_upserts = failed_upserts
        self.lost_points = lost_points
        # Names of the methods called, in order
        self.calls = []
        # Points uploaded, in order
        self.points = []
        # Size of every upsert batch, in order
        self.batch_sizes = []

    async def collection_exists(self, collection):
        self.calls.append("collection_exists")
        return self.existing

    async def delete_collection(self, collection):
        self.calls.append("delete_collection")

    async def create_collection(self, collection_name, vectors_config, sparse_vectors_config):
        self.calls.append("create_collection")
        self.vectors_config = vectors_config
        self.sparse_vectors_config = sparse_vectors_config

    async def upsert(self, collection_name, points, wait):
        self.calls.append("upsert")
        if self.failed_upserts > 0:
            self.failed_upserts -= 1
            raise ConnectionError("Qdrant is not reachable")
        self.points.extend(points)
        self.batch_sizes.append(len(points))

    async def count(self, collection_name, exact):
        self.calls.append("count")
        return SimpleNamespace(count=len(self.points) - self.lost_points)


def make_chunks(n, vector_size=3):
    """n embedded chunks, as embed.py returns them."""
    chunks = []
    for i in range(n):
        chunk = {
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"chunk-{i}")),
            "source": "serve_docs",
            "text": f"Header\n\nText {i}",
            "content": f"Text {i}",
            "vector": [0.1] * vector_size,
        }
        chunks.append(chunk)
    return chunks


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch):
    """Retries do not wait in the tests."""
    monkeypatch.setattr(deploy, "BASE_DELAY", 0)


# ---------------------------- Step 2: build points ---------------------------

def test_build_points_puts_vectors_and_payload_in_place():
    chunk = make_chunks(1)[0]
    points = build_points([chunk])
    assert len(points) == 1

    point = points[0]
    assert point.id == chunk["id"]
    assert point.vector[DENSE_VECTOR] == [0.1, 0.1, 0.1]
    assert point.vector[SPARSE_VECTOR].text == "Header\n\nText 0"
    assert point.vector[SPARSE_VECTOR].model == BM25_MODEL
    # Everything but the vector is the payload
    assert point.payload == {
        "id": chunk["id"],
        "source": "serve_docs",
        "text": "Header\n\nText 0",
        "content": "Text 0",
    }
    # The chunk itself is not changed
    assert "vector" in chunk


# --------------------------------- pipeline ----------------------------------

def test_deploy_chunks_creates_uploads_and_checks():
    client = FakeQdrant()
    asyncio.run(deploy_chunks(client, make_chunks(3, vector_size=4), COLLECTION))

    assert client.calls == ["collection_exists", "create_collection", "upsert", "count"]
    assert client.vectors_config[DENSE_VECTOR].size == 4
    assert SPARSE_VECTOR in client.sparse_vectors_config
    assert len(client.points) == 3


def test_deploy_chunks_deletes_existing_collection_first():
    client = FakeQdrant(existing=True)
    asyncio.run(deploy_chunks(client, make_chunks(1), COLLECTION))
    assert client.calls[:3] == ["collection_exists", "delete_collection", "create_collection"]


def test_deploy_chunks_uploads_in_batches():
    client = FakeQdrant()
    n_chunks = deploy.BATCH_SIZE * 2 + 1
    asyncio.run(deploy_chunks(client, make_chunks(n_chunks), COLLECTION))
    assert client.batch_sizes == [deploy.BATCH_SIZE, deploy.BATCH_SIZE, 1]


def test_deploy_chunks_retries_a_failed_batch():
    client = FakeQdrant(failed_upserts=2)
    asyncio.run(deploy_chunks(client, make_chunks(3), COLLECTION))

    upsert_calls = client.calls.count("upsert")
    assert upsert_calls == 3
    assert len(client.points) == 3


def test_deploy_chunks_gives_up_after_max_retries():
    client = FakeQdrant(failed_upserts=deploy.MAX_RETRIES + 1)
    with pytest.raises(ConnectionError):
        asyncio.run(deploy_chunks(client, make_chunks(3), COLLECTION))
    assert client.calls.count("upsert") == deploy.MAX_RETRIES + 1


def test_deploy_chunks_raises_when_count_is_wrong():
    client = FakeQdrant(lost_points=1)
    with pytest.raises(RuntimeError, match="has 2 points, expected 3"):
        asyncio.run(deploy_chunks(client, make_chunks(3), COLLECTION))


def test_deploy_chunks_refuses_no_chunks():
    client = FakeQdrant()
    with pytest.raises(ValueError, match="no chunks"):
        asyncio.run(deploy_chunks(client, [], COLLECTION))
    assert client.calls == []
