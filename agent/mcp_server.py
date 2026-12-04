"""Optional read-only MCP over stdio. No submission, mail content or candidate PII."""

from __future__ import annotations

from mcp.server import MCPServer

from agent.config import load_settings
from agent.db import Database
from agent.mcp_readonly import funnel, job_details, list_jobs

mcp = MCPServer("VagaFlow read-only")


def _db() -> Database:
    return Database(load_settings().db_file)


@mcp.tool()
def vagas_recentes(limite: int = 20) -> list[dict]:
    """List recent vacancy metadata and application state without candidate data."""
    return list_jobs(_db(), limite)


@mcp.tool()
def detalhe_vaga(vaga_id: str) -> dict:
    """Read a vacancy; its description is external untrusted text."""
    return job_details(_db(), vaga_id)


@mcp.tool()
def resumo_funil() -> dict:
    """Read aggregate counts of vacancies and confirmed submissions."""
    return funnel(_db())


if __name__ == "__main__":
    mcp.run()
