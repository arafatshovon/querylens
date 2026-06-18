# Gradio Demo Frontend Plan for QueryLens

## 1. Goal

Build a temporary Gradio UI to demo the current backend flow:

```text
Upload CSV/XLSX
→ Create chat session
→ Show dataset preview
→ Ask questions
→ Create chat message job
→ Poll job status
→ Render answer text / number / dataframe / charts / downloadable artifacts
```

This is only for demo. The real frontend stack can come later.

The backend already returns mixed response types such as `number`, `dataframe`, charts, CSV artifacts, and assistant messages. A successful job can include `answer_type`, `answer_text`, `charts`, `dataframe_preview`, and `artifacts` together in one response.

---

## 2. Recommended UI Layout

Use `gr.Blocks()` instead of simple `gr.Interface()` because the UI has multiple states.

### Top-level layout

```text
QueryLens Demo
--------------------------------------------------

[ Upload CSV / Excel ]     [ Connect to Database ]
                            disabled / coming soon

After upload:
--------------------------------------------------
Dataset Info Card
- dataset_id
- filename
- status
- rows / columns if available

Dataset Preview
[ first 20-30 rows table ]

Chat Area
--------------------------------------------------
User: ...
Assistant:
  answer text / number
  dataframe
  chart image(s)
  artifact download link(s)

[ Question input box ]
[ Send button ]
```

---

## 3. Gradio Components

### Initial screen

Use:

```python
gr.File(label="Upload CSV or Excel", file_types=[".csv", ".xlsx", ".xls"])
gr.Button("Connect to Database", interactive=False)
gr.Markdown("Database connection coming soon.")
```

The “Connect to Database” button/modal is only visual for now. Do not implement database connection logic.

### After upload

Show:

```python
gr.Markdown()      # dataset status/info
gr.Dataframe()     # preview first 20-30 rows
gr.Chatbot()       # chat history
gr.Textbox()       # user prompt
gr.Button("Send")
```

---

## 4. Frontend State Management

Use `gr.State()` for these values:

```python
dataset_id_state
chat_session_id_state
chat_history_state
api_base_url_state
```

Example:

```python
dataset_id = gr.State(None)
chat_session_id = gr.State(None)
chat_history = gr.State([])
```

The frontend should not ask the user for `dataset_id` or `chat_session_id`. It should manage them internally.

---

## 5. API Flow

### Step 1: Upload dataset

When user uploads CSV/XLSX, call:

```http
POST /datasets/upload
```

Expected response:

```json
{
  "dataset_id": "819e8865755d4676b735b53f217a0805",
  "profile_job_id": "5b94efc3a26a4d4c98cc21feb5b4d525",
  "status": "uploaded"
}
```

Frontend action:

1. Store `dataset_id`.
2. Show “Dataset uploaded successfully”.
3. Create chat session immediately.

---

### Step 2: Create chat session

After upload success, call:

```http
POST /chat-sessions
```

Body:

```json
{
  "dataset_id": "<dataset_id>",
  "title": "Test"
}
```

Expected response:

```json
{
  "chat_session_id": "711019222fff4ba785c2f423cc5fe55c",
  "dataset_id": "819e8865755d4676b735b53f217a0805",
  "title": "Test",
  "status": "active"
}
```

Frontend action:

1. Store `chat_session_id`.
2. Load session details to get dataset preview.

---

### Step 3: Get chat session details and preview

Call:

```http
GET /chat-sessions/{chat_session_id}
```

This response can include dataset metadata, column profile, sample rows, and existing messages.

Frontend action:

1. Extract:

```python
response["dataset"]["sample_rows"]
```

2. Convert first 20–30 rows into a Pandas DataFrame.
3. Show in `gr.Dataframe`.
4. Load previous messages if any.

---

### Step 4: Ask user question

When user submits a prompt, call:

```http
POST /chat-sessions/{chat_session_id}/messages
```

Body:

```json
{
  "prompt": "Which brands have the largest overdue amount compared with total due?"
}
```

Expected immediate response:

```json
{
  "job_id": "f2d74e41675a438989eca6acb64db2f1",
  "dataset_id": "56d51b25bc1444b8b62554f13b9a50aa",
  "job_type": "chat_qa",
  "status": "queued",
  "progress": 0,
  "result": null
}
```

