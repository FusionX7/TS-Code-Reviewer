from fastapi import FastAPI
from pydantic import BaseModel
import uvicorn
from langchain_core.messages import HumanMessage
from src.agent_loop.agent_graph import app as agent_app
from repo_actions import LocalRepoProcessor

app = FastAPI(title="TS Code Reviewer Backend")

class ReviewRequest(BaseModel):
    diff: str
    project_dir: str | None = None

@app.post("/api/review-local")
def review_local(request: ReviewRequest):
    print("🚀 [API] Received local review request. Initializing Agent...")
    # Initialize state for the LangGraph agent
    initial_state = {
        "pr_data": {
            "title": "Local CLI Review",
            "description": f"Please review the following git diff for anti-patterns and vulnerabilities:\n\n{request.diff}",
            "diff": request.diff,
            "project_dir": request.project_dir
        },
        "messages": [
            HumanMessage(content="Initialize review protocol based on the provided diff.")
        ],
        "iteration_count": 0,
        "proposed_fix": None
    }
    
    print("🕸️ [API] Triggering LangGraph Workflow state machine...")
    # Run the graph
    final_state = agent_app.invoke(initial_state)
    
    print("✅ [API] Graph execution complete! Formatting final report...")
    # Format the messages/review returned by the agent
    report = []
    if final_state.get("proposed_fix"):
        fix = final_state["proposed_fix"]
        report.append(f"🎯 Target File: {fix.target_file}")
        report.append(f"🤔 Reasoning:\n{fix.reasoning}")
        for i, edit in enumerate(fix.edits):
            report.append(f"🔧 Edit {i+1} Line Numbers: {edit.line_numbers}")
            report.append(f"📝 Edit {i+1} Suggested Fix:\n{edit.suggested_fix}\n")
            
    # Apply the fix to the original file if the critic passed it
    messages = final_state.get("messages", [])
    if messages:
        last_msg = messages[-1].content if hasattr(messages[-1], 'content') else str(messages[-1])
        if "Critic Review PASSED" in last_msg:
            patched_code = final_state.get("patched_file_content")
            target_path = final_state.get("resolved_file_path")
            if patched_code and target_path:
                try:
                    with open(target_path, "w", encoding="utf-8") as f:
                        f.write(patched_code)
                    report.append(f"\n🎉 Successfully applied fix to {target_path}!")
                except Exception as e:
                    report.append(f"\n❌ Failed to write fix to {target_path}: {e}")
    
    for msg in final_state.get("messages", []):
        if msg.name == "CriticNode" or msg.name == "ToolNode":
            report.append(f"[{msg.name}] {msg.content}")

    return {"review_report": "\n".join(report) if report else "No specific issues identified or fix proposed."}

@app.get("/")
def read_root():
    return {"message": "Welcome to TS Code Reviewer Agent API"}

@app.get("/health")
def health_check():
    return {"status": "ok"}

def main():
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    from dotenv import load_dotenv
    import os
    from ast_chunker import chunk_ast, chunk_markdown
    from vector_store import store_chunks, is_indexed
    
    load_dotenv()
    target_repo = os.getenv("TARGET_REPO_DIR", "/Users/fusion/Documents/projects/react-ts-app")
    
    if is_indexed():
        print("📚 [Initialization] Vector store is already populated. Skipping full repository re-indexing.")
    else:
        processor = LocalRepoProcessor(target_repo)
        all_files = processor.ingest_full_repository()
        print(f"Loaded {len(all_files)} files. Chunking and embedding into ChromaDB...")
        
        all_chunks = []
        for f in all_files:
            file_path = f["file_path"]
            content = f["content"]
            file_type = f.get("type", "code")
            
            if file_type == "doc":
                all_chunks.extend(chunk_markdown(file_path, content))
            else:
                try:
                    all_chunks.extend(chunk_ast(file_path, content))
                except Exception as e:
                    print(f"Failed to chunk AST for {file_path}: {e}")
                    
        if all_chunks:
            print(f"Storing {len(all_chunks)} chunks to ChromaDB. This may take a minute...")
            store_chunks(all_chunks)
        
    main()
