### Project QueryLens
### Inprogress

## LIDA Service

FastAPI service for uploading CSV/XLSX datasets and generating LIDA chart artifacts through a single async visualization job.

### Run locally

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Set `OPENAI_API_KEY` in `.env` before calling the visualization endpoint.

### Main endpoints

- `POST /datasets/upload` uploads a CSV/XLSX file and starts a profiling job.
- `GET /datasets/{dataset_id}` returns schema, inferred profiles, sample rows, and status.
- `POST /datasets/{dataset_id}/visualizations` starts the full graph pipeline from a user prompt. The job profiles the dataset if needed, creates or reuses the cached LIDA summary, builds a prompt-based goal, and generates chart artifacts.
- `GET /jobs/{job_id}` returns job status/result.
- `GET /artifacts/{artifact_id}` serves generated chart images.