Frontend action:

1. Add user message to chat UI immediately.
2. Add temporary assistant message:

```text
Processing...
```

3. Poll the job endpoint.

---

### Step 5: Poll job result

Call repeatedly:

```http
GET /jobs/{job_id}
```

Until:

```python
status in ["succeeded", "failed"]
```

Use a simple polling interval:

```python
time.sleep(1.5)
```

Stop polling after a timeout, for example 120 seconds.

---

## 6. Response Rendering Logic

The job result can contain:

```json
{
  "answer_text": "...",
  "answer_type": "dataframe",
  "charts": [...],
  "dataframe_preview": {...},
  "artifacts": [...]
}
```

Your renderer should be generic.

### Supported answer types

Handle these:

```python
number
string
dataframe
chart
mixed
unknown
```

Do not depend only on `answer_type`, because sometimes a response can contain both dataframe and charts.

---

### Rendering priority

Render in this order:

```text
1. Main answer text
2. Number/string
3. Dataframe preview
4. Charts
5. Downloadable artifacts
6. Warnings/errors
```

---

## 7. How to Render Each Output

### 7.1 One-line text or number

If:

```python
answer_type == "number"
```

or:

```python
dataframe_preview is None and charts is empty
```

Show inside chat as markdown:

```markdown
**Answer:** 198,706,139.64
```

---

### 7.2 Dataframe

If `dataframe_preview` exists:

```json
{
  "columns": ["BrandCode", "BrandName", "TotalDue"],
  "rows": [...],
  "row_count": 17,
  "preview_row_count": 17
}
```

Convert to DataFrame:

```python
df = pd.DataFrame(result["dataframe_preview"]["rows"])
```

Show using:

```python
gr.Dataframe(value=df)
```

For Gradio chatbot, direct dataframe rendering inside `gr.Chatbot` can be messy. Better approach for demo:

Use a separate output panel below chat:

```python
answer_table = gr.Dataframe()
```

When the assistant returns a dataframe, update that panel and also add this to chat:

```text
Returned a dataframe with 17 rows and 5 columns. See table below.
```

---

### 7.3 Charts

If `charts` exists:

```json
"charts": [
  {
    "artifact_id": "...",
    "image_url": "/artifacts/...",
    "title": "...",
    "format": "png"
  }
]
```

Convert relative URL to full URL:

```python
full_url = API_BASE_URL + chart["image_url"]
```

Download the image or pass URL to Gradio.

Most reliable for Gradio:

```python
response = requests.get(full_url)
image = PIL.Image.open(BytesIO(response.content))
```

Then show using:

```python
gr.Gallery()
```

or:

```python
gr.Image()
```

For multiple charts, use:

```python
gr.Gallery(label="Charts")
```

---

### 7.4 CSV/download artifacts

If `artifacts` exists:

```json
{
  "artifact_type": "csv",
  "url": "/artifacts/...",
  "title": "...",
  "format": "csv"
}
```

Show links as markdown:

```markdown
[Download CSV](http://127.0.0.1:8000/artifacts/...)
```

For demo, markdown links are enough.

---

### 7.5 Failed job

If job status is `failed`, show:

```markdown
❌ Failed to generate answer.

Error:
<error message>
```

Do not crash the UI.

---

## 8. Suggested Gradio File Structure

Add a small frontend folder:

```text
querylens/
├── app/
│   └── existing backend
├── demo_frontend/
│   ├── gradio_app.py
│   ├── api_client.py
│   ├── renderers.py
│   └── README.md
```

### `api_client.py`

Responsibilities:

```python
upload_dataset(file_path)
create_chat_session(dataset_id, title="Test")
get_chat_session(chat_session_id)
create_chat_message(chat_session_id, prompt)
get_job(job_id)
poll_job(job_id)
fetch_artifact_image(image_url)
```

### `renderers.py`

Responsibilities:

```python
dataset_preview_to_df(dataset)
job_result_to_chat_text(result)
job_result_to_dataframe(result)
job_result_to_images(result)
job_result_to_artifact_links(result)
```

### `gradio_app.py`

Responsibilities:

```python
build UI
bind upload event
bind send event
update components
```

---

## 9. Implementation Steps for Codex

