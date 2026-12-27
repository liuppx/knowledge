"""Stable interfaces for replaceable Knowledge infrastructure."""

from knowledge.ports.chunking import ChunkResult, DocumentChunkerPort
from knowledge.ports.documents import DocumentParserPort
from knowledge.ports.indexing import IndexBackendPort
from knowledge.ports.runs import RunExecutorPort
from knowledge.ports.sources import SourceAssetRef, SourceConnectorPort
from knowledge.ports.storage import AssetAccessContext, AssetEntry, AssetReference, AssetStoreError, AssetStorePort

__all__ = [
    "AssetAccessContext",
    "AssetEntry",
    "AssetReference",
    "AssetStoreError",
    "AssetStorePort",
    "ChunkResult",
    "DocumentChunkerPort",
    "DocumentParserPort",
    "IndexBackendPort",
    "RunExecutorPort",
    "SourceConnectorPort",
    "SourceAssetRef",
]
