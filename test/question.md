# Machine Learning Engineer Question

## Natural Language Data Analytics System Design

You are asked to build a “Chat with Database and CSV/Excel” application. The database has multiple tables, each with more than 1 million rows and 20+ columns.

If a user asks a natural language question, how would you design the system to answer it with low latency and low LLM cost?

Explain how you would optimize database reads, reduce unnecessary LLM API calls, generate safe SQL queries, handle large CSV/Excel files, cache results, and support asynchronous execution for slow queries.


## Peak-Time Model Inference Handling

You are building a face recognition attendance system for an office. During morning and evening peak hours, many employees scan their faces within a short time, causing a large number of inference requests.

The model works correctly, but inference becomes slow during peak load.

How would you design the model serving system to handle this traffic efficiently?

In your answer, focus on:

* Using a model inference server
* Handling requests with batch or dynamic batch inference
* Running multiple copies/replicas of the model
* Scaling the model horizontally during peak hours
* Balancing traffic across model replicas

# Short Answer Questions

## Git

1. What is the difference between `git fetch` and `git pull`?

2. What is the difference between `git merge` and `git rebase`?

3. What is the difference between `git reset --soft` and `git reset --hard`?

4. How would you undo the last commit but keep the code changes?

---

## Docker

1. What is the difference between a Docker image and a Docker container?

2. What is the purpose of a Docker volume?

3. In Docker Compose, why should one service connect to another service using the service name instead of `localhost`?

4. What is the difference between exposing a port and publishing a port?

---

## Vector Database

1. What is the purpose of a vector database in a RAG system?

2. What is an embedding, and why is it needed for semantic search?

3. If you change the embedding model, why might you need to re-index the documents?

4. What is the risk of using only vector similarity score to decide whether retrieved context is relevant?
