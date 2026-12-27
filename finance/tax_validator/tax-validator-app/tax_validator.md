# Tax Validator App

Invoice tax validation service built with **FastAPI**, **FastMCP** (Streamable HTTP), **LangGraph**, **LangChain**, **PostgreSQL 16**, and local **Ollama** (`llama3.2:latest`). It validates invoice tax rates and amounts against PostgreSQL tax rules via MCP tools and records validation results in an audit table.

## Architecture

- **FastAPI (`main.py`)**: Exposes `/health`, `/validate-invoice`, and `/audit-logs`, mounts FastMCP at `/mcp`, and runs `mcp.session_manager.run()` inside the app lifespan so the mounted Streamable HTTP task group is initialized.
- **FastMCP Server (`mcp_server.py`)**: Provides PostgreSQL-backed tools (`get_tax_rule`, `record_validation_audit`).
- **LangGraph Workflow (`agent_graph.py`)**: Orchestrates structured extraction/validation using local Ollama (`http://host.docker.internal:11434`) and MCP tool calls.
- **PostgreSQL (`postgres:16-alpine`)**: Stores `tax_rates` and `invoice_audit_log`, exposed on host port `5433` mapped to container port `5432`.

## Prerequisites

- Docker Desktop with Docker Compose
- [Ollama](https://ollama.com/) running locally on macOS with `llama3.2:latest` pulled:
  ```bash
  ollama pull llama3.2:latest
  curl -s http://localhost:11434/api/tags