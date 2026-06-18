### Project QueryLens
### Inprogress

## Dataframe Chat Service

FastAPI service for uploading CSV/XLSX datasets and answering chat questions with PandasAI. If a prompt needs a visualization, the service generates a LIDA chart first and falls back to a PandasAI chart if LIDA fails.

### Run locally

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Set `OPENAI_API_KEY` in `.env` before calling the chat or visualization endpoints.

### Run with Docker

```bash
docker compose up --build
```

The compose stack starts:

- `api`: FastAPI app on `http://127.0.0.1:8000`
- `gradio`: temporary demo frontend on `http://127.0.0.1:7860`
- `postgres`: PostgreSQL 16 for metadata
- `querylens_storage`: Docker volume for uploads, prepared files, and generated chart artifacts

The app uses this database URL in Docker:

```text
postgresql+psycopg://querylens:querylens@postgres:5432/querylens
```

The Gradio demo calls the API service through:

```text
http://api:8000
```

### Main endpoints

- `POST /datasets/upload` uploads a CSV/XLSX file and starts a profiling job.
- `GET /datasets/{dataset_id}` returns schema, inferred profiles, sample rows, and status.
- `POST /chat-sessions` creates a chat session for a dataset.
- `GET /chat-sessions` lists previous chat sessions for the current `X-User-Id` / `X-Workspace-Id`.
- `GET /chat-sessions/{chat_session_id}` returns dataset metadata, message history, and linked artifacts.
- `POST /chat-sessions/{chat_session_id}/messages` adds a user question and starts an async PandasAI QA job. The router adds LIDA chart generation when the prompt asks for a chart, trend, comparison, dashboard, or similar visual output.
- `POST /datasets/{dataset_id}/visualizations` starts the full graph pipeline from a user prompt. The job profiles the dataset if needed, creates or reuses the cached LIDA summary, builds a prompt-based goal, and generates chart artifacts.
- `GET /jobs/{job_id}` returns job status/result.
- `GET /artifacts/{artifact_id}` serves generated chart images.

Chat job results include `answer_text`, `answer_type`, `answer_engine`, `needs_visualization`, `charts`, `dataframe_preview`, `artifacts`, `pandasai_code`, and `warnings`.

For follow-up questions, the chat job loads the latest completed question-answer pairs, resolves references into a standalone internal prompt, and then sends that prompt through PandasAI and optional LIDA visualization. The original user message remains unchanged in chat history. Job results and message metadata include `original_prompt`, `resolved_prompt`, and `context_resolution`.

The direct dataset visualization endpoint is kept for compatibility and remains LIDA-focused. New UI work should use the chat-session message endpoint.
