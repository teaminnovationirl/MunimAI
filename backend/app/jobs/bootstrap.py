"""Register all background job handlers across modules."""

from __future__ import annotations


def register_all_job_handlers() -> None:
    """Import modules that register @register_job handlers."""
    import app.agents.graphs.dispatch  # noqa: F401
    import app.agents.graphs.month_end  # noqa: F401
    import app.conversation.router  # noqa: F401
    import app.rag.answer  # noqa: F401
    import app.rag.ingest  # noqa: F401
    import app.services.approvals  # noqa: F401
    import app.services.eway  # noqa: F401
    import app.services.nudges  # noqa: F401
    import app.services.recon  # noqa: F401
