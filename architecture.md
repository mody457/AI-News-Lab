# Application workflow

Browser session -> trusted employee identity -> authorized SQL tools.

Simple published date count -> parameterized SQLite count -> Python evidence check -> answer.

Other questions -> LangGraph Orchestrator (Sol) -> Research (Terra, adaptive hybrid RAG)
and/or Analytics (Luna, authorized SQL) -> Evidence (Terra) -> Python validation -> cited answer.

The specialist policy requires gpt-6.2-sol for orchestration, gpt-6.1-terra for research and evidence,
and gpt-6-luna for analytics. Catalog checks precede inference. Each model thread must match its
configured ID. A missing specialist blocks the policy. The all-sol baseline is a separate experiment.

The graph permits one bounded research retry. RBAC precedes retrieval and embeddings.
Each model uses ephemeral read-only SDK threads with network and native tools restricted.
Public deployment contains only browser tools and approved published synthetic articles.

See architecture.mmd for the exported LangGraph topology.
