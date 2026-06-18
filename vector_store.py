import os
import chromadb
from chromadb.utils import embedding_functions
from typing import List, Dict, Any

# Ensure chroma_data directory exists
os.makedirs("./chroma_data", exist_ok=True)

# Initialize ChromaDB Persistent Client
chroma_client = chromadb.PersistentClient(path="./chroma_data")

# Create or get the collection, using the local Ollama embedding model
local_ef = embedding_functions.OllamaEmbeddingFunction(
    url="http://localhost:11434/api/embeddings",
    model_name="nomic-embed-text"
)

from dotenv import load_dotenv
load_dotenv()
target_repo = os.getenv("TARGET_REPO_DIR", "")

collection = None
try:
    existing_collection = chroma_client.get_collection(name="ts_code_chunks", embedding_function=local_ef)
    metadata = existing_collection.metadata
    if metadata and metadata.get("repo_dir") != target_repo:
        print(f"🔄 [Vector Store] TARGET_REPO_DIR changed from '{metadata.get('repo_dir')}' to '{target_repo}'. Clearing old vector cache...")
        chroma_client.delete_collection(name="ts_code_chunks")
    elif not metadata and target_repo:
        existing_collection.modify(metadata={"repo_dir": target_repo})
        collection = existing_collection
except Exception:
    pass

if collection is None:
    collection = chroma_client.get_or_create_collection(
        name="ts_code_chunks",
        embedding_function=local_ef,
        metadata={"repo_dir": target_repo} if target_repo else None
    )

def format_metadata(chunk: Dict[str, Any]) -> Dict[str, Any]:
    """
    Format metadata to ensure it is compatible with ChromaDB.
    ChromaDB metadata values must be strings, integers, floats, or booleans.
    Complex types like lists or None need to be appropriately serialized or handled.
    """
    metadata = {
        "file_path": chunk["file_path"],
        "line_start": chunk["line_start"],
        "line_end": chunk["line_end"],
        "type": chunk.get("type", "unknown"),
        "name": chunk.get("name", "unknown")
    }
    
    if chunk.get("parent_class"):
        metadata["parent_class"] = chunk["parent_class"]
        
    # Serialize dependencies list as a comma-separated string
    if chunk.get("dependencies"):
        metadata["dependencies"] = ",".join(chunk["dependencies"])
        
    return metadata

def store_chunks(chunks: List[Dict[str, Any]]):
    """
    Takes a list of AST chunks, extracts their code and metadata,
    and stores them in the local ChromaDB.
    """
    if not chunks:
        return
        
    documents = []
    metadatas = []
    ids = []
    
    for i, chunk in enumerate(chunks):
        # We use the generated code as the primary text for embedding
        documents.append(chunk["code"])
        metadatas.append(format_metadata(chunk))
        
        # Create a unique ID for the chunk
        chunk_id = f"{chunk['file_path']}_{chunk['line_start']}_{chunk['line_end']}_{i}"
        ids.append(chunk_id)
        
    # Add to ChromaDB (this will automatically compute embeddings via OpenAIEmbeddingFunction)
    collection.upsert(
        documents=documents,
        metadatas=metadatas,
        ids=ids
    )
    print(f"Stored {len(chunks)} chunks in ChromaDB successfully.")

def search_similar_code(query: str, n_results: int = 5) -> List[Dict[str, Any]]:
    """
    Queries the vector store for code chunks similar to the provided search text.
    """
    results = collection.query(
        query_texts=[query],
        n_results=n_results
    )
    return results

def is_indexed() -> bool:
    """
    Returns True if the collection already contains embedded chunks.
    """
    try:
        return collection.count() > 0
    except Exception:
        return False

if __name__ == "__main__":
    # Test importing our AST chunker and storing the sample chunks
    from ast_chunker import chunk_ast
    import json
    
    sample_ts = '''
    import { Logger } from "./logger";

    export class ApiClient {
        private url: string;

        constructor(url: string) {
            this.url = url;
        }

        async fetchData(id: number) {
            console.log("Fetching", id);
            const res = await fetch(`${this.url}/${id}`);
            return res.json();
        }
    }
    '''
    
    print("Chunking sample.ts...")
    sample_chunks = chunk_ast("sample.ts", sample_ts)
    
    print("Storing chunks in ChromaDB...")
    store_chunks(sample_chunks)
    
    print("Searching for 'api fetching'...")
    results = search_similar_code("api fetching", n_results=2)
    print(json.dumps(results, indent=2))
