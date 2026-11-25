# QueryLens

QueryLens lets users ask questions about uploaded CSV and Excel files. PandasAI
produces the answer; dataframe answers include concise key points. LIDA creates
a chart when the prompt requests visualization.

The Gradio panel also lists four shared report tables refreshed from the BoomHP
SQL Server. Selecting a report creates a chat session for that report. PandasAI
queries its table on the analytics SQL Server, and LIDA receives a bounded CSV
sample for chart generation.

## Run With Docker

Set `OPENAI_API_KEY` in `.env`, then run:

```bash
docker compose up --build -d
```

- Gradio: http://localhost:7860
- Swagger: http://localhost:8000/docs
- PostgreSQL stores datasets, messages, jobs, answers, and artifact metadata.
- Redis transports job IDs; it is not the source of truth for job results.
- The dispatcher publishes committed PostgreSQL outbox jobs to Redis.
- Celery workers execute file preparation, PandasAI, and optional LIDA tasks.
- API and workers share `./storage` for uploaded files and generated artifacts.
- The nightly database refresh runs through Celery Beat in Asia/Dhaka time. It
  reads procedures from `192.168.100.56` and writes report tables to the
  configured analytics SQL Server.

Check service state and logs with:

```bash
docker compose ps
docker compose logs -f api worker dispatcher
```

Stopping the services with `docker compose down` preserves the database and
Redis volumes and the `./storage` directory. Do not use `down -v` unless you
intend to remove the database and queue volumes.

## Request Flow

1. `POST /datasets/upload` stores the upload and creates a preparation job. The
   worker validates/parses the selected CSV or Excel sheet, writes a normalized
   CSV, and saves basic row/column counts plus a bounded preview.
2. Create a chat with `POST /chat-sessions` and the returned `dataset_id`.
3. Send a question to `POST /chat-sessions/{chat_session_id}/messages`. The API
   atomically saves the user message, job, and dispatch-outbox row, then returns
   `202` with a `job_id`.
4. The dispatcher sends only the job ID through Redis. A Celery worker loads the
   durable job input from PostgreSQL, resolves recent follow-up context, and
   runs PandasAI over the full normalized dataset.
5. If PandasAI returns a dataframe, QueryLens summarizes its bounded preview
   into up to five key points. If the prompt requests a visualization, LIDA
   generates a chart after the data answer. Chart/key-point failures leave the
   usable answer available and add a warning.
6. The worker saves the result, assistant message, and artifacts to PostgreSQL
   and shared storage. Gradio polls `GET /jobs/{job_id}` and displays the answer,
   key points, dataframe preview, and any chart.

Job statuses remain `queued`, `running`, `succeeded`, or `failed`. PostgreSQL is
authoritative; the outbox allows dispatch to recover if the API or dispatcher
restarts. A worker lease and heartbeat allow recovery of jobs interrupted by a
worker/container failure. Duplicate deliveries are ignored after a job has
already been claimed or completed, and stable IDs prevent duplicate assistant
messages and artifacts.

Recent completed question-answer turns are used to resolve follow-up questions.
The original question remains in chat history, and the job result includes the
resolved prompt/context metadata. Each chat remains tied to its uploaded dataset.

## Results

`GET /jobs/{job_id}` returns the job result. Its main fields include:

- `answer_type`: `string`, `number`, or `dataframe`
- `answer_text`: direct PandasAI answer
- `key_points`: concise observations for dataframe results
- `dataframe_preview`: bounded display preview, when applicable
- `artifacts`: downloadable dataframe CSVs and generated charts
- `charts`: chart metadata and image URLs, when requested
- `warnings`: partial failures that did not prevent returning the answer

Use `GET /chat-sessions/{chat_session_id}` to reload saved messages and linked
artifacts. Use `GET /artifacts/{artifact_id}` to retrieve an artifact; requests
must use the same owner/workspace identity as upload and chat creation. The
development defaults are `owner-id: local-user` and
`workspace-id: local-workspace`.

## Dataset Preparation

Preparation retains only what is needed to load the data safely and consistently:
supported extension and upload-size checks, empty-file/sheet checks, Excel sheet
selection, normalized CSV output, basic row/column counts, and a bounded preview.
It does not compute per-column null counts, cardinalities, ranges, or inferred
business rules. LIDA's bounded input is prepared separately for chart generation;
PandasAI reads the full normalized CSV for answers.

## Local Development

Install dependencies and set database, Redis, storage, and model environment
variables. Start the API, dispatcher, and Celery worker in separate terminals:

```bash
uvicorn app.main:app --reload
python -m app.dispatcher
celery -A app.task_queue:celery_app worker --pool=prefork --concurrency=2 --queues=querylens.jobs --loglevel=INFO
```

Docker Compose is the recommended development path because it supplies
PostgreSQL, Redis, and shared upload/artifact storage.

## Database Reports

Configure the source and target SQL Server credentials in `.env` before starting
the stack. The application uses the `DB2_*` variables for BoomHP and the
generic SQL login variables for AIDataset:

```dotenv
DB2_USERNAME=source_login
DB2_PASSWORD=source_password
DB2_HOST=192.168.100.56
DB2_PORT=1433
DB2_DATABASE=BoomHP
USERNAME=target_login
PASSWORD=target_password
PORT=1433
ANALYTICS_SQLSERVER_HOST=192.168.100.129
ANALYTICS_SQLSERVER_DATABASE=AIDataset
ANALYTICS_SQLSERVER_SCHEMA=dbo
SQLSERVER_ODBC_DRIVER=ODBC Driver 18 for SQL Server
DATABASE_REFRESH_HOUR=0
DATABASE_REFRESH_MINUTE=0
```

You can instead provide `SOURCE_SQLSERVER_URL` or `ANALYTICS_SQLSERVER_URL` to
override the component-based connection settings. Component-based credentials
are encoded while the URLs are built; credentials embedded in URL overrides
must be URL-encoded. Give the source login permission to execute the current
stock and customer procedures, and the target login permission to read and
refresh the four report tables. Those two source procedures also read linked
server `192.168.100.171`, which must remain available from BoomHP.

The four AIDataset tables are `dbo.tbl_current_stock`,
`dbo.tbl_customer_list`, `dbo.tbl_OLOrderVsIMS`, and
`dbo.tbl_TargetVsAch`. The Gradio **Refresh database reports now** button
queues an immediate refresh; Celery Beat refreshes them nightly. On API startup,
QueryLens registers these existing tables without changing their data.

Current stock and customer list are fetched from the BoomHP source connection.
The order/IMS and target/achievement refreshes run on AIDataset through linked
server `BOOM_LINK`, so the large result sets do not pass through the app worker.
Order/IMS is replaced with the current month-to-date result each night. Target
versus achievement is replaced with the current `YYYYMM` period. The AIDataset
SQL login needs permission to truncate and insert into these tables, and the
`BOOM_LINK` linked server must have data access for `OPENQUERY` and RPC OUT for
the remote order/IMS procedure. Current stock is retained as dated snapshots
for two years. Uploaded Excel and CSV datasets continue to use the existing
path.
