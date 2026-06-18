import os
import sys

# Add parent directory to path to allow importing from the root for other modules
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from langgraph.graph import StateGraph, START, END
from src.agent_loop.agent_state import AgentState
from src.agent_loop.agent_nodes import drafting_node, tool_node, critic_node

def route_critic_evaluation(state: AgentState) -> str:
    """
    Conditional edge routing logic.
    Checks the critic's verdict and the iteration count to determine the next step.
    """
    iteration_count = state.get("iteration_count", 0)
    messages = state.get("messages", [])
    
    # If we've hit the retry limit, exit the loop to prevent infinite cycling
    if iteration_count >= 5:
        print(f"Max iterations ({iteration_count}) reached. Ending loop.")
        return "END"
        
    if not messages:
        return "drafting_node"
        
    last_msg_content = str(messages[-1].content)
    
    # Check if the critic passed the fix
    if "Critic Review PASSED" in last_msg_content:
        print("Critic passed the fix. Ending loop.")
        return "END"
    else:
        print(f"Critic failed the fix (Iteration {iteration_count}). Retrying drafting_node...")
        return "drafting_node"

# 1. Initialize the StateGraph with our AgentState schema
workflow = StateGraph(AgentState)

# 2. Define the nodes
workflow.add_node("drafting_node", drafting_node)
workflow.add_node("tool_node", tool_node)
workflow.add_node("critic_node", critic_node)

# 3. Wire the basic sequence
# Entry point goes immediately to the primary drafting agent
workflow.add_edge(START, "drafting_node")

# Primary agent hands the JSON off to the tool node for linting/compiling
workflow.add_edge("drafting_node", "tool_node")

# Tool node feeds results into the critic node for review
workflow.add_edge("tool_node", "critic_node")

# 4. Add the Conditional Edge (The ReAct Loop)
# After the critic judges the output, route to END if passed or limit hit,
# otherwise route back to the drafting_node with new context.
workflow.add_conditional_edges(
    "critic_node",
    route_critic_evaluation,
    {
        "drafting_node": "drafting_node", 
        "END": END
    }
)

# Compile the graph into an executable runnable application
app = workflow.compile()
