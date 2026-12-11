"""In-memory Firestore and GCS fakes plus test data factories.

Reading order:
1. Firestore test doubles (`FakeDocumentSnapshot` through `FakeFirestoreClient`).
2. Cloud Storage test doubles (`FakeBlob`, `FakeBucket`).
3. Factory helpers (`make_png_bytes`, `make_mock_interactions_client`).
"""

import base64
import io
from typing import Dict, List, Optional, Tuple
from unittest.mock import MagicMock

from google.cloud.firestore import Increment
from PIL import Image


class FakeDocumentSnapshot:
    """In-memory snapshot mimicking a Firestore DocumentSnapshot."""

    def __init__(
        self,
        doc_id: str,
        data: Optional[Dict[str, object]] = None,
        exists: bool = True,
        collection: Optional["FakeCollection"] = None,
    ) -> None:
        self.id = doc_id
        self._data: Optional[Dict[str, object]] = dict(data) if data is not None else None
        self.exists = exists
        self._collection = collection

    def to_dict(self) -> Dict[str, object]:
        """Return a shallow copy of stored document fields or an empty dict."""
        return dict(self._data) if self._data else {}

    @property
    def reference(self) -> object:
        """Return the parent document reference when attached to a collection."""
        if self._collection is not None:
            return self._collection.document(self.id)
        return self

    def delete(self) -> None:
        """Delete this document from its owning collection."""
        if self._collection is not None:
            self._collection.document(self.id).delete()


class FakeQuery:
    """In-memory query supporting filter, sort, offset, cursor, and limit chains."""

    def __init__(
        self,
        collection: "FakeCollection",
        filters: Optional[List[Tuple[str, str, object]]] = None,
        orders: Optional[List[Tuple[str, str]]] = None,
        limit_val: Optional[int] = None,
        start_after_doc: Optional[object] = None,
        offset_val: Optional[int] = None,
    ) -> None:
        self.collection = collection
        self.filters = filters or []
        self.orders = orders or []
        self.limit_val = limit_val
        self.start_after_doc = start_after_doc
        self.offset_val = offset_val

    def where(self, field: str, op: str, val: object) -> "FakeQuery":
        """Return a new query with an appended equality or inequality filter."""
        new_filters = list(self.filters)
        new_filters.append((field, op, val))
        return FakeQuery(
            self.collection,
            new_filters,
            self.orders,
            self.limit_val,
            self.start_after_doc,
            self.offset_val,
        )

    def order_by(self, field: str, direction: str = "ASCENDING") -> "FakeQuery":
        """Return a new query with an appended sort directive."""
        new_orders = list(self.orders)
        new_orders.append((field, direction))
        return FakeQuery(
            self.collection,
            self.filters,
            new_orders,
            self.limit_val,
            self.start_after_doc,
            self.offset_val,
        )

    def limit(self, n: int) -> "FakeQuery":
        """Return a new query capped to at most `n` results."""
        return FakeQuery(
            self.collection,
            self.filters,
            self.orders,
            n,
            self.start_after_doc,
            self.offset_val,
        )

    def offset(self, n: int) -> "FakeQuery":
        """Return a new query skipping the first `n` results."""
        return FakeQuery(
            self.collection,
            self.filters,
            self.orders,
            self.limit_val,
            self.start_after_doc,
            n,
        )

    def start_after(self, doc: object) -> "FakeQuery":
        """Return a new query starting after the given snapshot or document ID."""
        return FakeQuery(
            self.collection,
            self.filters,
            self.orders,
            self.limit_val,
            doc,
            self.offset_val,
        )

    def stream(self) -> List[FakeDocumentSnapshot]:
        """Evaluate filters, ordering, and pagination against in-memory docs."""
        docs = list(self.collection._docs.values())
        filtered: List[Dict[str, object]] = []
        for d in docs:
            match = True
            for field, op, val in self.filters:
                doc_val = d.get(field)
                if op == "==" and doc_val != val:
                    match = False
                    break
                if op == "!=" and doc_val == val:
                    match = False
                    break
            if match:
                filtered.append(d)

        for field, direction in self.orders:
            reverse = direction.upper() == "DESCENDING"
            filtered.sort(key=lambda x: str(x.get(field, "")), reverse=reverse)

        if self.start_after_doc:
            target_id = (
                self.start_after_doc.id
                if hasattr(self.start_after_doc, "id")
                else str(self.start_after_doc)
            )
            found_idx = -1
            for i, d in enumerate(filtered):
                if d.get("id") == target_id:
                    found_idx = i
                    break
            if found_idx != -1:
                filtered = filtered[found_idx + 1 :]
        elif self.offset_val:
            filtered = filtered[self.offset_val :]

        if self.limit_val is not None:
            filtered = filtered[: self.limit_val]

        return [
            FakeDocumentSnapshot(
                str(d.get("id", "")),
                d,
                True,
                collection=self.collection,
            )
            for d in filtered
        ]


