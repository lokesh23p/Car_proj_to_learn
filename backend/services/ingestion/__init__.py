"""PDF-to-Qdrant ingestion pipeline for AutoDiag vehicle manuals.

Public surface::

    from backend.services.ingestion.pipeline import IngestionPipeline, IngestionResult
    from backend.services.ingestion.watcher  import InboxWatcher
    from backend.services.ingestion.chunker  import HeaderAwareChunker, TextChunk
    from backend.services.ingestion.embedder import TextEmbedder, VisualEmbedder
"""
