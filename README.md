### Project QueryLens
### Inprogress

## LIDA Service

FastAPI service for uploading CSV/XLSX datasets, profiling them, generating LIDA summaries/goals, and creating chart artifacts through async jobs.

### Run locally

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Set `OPENAI_API_KEY` in `.env` before calling the LIDA summary/goals/visualization endpoints.

### Main endpoints

- `POST /datasets/upload` uploads a CSV/XLSX file and starts a profiling job.
- `GET /datasets/{dataset_id}` returns schema, inferred profiles, sample rows, and status.
- `POST /datasets/{dataset_id}/summary` starts LIDA summary generation.
- `POST /datasets/{dataset_id}/goals` starts LIDA goal generation.
- `POST /datasets/{dataset_id}/visualizations` starts chart generation from a user prompt.
- `GET /jobs/{job_id}` returns job status/result.
- `GET /artifacts/{artifact_id}` serves generated chart images.