class FakeDocRef:
    """In-memory Firestore DocumentReference supporting set, get, update, delete."""

    def __init__(self, doc_id: str, collection: "FakeCollection") -> None:
        self.id = doc_id
        self.collection = collection

    @property
    def reference(self) -> "FakeDocRef":
        """Return self for compatibility with Firestore snapshot/reference callers."""
        return self

    def set(self, data: Dict[str, object], merge: bool = False) -> None:
        """Create or overwrite a document, honoring `merge` and `Increment`."""
        if merge and self.id in self.collection._docs:
            existing = self.collection._docs[self.id]
            for k, v in data.items():
                if isinstance(v, Increment):
                    existing[k] = existing.get(k, 0) + v.value
                else:
                    existing[k] = v
        else:
            final_data = dict(data)
            for k, v in list(final_data.items()):
                if isinstance(v, Increment):
                    final_data[k] = v.value
            final_data["id"] = self.id
            self.collection._docs[self.id] = final_data

    def get(self) -> FakeDocumentSnapshot:
        """Fetch a snapshot for this document ID."""
        if self.id in self.collection._docs:
            return FakeDocumentSnapshot(self.id, self.collection._docs[self.id], True)
        return FakeDocumentSnapshot(self.id, None, False)

    def update(self, data: Dict[str, object]) -> None:
        """Update existing document fields, raising KeyError if missing."""
        if self.id not in self.collection._docs:
            raise KeyError(f"Document {self.id} does not exist")
        doc = self.collection._docs[self.id]
        for k, v in data.items():
            if isinstance(v, Increment):
                doc[k] = doc.get(k, 0) + v.value
            else:
                doc[k] = v

    def delete(self) -> None:
        """Remove the document from the collection if present."""
        if self.id in self.collection._docs:
            del self.collection._docs[self.id]


