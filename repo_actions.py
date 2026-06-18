
import os
import json
import urllib.request
from pathlib import Path
from git import Repo

class LocalRepoProcessor:
    def __init__(self, repo_path: str):
        self.repo_path = Path(repo_path)
        self.repo = Repo(self.repo_path)
        
        # Directories to ignore during full ingestion
        self.ignore_dirs = {".git", "node_modules", "venv", "dist", "build"}
        # File extensions to parse (React/TS context)
        self.allowed_extensions = {".ts", ".tsx", ".js", ".jsx"}
        self.doc_extensions = {".md", ".mdx", ".txt"}

    def ingest_full_repository(self):
        """
        Walks the local directory, reads valid files, and yields them 
        for your Phase 1 AST Chunker.
        """
        ingested_files = []
        
        for root, dirs, files in os.walk(self.repo_path):
            # Modify dirs in-place to prevent os.walk from entering ignored directories
            dirs[:] = [d for d in dirs if d not in self.ignore_dirs]
            
            for file in files:
                file_path = Path(root) / file
                is_code = file_path.suffix in self.allowed_extensions
                is_doc = file_path.suffix in self.doc_extensions
                
                if is_code or is_doc:
                    try:
                        with open(file_path, "r", encoding="utf-8") as f:
                            content = f.read()
                            ingested_files.append({
                                "file_path": str(file_path.relative_to(self.repo_path)),
                                "content": content,
                                "type": "code" if is_code else "doc"
                            })
                    except Exception as e:
                        print(f"Failed to read {file_path}: {e}")
                        
        return ingested_files

    def get_uncommitted_changes(self):
        """
        Simulates an incoming Pull Request by grabbing all uncommitted 
        changes (diffs) in the local repository. Includes staged, unstaged,
        and untracked files.
        """
        changes = []
        
        # 1. Tracked files (staged and unstaged) compared to HEAD
        try:
            # If repo has no commits yet, this will raise ValueError
            diff_index = self.repo.head.commit.diff(None, create_patch=True)
            for diff in diff_index:
                path = diff.b_path or diff.a_path
                if path and Path(path).suffix in self.allowed_extensions:
                    changes.append({
                        "file_path": path,
                        "change_type": diff.change_type,
                        "diff_text": diff.diff.decode('utf-8', errors='replace') if diff.diff else ""
                    })
        except ValueError:
            # Fallback if no commits exist (handled by untracked files)
            pass

        # 2. Untracked files
        for untracked in self.repo.untracked_files:
            if Path(untracked).suffix in self.allowed_extensions:
                file_path_full = self.repo_path / untracked
                try:
                    with open(file_path_full, "r", encoding="utf-8") as f:
                        content = f.read()
                    
                    line_count = len(content.splitlines())
                    mock_diff = f"--- /dev/null\n+++ b/{untracked}\n@@ -0,0 +1,{line_count} @@\n"
                    for line in content.splitlines():
                        mock_diff += f"+{line}\n"
                        
                    changes.append({
                        "file_path": untracked,
                        "change_type": "A", # Added
                        "diff_text": mock_diff
                    })
                except Exception as e:
                    print(f"Failed to read untracked file {untracked}: {e}")
                    
        return changes

# === Usage Example & Trigger ===
if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    # Uses the current directory by default, useful for dropping into a React repo
    current_dir = os.environ.get("TARGET_REPO_DIR", "/Users/fusion/Documents/projects/react-ts-app")
    try:
        processor = LocalRepoProcessor(current_dir)
    except Exception as e:
        print(f"❌ Could not initialize git repo in {current_dir}: {e}")
        exit(1)
        
    print(f"🔍 Analyzing uncommitted changes in {current_dir}...")
    pending_pr = processor.get_uncommitted_changes()
    
    if not pending_pr:
        print("✅ No React/TypeScript modifications detected to review.")
        exit(0)
        
    # Combine the diffs
    full_diff = ""
    for change in pending_pr:
        print(f"   - Found changes in: {change['file_path']}")
        full_diff += change['diff_text'] + "\n"

    print("\n🚀 Sending local changes to Autonomous Reviewer Agent...")
    
    payload = json.dumps({"diff": full_diff, "project_dir": current_dir}).encode("utf-8")
    req = urllib.request.Request(
        "http://localhost:8000/api/review-local", 
        data=payload, 
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    
    try:
        with urllib.request.urlopen(req) as response:
            result = json.loads(response.read().decode("utf-8"))
            print("\n🤖 === AGENT AUDIT REPORT ===\n")
            print(result.get("review_report", "No report generated."))
    except Exception as e:
        print(f"❌ Failed to communicate with local agent server: {e}")
