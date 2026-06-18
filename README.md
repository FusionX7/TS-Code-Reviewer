# Autonomous React/TS Code Reviewer

## Overview
This application is an **Autonomous Code Reviewer** built to act as a Principal Software Engineer for React and TypeScript projects. Powered by local LLMs (via Ollama) and a LangGraph workflow, it automatically analyzes uncommitted local changes, identifies security vulnerabilities or frontend anti-patterns, tests proposed fixes in a sandbox, and applies them directly to your codebase.

## Architecture & App Flow

The application operates in two main phases: **Initialization (Memory Generation)** and the **ReAct Review Loop**.

### 1. Initialization (ChromaDB RAG Memory)
When the application starts (`uv run python main.py`):
1. **Repository Ingestion:** `repo_actions.py` scans the target repository defined by `TARGET_REPO_DIR` in your `.env` file.
2. **Chunking:** 
   - TypeScript/JavaScript files are passed to `ast_chunker.py` where Tree-sitter parses the Abstract Syntax Tree (AST) to extract classes, functions, and their dependencies.
   - Markdown documents (like `SECURITY.md`) are split into logical paragraphs.
3. **Vector Storage:** These semantic chunks are embedded using Ollama's `nomic-embed-text` and stored locally in ChromaDB (`vector_store.py`). This gives the agent a "Memory" of your entire codebase architecture and team guidelines.

### 2. The ReAct Review Loop (LangGraph)
A review is triggered via a REST API endpoint (`POST /api/review-local` in `main.py`). The workflow is orchestrated by `agent_graph.py` which defines a multi-agent StateGraph:

1. **Context Extraction (`repo_actions.py`)**: The system runs a `git diff` against `HEAD` in the target repository to capture all staged, unstaged, and untracked local modifications. This acts as the "Pull Request" payload.
2. **Drafting Node (`agent_nodes.py`)**:
   - **Duplicate Detection**: It checks if newly added code blocks (containing 2 or more lines of content, excluding structural characters like braces or parenthesis) are highly similar to existing code in the vector store. This is determined using a cosine distance threshold of `< 0.35` on the `nomic-embed-text` embeddings. If a match is found, it attaches a warning to the LLM prompt advising reuse of the existing logic instead of merging duplicated code.
   - **RAG Context**: It retrieves relevant codebase context from ChromaDB.
   - **Proposal generation**: The local LLM acts as the Senior Engineer, outputting a strict JSON patch (`SecurityFixProposal`) containing the required edits.
3. **Tool Node / Sandbox (`agent_nodes.py` & `agent_tools.py`)**:
   - Applies the proposed fix to the physical file on disk.
   - Automatically runs `tsc` syntax validation and `npx eslint` against the modified code.
   - Captures the success or failure outputs (exit codes and stderr).
4. **Critic Node (`agent_nodes.py`)**:
   - Reviews the linter and syntax outputs.
   - **If Failed:** Generates strict feedback detailing why the code broke, and routes the graph *back* to the Drafting Node for a retry (up to 5 iterations).
   - **If Passed:** Approves the fix, leaving the successfully patched file in your target repository.

## Usage

### Prerequisites
1. **Ollama**: Ensure Ollama is running locally with the necessary models (e.g., `llama3` or your preferred model, plus `nomic-embed-text` for embeddings).
2. **Node/NPM**: The target repository must have ESLint configured if you want the Tool Node to successfully run lint checks.
3. **uv**: Recommended Python package manager for running the app.

### Configuration
Create a `.env` file in the root of this project:
```env
# The absolute path to the local React/TypeScript project you want to review
TARGET_REPO_DIR=/path/to/your/react-app
```

### Switching Repositories & Clearing ChromaDB

When you change the `TARGET_REPO_DIR` in your `.env` file to point to a different repository, the application handles database isolation automatically:

1. **Automatic Detection**: On startup, `vector_store.py` checks the stored metadata of the existing ChromaDB collection. If the target path has changed, it automatically deletes the old collection to clear the vector cache, and recreates it. Then, `main.py` performs a clean ingestion and embedding of the new repository.
2. **Manual Deletion (Optional)**: If you ever want to force a clean database manually, you can delete the SQLite persistence directory:
   ```bash
   rm -rf chroma_data
   ```
   On the next application startup, a fresh database will be created and populated.

### Running the Application

Start the FastAPI server:
```bash
uv run python main.py
```
*Note: On startup, the app will briefly pause to ingest, chunk, and embed your target repository into ChromaDB. You will see progress logs in the console.*

### Triggering a Review
Once the server is running, you can trigger a review of your local uncommitted changes by sending a POST request to the API:

```bash
curl -X POST http://localhost:8000/api/review-local
```

The system will print its thought process, tool execution results, and Critic feedback directly to the console. If a fix is approved, your local files in the target repository will be automatically updated!
