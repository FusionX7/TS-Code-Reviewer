import json
from src.agent_loop.agent_graph import app
from langchain_core.messages import HumanMessage

def run_sample_flow():
    print("Testing Agent Graph Setup...")
    
    # Initialize mock State
    initial_state = {
        "pr_data": {
            "title": "Fix SQL Injection",
            "description": "User input is directly concatenated into the query string in DatabaseHelper.",
        },
        "messages": [
            HumanMessage(content="Initialize repair protocol.")
        ],
        "iteration_count": 0,
        "proposed_fix": None
    }
    
    print("\nVisualizing graph...")
    print(app.get_graph().draw_ascii())
    print("\nGraph successfully instantiated.")

if __name__ == "__main__":
    run_sample_flow()