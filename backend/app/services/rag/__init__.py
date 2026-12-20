"""Retrieval-augmented generation for CareerOS.

Pipeline: approved CV items and published job text are chunked
(chunking), embedded and stored with ownership metadata (indexing),
retrieved by cosine similarity inside an explicit, authorised scope
(retrieval), and used as cited context for grounded answers (answering)
and per-requirement evidence (evidence).
"""
