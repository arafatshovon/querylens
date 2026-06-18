# QueryLens Gradio Demo Frontend

Temporary Gradio UI for demoing the current QueryLens backend flow:

1. Upload a CSV/XLSX file.
2. Create a chat session automatically.
3. Show dataset metadata and preview rows.
4. Ask dataset questions.
5. Poll chat jobs and render text, dataframe previews, charts, and artifact links.

## Run with Docker Compose

```bash
docker compose up --build
```

Open:

- API: http://127.0.0.1:8000
- Gradio demo: http://127.0.0.1:7860

The Gradio container calls the API service through `QUERYLENS_API_BASE_URL=http://api:8000`.

## Run locally

Start the backend first:

```bash
uvicorn app.main:app --reload
```

Then run:

```bash
QUERYLENS_API_BASE_URL=http://127.0.0.1:8000 python -m demo_frontend.gradio_app
```