class FakeCollection:
    """In-memory Firestore CollectionReference backed by a dictionary."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._docs: Dict[str, Dict[str, object]] = {}

    def document(self, doc_id: str) -> FakeDocRef:
        """Return a document reference for `doc_id`."""
        return FakeDocRef(doc_id, self)

    def where(self, field: str, op: str, val: object) -> FakeQuery:
        """Start a filtered query on this collection."""
        return FakeQuery(self).where(field, op, val)

    def order_by(self, field: str, direction: str = "ASCENDING") -> FakeQuery:
        """Start an ordered query on this collection."""
        return FakeQuery(self).order_by(field, direction)

    def limit(self, n: int) -> FakeQuery:
        """Start a limited query on this collection."""
        return FakeQuery(self).limit(n)

    def offset(self, n: int) -> FakeQuery:
        """Start an offset query on this collection."""
        return FakeQuery(self).offset(n)

    def start_after(self, doc: object) -> FakeQuery:
        """Start a cursor-paginated query on this collection."""
        return FakeQuery(self).start_after(doc)

    def stream(self) -> List[FakeDocumentSnapshot]:
        """Stream all documents in this collection."""
        return FakeQuery(self).stream()


class FakeBatch:
    """In-memory Firestore WriteBatch deferring mutations until `commit()`."""

    def __init__(self) -> None:
        self.actions: List[object] = []

    def set(self, doc_ref: FakeDocRef, data: Dict[str, object], merge: bool = False) -> None:
        """Queue a document set operation."""
        self.actions.append(lambda: doc_ref.set(data, merge=merge))

    def update(self, doc_ref: FakeDocRef, data: Dict[str, object]) -> None:
        """Queue a document update operation."""
        self.actions.append(lambda: doc_ref.update(data))

    def delete(self, doc_ref: object) -> None:
        """Queue a document delete operation."""
        target = getattr(doc_ref, "reference", doc_ref)
        self.actions.append(lambda: target.delete())

    def commit(self) -> None:
        """Execute all queued batch operations in order."""
        for act in self.actions:
            act()
        self.actions.clear()


class FakeFirestoreClient:
    """In-memory Firestore client managing named collections and batches."""

    def __init__(self) -> None:
        self._collections: Dict[str, FakeCollection] = {}

    def collection(self, name: str) -> FakeCollection:
        """Get or create a named fake collection."""
        if name not in self._collections:
            self._collections[name] = FakeCollection(name)
        return self._collections[name]

    def batch(self) -> FakeBatch:
        """Create a new deferred write batch."""
        return FakeBatch()


class FakeBlob:
    """In-memory GCS Blob storing bytes and content type."""

    def __init__(self, name: str, storage_dict: Dict[str, Tuple[bytes, str]]) -> None:
        self.name = name
        self.storage_dict = storage_dict
        self.content_type: Optional[str] = None

    def exists(self) -> bool:
        """Return True if this blob has uploaded data."""
        return self.name in self.storage_dict

    def upload_from_string(self, data: bytes, content_type: str = "image/png") -> None:
        """Store bytes and content type in the backing dictionary."""
        self.content_type = content_type
        self.storage_dict[self.name] = (data, content_type)

    def download_as_bytes(self) -> bytes:
        """Return stored blob bytes or raise FileNotFoundError if absent."""
        if not self.exists():
            raise FileNotFoundError(f"Blob {self.name} not found")
        return self.storage_dict[self.name][0]

    def generate_signed_url(
        self,
        version: str = "v4",
        expiration: object = None,
        method: str = "GET",
    ) -> str:
        """Return a deterministic fake signed GCS URL."""
        return f"https://storage.googleapis.com/test-bucket/{self.name}?signed=true"

    def delete(self) -> None:
        """Delete stored blob data or raise FileNotFoundError if absent."""
        if not self.exists():
            raise FileNotFoundError(f"Blob {self.name} not found")
        del self.storage_dict[self.name]


class FakeBucket:
    """In-memory GCS Bucket serving `FakeBlob` objects."""

    def __init__(self, name: str = "test-bucket") -> None:
        self.name = name
        self._blobs: Dict[str, Tuple[bytes, str]] = {}

    def blob(self, path: str) -> FakeBlob:
        """Return a `FakeBlob` bound to `path`."""
        return FakeBlob(path, self._blobs)


def make_png_bytes(
    width: int = 100,
    height: int = 100,
    color: Tuple[int, int, int] = (100, 150, 200),
) -> bytes:
    """Create an in-memory RGB PNG image for tests."""
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_mock_interactions_client(
    png_bytes: Optional[bytes] = None,
    text: str = "generated image",
    prompt_tokens: int = 200,
    candidate_tokens: int = 256,
    raw_image_bytes: bool = False,
) -> MagicMock:
    """Create a mocked GenAI client returning predictable text/image interaction responses."""
    mock_client = MagicMock()
    mock_interaction = MagicMock()
    if png_bytes is not None:
        mock_interaction.output_image.data = (
            png_bytes if raw_image_bytes else base64.b64encode(png_bytes).decode("utf-8")
        )
    mock_interaction.output_text = text
    mock_interaction.text = text
    mock_interaction.usage_metadata = MagicMock(
        prompt_token_count=prompt_tokens,
        candidates_token_count=candidate_tokens,
        total_token_count=prompt_tokens + candidate_tokens,
    )
    mock_client.interactions.create.return_value = mock_interaction
    return mock_client