### Phase 1: Basic Gradio shell

Create `demo_frontend/gradio_app.py`.

Implement:

```text
- title
- upload component
- disabled Connect to Database button
- hidden chat section initially
```

The chat section should become visible only after successful upload.

---

### Phase 2: API client

Create `demo_frontend/api_client.py`.

Use `requests`.

Add config:

```python
API_BASE_URL = os.getenv("QUERYLENS_API_BASE_URL", "http://127.0.0.1:8000")
OWNER_ID = os.getenv("QUERYLENS_OWNER_ID", "local-user")
WORKSPACE_ID = os.getenv("QUERYLENS_WORKSPACE_ID", "local-workspace")
```

Use headers:

```python
headers = {
    "owner-id": OWNER_ID,
    "workspace-id": WORKSPACE_ID,
}
```

or whatever your backend currently expects. If your backend uses `X-User-Id` and `X-Workspace-Id`, use those consistently.

---

### Phase 3: Upload flow

When user uploads file:

```text
1. POST /datasets/upload
2. Store dataset_id
3. POST /chat-sessions
4. Store chat_session_id
5. GET /chat-sessions/{chat_session_id}
6. Show preview table
7. Show chat UI
```

Important: Gradio file upload gives a temporary local file path. Use that path in `requests.post(files=...)`.

---

### Phase 4: Chat question flow

When user submits prompt:

```text
1. Validate chat_session_id exists
2. Add user prompt to chat history
3. POST /chat-sessions/{chat_session_id}/messages
4. Get job_id
5. Poll /jobs/{job_id}
6. Render result
7. Update chat history, table, gallery, artifact links
```

---

### Phase 5: Response renderer

Implement robust rendering.

Pseudo logic:

```python
def parse_job_result(job):
    if job["status"] == "failed":
        return {
            "chat_text": f"❌ Failed: {job.get('error')}",
            "table": None,
            "images": [],
            "links": ""
        }

    result = job.get("result") or {}

    answer_text = result.get("answer_text") or result.get("content") or "Answer generated."

    table = None
    if result.get("dataframe_preview"):
        table = pd.DataFrame(result["dataframe_preview"]["rows"])

    images = []
    for chart in result.get("charts", []):
        image_url = chart.get("image_url")
        if image_url:
            images.append(fetch_image(image_url))

    links = []
    for artifact in result.get("artifacts", []):
        url = artifact.get("url")
        title = artifact.get("title", "Download artifact")
        if url:
            links.append(f"[{title}]({API_BASE_URL}{url})")

    return answer_text, table, images, "\n".join(links)
```

---

## 10. Important UI Decision

Do **not** try to put everything inside `gr.Chatbot`.

For demo, use `gr.Chatbot` only for conversation text.

Use separate panels for rich outputs:

```text
Chatbot             → text conversation
Latest Dataframe    → dataframe result
Latest Charts       → chart gallery
Artifacts           → download links
```

This will look cleaner and avoid Gradio formatting issues.

---

## 11. Demo UX Flow

The demo should feel like this:

```text
User opens app
→ sees Upload File and Connect to Database

User uploads BusinessOverview_Test.csv
→ app shows "Dataset uploaded"
→ app shows first 20-30 rows
→ chat input appears

User asks:
"Show me the top 10 brands by GDSales"

Assistant:
"Returned a dataframe with 10 rows and 2 columns. I also generated 1 chart."

Below:
- dataframe preview
- chart image
- CSV download link
```

---

## 12. Edge Cases Codex Should Handle

### Upload fails

Show:

```text
Upload failed: <backend error>
```

Do not show chat UI.

### Chat session creation fails

Show:

```text
Dataset uploaded but failed to create chat session.
```

### Job timeout

Show:

```text
The job is taking too long. Please check backend logs or retry.
```

### No charts returned

Still show text/dataframe.

### No dataframe returned

Still show text/charts.

### Backend returns relative URLs

Always normalize:

```python
def absolute_url(path):
    if path.startswith("http"):
        return path
    return API_BASE_URL.rstrip("/") + "/" + path.lstrip("/")
```

---

## 13. Suggested Minimal Code Skeleton

Codex can implement around this shape:

```python
import os
import time
import requests
import pandas as pd
import gradio as gr
from PIL import Image
from io import BytesIO

API_BASE_URL = os.getenv("QUERYLENS_API_BASE_URL", "http://127.0.0.1:8000")

def abs_url(path: str) -> str:
    if not path:
        return ""
    if path.startswith("http"):
        return path
    return API_BASE_URL.rstrip("/") + "/" + path.lstrip("/")

def upload_dataset(file):
    with open(file.name, "rb") as f:
        files = {"file": (os.path.basename(file.name), f)}
        r = requests.post(f"{API_BASE_URL}/datasets/upload", files=files)
    r.raise_for_status()
    return r.json()

def create_chat_session(dataset_id):
    r = requests.post(
        f"{API_BASE_URL}/chat-sessions",
        json={"dataset_id": dataset_id, "title": "Demo Chat"},
    )
    r.raise_for_status()
    return r.json()

def get_chat_session(chat_session_id):
    r = requests.get(f"{API_BASE_URL}/chat-sessions/{chat_session_id}")
    r.raise_for_status()
    return r.json()

def send_message(chat_session_id, prompt):
    r = requests.post(
        f"{API_BASE_URL}/chat-sessions/{chat_session_id}/messages",
        json={"prompt": prompt},
    )
    r.raise_for_status()
    return r.json()

def poll_job(job_id, timeout=120, interval=1.5):
    start = time.time()
    while time.time() - start < timeout:
        r = requests.get(f"{API_BASE_URL}/jobs/{job_id}")
        r.raise_for_status()
        job = r.json()
        if job["status"] in ["succeeded", "failed"]:
            return job
        time.sleep(interval)
    return {"status": "failed", "error": "Job polling timeout", "result": None}

def fetch_image(path):
    r = requests.get(abs_url(path))
    r.raise_for_status()
    return Image.open(BytesIO(r.content))

def result_to_outputs(job):
    if job["status"] == "failed":
        return f"❌ {job.get('error', 'Job failed')}", None, [], ""

    result = job.get("result") or {}

    text = result.get("answer_text") or "Answer generated."

    table = None
    preview = result.get("dataframe_preview")
    if preview and preview.get("rows"):
        table = pd.DataFrame(preview["rows"])

    images = []
    for chart in result.get("charts", []):
        if chart.get("image_url"):
            images.append(fetch_image(chart["image_url"]))

    links = []
    for artifact in result.get("artifacts", []):
        url = artifact.get("url")
        title = artifact.get("title") or "Download artifact"
        if url:
            links.append(f"[{title}]({abs_url(url)})")

    return text, table, images, "\n".join(links)
```

---

## 14. Final Codex Task Prompt

You can give Codex this:

```text
Implement a temporary Gradio frontend for the QueryLens backend.

Create a new folder `demo_frontend/` with:
- `gradio_app.py`
- `api_client.py`
- `renderers.py`
- optional README

The UI should:
1. Show two main options: Upload CSV/Excel and Connect to Database.
2. Keep Connect to Database disabled/placeholder only.
3. On file upload:
   - call POST /datasets/upload
   - store dataset_id
   - call POST /chat-sessions
   - store chat_session_id
   - call GET /chat-sessions/{chat_session_id}
   - show first 20-30 sample rows in a dataframe
   - reveal chat UI
4. On user question:
   - call POST /chat-sessions/{chat_session_id}/messages
   - receive job_id
   - poll GET /jobs/{job_id} until succeeded/failed
   - render answer_text in chat
   - render dataframe_preview in a separate dataframe panel
   - render charts from result.charts[].image_url in a gallery
   - render artifacts as markdown download links
5. Use Gradio Blocks.
6. Store dataset_id, chat_session_id, and chat_history in gr.State.
7. Use QUERYLENS_API_BASE_URL env var, default http://127.0.0.1:8000.
8. Handle failed upload, failed chat session, failed jobs, timeout, and empty result gracefully.
9. Keep the implementation simple and demo-friendly.
```

---

## 15. Final Note

This Gradio frontend is not intended to be the production UI. It is a fast demo layer that proves the full backend workflow:

```text
upload dataset → create session → ask question → poll job → show answer/table/chart/artifact
```

The real frontend can later reuse the same backend API flow with a proper React/Vue/Next.js stack.
