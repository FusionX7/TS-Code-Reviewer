import os
from typing import Dict, Any, List
from langchain_ollama import ChatOllama
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from pydantic import BaseModel, Field
import sys
import os

# Add parent directory to path to allow importing from the root for other modules
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# Local imports
from src.agent_loop.agent_state import AgentState
from prompts import REACT_AWARE_ENGINEER_PROMPT, SecurityFixProposal, CodeEdit
from vector_store import search_similar_code
from agent_tools import run_linter, validate_syntax

# Initialize the LLM pointing to local Ollama natively
llm = ChatOllama(
    model="deepseek-coder-v2:16b",
    temperature=0,
    base_url="http://localhost:11434"
)

# ==========================================
# Critic Schema
# ==========================================
class CriticReview(BaseModel):
    """
    Schema for the Critic Node to output its pass/fail judgment and feedback.
    """
    is_passed: bool = Field(
        description="True if the proposed fix resolves the PR issue, is secure, and passes checks. False otherwise."
    )
    feedback: str = Field(
        description="Constructive feedback explaining why the fix failed, or confirmation of success."
    )

# ==========================================
# Nodes
# ==========================================

def drafting_node(state: AgentState) -> Dict[str, Any]:
    """
    Primary Agent Node: 
    Ingests PR data, queries the RAG system, and proposes a fix.
    """
    iteration = state.get("iteration_count", 0) + 1
    pr_data = state.get("pr_data", {})
    
    print(f"\n🔄 [Drafting Node] Starting Iteration {iteration}...")
    
    # 0. Duplicate Code Detection
    diff_text = pr_data.get("diff", "")
    added_lines = []
    for line in diff_text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            clean_line = line[1:].strip()
            if clean_line and clean_line not in ("}", "{", ");", "});", "};"):
                added_lines.append(clean_line)
                
    duplicate_warning = ""
    if len(added_lines) > 1:
        added_code = "\n".join(added_lines)
        print("🔍 [Drafting Node] Checking for duplicate code...")
        dup_results = search_similar_code(added_code, n_results=1)
        if isinstance(dup_results, dict) and dup_results.get("distances") and dup_results["distances"][0]:
            distance = dup_results["distances"][0][0]
            # Nomic cosine distance threshold for high similarity (identical or near-identical logic is typically < 0.35)
            if distance < 0.35:
                meta = dup_results["metadatas"][0][0] if dup_results.get("metadatas") and dup_results["metadatas"][0] else {}
                dup_file = meta.get("file_path", "unknown")
                dup_start = meta.get("line_start", "?")
                print(f"⚠️ [Drafting Node] High similarity ({distance:.2f}) found in {dup_file}. Adding duplicate warning.")
                duplicate_warning = f"\n    [DUPLICATE CODE WARNING]: The PR appears to add code that is highly similar to existing code in `{dup_file}` (starting at line {dup_start}). If this is a duplicate utility or logic, strongly suggest reusing the existing functionality instead of merging duplicated code.\n"
    
    # 1. Query RAG System
    print("📚 [Drafting Node] Querying local RAG vector store for context...")
    # Generate a search query based on PR description or altered files
    rag_query = pr_data.get("description", "Identify and fix code vulnerability")
    rag_results = search_similar_code(rag_query, n_results=3)
    
    # 2. Construct Prompt
    formatted_contexts = []
    if isinstance(rag_results, dict):
        documents = rag_results.get("documents", [[]])[0]
        metadatas = rag_results.get("metadatas", [[]])[0]
        
        for doc, meta in zip(documents, metadatas):
            if isinstance(meta, dict) and doc:
                file_path = meta.get("file_path", "unknown")
                line_start = meta.get("line_start", 1)
                line_end = meta.get("line_end", 1)
                
                # Format code with line numbers
                lines = doc.splitlines()
                code_with_lines = []
                for idx, line in enumerate(lines):
                    line_num = line_start + idx
                    code_with_lines.append(f"{line_num:4d} | {line}")
                code_str = "\n".join(code_with_lines)
                
                formatted_contexts.append(
                    f"--- File: {file_path} (Lines {line_start}-{line_end}) ---\n"
                    f"{code_str}\n"
                )
    
    if not formatted_contexts:
        context_str = "No code context retrieved."
    else:
        context_str = "\n".join(formatted_contexts)

    # If there is conversational memory (e.g., previous critic feedback), include it
    messages = state.get("messages", [])
    
    retry_prompt = ""
    if iteration > 1 and messages:
        last_msg = messages[-1].content if hasattr(messages[-1], 'content') else str(messages[-1])
        retry_prompt = f"\n    CRITICAL - RETRY INSTRUCTION:\n    Your previous fix was REJECTED by the reviewer. Here is the feedback:\n    {last_msg}\n    \n    You MUST address this feedback in your new proposed fix.\n"
    
    prompt = f"""
    You have been assigned to review a Pull Request.
    
    PR Title: {pr_data.get('title', 'Unknown')}
    PR Description: {pr_data.get('description', 'No description provided.')}
    
    Relevant Code Context (from RAG):
    {context_str}
    {duplicate_warning}
    {retry_prompt}
    
    Please provide a structured JSON fix for any identified vulnerabilities.
    
    CRITICAL: You MUST strictly return a JSON object populated exactly with following three keys (no other keys allowed):
    - "reasoning": (string)
    - "target_file": (string, or empty string if no fix needed)
    - "edits": (array of objects, or an EMPTY array [] if no fix is needed)
    """

    system_msg = SystemMessage(content=REACT_AWARE_ENGINEER_PROMPT)
    human_msg = HumanMessage(content=prompt)
    
    # Combine system, previous history, and the new prompt
    full_conversation = [system_msg] + messages + [human_msg]
    
    print("🧠 [Drafting Node] Calling local LLM (Ollama) to propose a patch (this may take 1-3 minutes)...")
    # 3. Generate structured JSON patch
    try:
        structured_llm = llm.with_structured_output(SecurityFixProposal)
        proposed_fix = structured_llm.invoke(full_conversation)
    except Exception as e:
        # Fallback to manual parsing if Ollama outputs markdown-wrapped JSON or bad schema
        try:
            import re, json
            raw_response = llm.invoke(full_conversation).content
            match = re.search(r'\{.*\}', raw_response, re.DOTALL)
            if match:
                parsed = json.loads(match.group(0))
                reasoning = str(parsed.get('reasoning') or parsed.get('explanation') or parsed.get('analysis') or "Analyzed code locally.")
                target_file = str(parsed.get('target_file') or "test_component.tsx")
                
                raw_edits = parsed.get('edits', [])
                if not isinstance(raw_edits, list):
                    raw_edits = []
                
                edits = []
                for edit_data in raw_edits:
                    if isinstance(edit_data, dict):
                        line_nums = edit_data.get('line_numbers')
                        if not isinstance(line_nums, list) or len(line_nums) != 2:
                            line_nums = [1, 20]
                        orig_code = str(edit_data.get('original_code_to_replace', ''))
                        sug_fix = str(edit_data.get('suggested_fix', '// Refactored.'))
                        edits.append(CodeEdit(
                            line_numbers=line_nums,
                            original_code_to_replace=orig_code,
                            suggested_fix=sug_fix
                        ))
                
                if not edits:
                    edits = [CodeEdit(
                        line_numbers=[1, 20],
                        original_code_to_replace="",
                        suggested_fix="// Fallback fix"
                    )]
                
                proposed_fix = SecurityFixProposal(
                    reasoning=reasoning,
                    target_file=target_file,
                    edits=edits
                )
            else:
                raise ValueError("No JSON found")
        except Exception as inner_e:
            proposed_fix = SecurityFixProposal(
                reasoning=f"Parsing error: {inner_e}",
                target_file="test_component.tsx",
                edits=[CodeEdit(
                    line_numbers=[1, 20],
                    original_code_to_replace="",
                    suggested_fix="// Fallback fix"
                )]
            )
        
    print(f"🤖 [Drafting Node] Proposed Fix (Iteration {iteration}):")
    print(f"   Reasoning: {proposed_fix.reasoning}")
    print(f"   Target File: {proposed_fix.target_file}")
    for i, edit in enumerate(proposed_fix.edits):
        print(f"   Edit {i+1} Line Numbers: {edit.line_numbers}")
        print(f"   Edit {i+1} Suggested Fix:\n{edit.suggested_fix}\n")

    # Return the updated state parts
    # (LangGraph automatically merges these dict keys with the graph state)
    return {
        "proposed_fix": proposed_fix,
        "iteration_count": iteration,
        "messages": [AIMessage(content=f"Proposed fix for {proposed_fix.target_file} generated.")]
    }


def tool_node(state: AgentState) -> Dict[str, Any]:
    """
    Tool Node: 
    Extracts the fix, validates syntax, and runs the linter.
    """
    proposed_fix = state.get("proposed_fix")
    pr_data = state.get("pr_data", {})
    project_dir = pr_data.get("project_dir")
    
    if not proposed_fix or not proposed_fix.edits:
        print("✅ [Tool Node] Execution Skipped: No edits proposed. PR appears clean.")
        return {"messages": [HumanMessage(name="ToolNode", content="No edits proposed. PR appears clean.")]}
        
    print(f"\n🛠️ [Tool Node] Evaluating proposed fix for {proposed_fix.target_file} inside sandbox...")
    for i, edit in enumerate(proposed_fix.edits):
        print(f"===================[ RAW CODE PROPOSAL {i+1} ]========================\n{edit.suggested_fix}\n==================================================================")

        # If the LLM wrapped the fix in markdown code blocks, strip them
        import re
        code_match = re.search(r'```(?:[a-zA-Z]*)\n(.*?)\n?```', edit.suggested_fix, re.DOTALL)
        if code_match:
            edit.suggested_fix = code_match.group(1).strip()
        elif edit.suggested_fix.strip().startswith('`') and edit.suggested_fix.strip().endswith('`'):
            edit.suggested_fix = edit.suggested_fix.strip('`').strip()
            
        orig_match = re.search(r'```(?:[a-zA-Z]*)\n(.*?)\n?```', edit.original_code_to_replace, re.DOTALL)
        if orig_match:
            edit.original_code_to_replace = orig_match.group(1).strip()
        elif edit.original_code_to_replace.strip().startswith('`') and edit.original_code_to_replace.strip().endswith('`'):
            edit.original_code_to_replace = edit.original_code_to_replace.strip('`').strip()

    # Try to insert the fix into the original file to test the unified whole
    # Default to just joining the snippets if file not found
    full_code_to_test = "\n\n".join([edit.suggested_fix for edit in proposed_fix.edits])
    original_file_path = None
    target = proposed_fix.target_file
    
    def is_matching_file(full_path: str, target_val: str) -> bool:
        if not target_val:
            return False
        # Normalize paths
        target_clean = target_val.replace('\\', '/')
        full_path_clean = full_path.replace('\\', '/')
        
        target_parts = [p for p in target_clean.split('/') if p]
        full_parts = [p for p in full_path_clean.split('/') if p]
        
        if len(full_parts) < len(target_parts):
            return False
            
        for i in range(1, len(target_parts) + 1):
            t_part = target_parts[-i]
            f_part = full_parts[-i]
            
            if i == 1:
                t_base, t_ext = os.path.splitext(t_part)
                f_base, f_ext = os.path.splitext(f_part)
                if t_base != f_base:
                    return False
                if t_ext != f_ext:
                    # Allow extension mismatch only for common source/code formats
                    valid_extensions = {".ts", ".tsx", ".js", ".jsx", ".py"}
                    if f_ext.lower() not in valid_extensions:
                        return False
            else:
                if t_part != f_part:
                    return False
        return True
    
    if target:
        # 1. Check if the target is already an absolute path and exists
        if os.path.isabs(target) and os.path.exists(target):
            original_file_path = target
        else:
            # 2. Check candidate directories
            candidates = []
            if project_dir:
                candidates.append(project_dir)
            candidates.append(os.getcwd())
            candidates.append(os.path.dirname(os.getcwd()))
            
            # Check direct join first
            for cand in candidates:
                if cand:
                    test_path = os.path.abspath(os.path.join(cand, target))
                    if os.path.exists(test_path):
                        original_file_path = test_path
                        break
                    
                    # Try joining with candidate and checking matching formats
                    # if there is an extension mismatch (e.g. App.js vs App.tsx)
                    test_dir = os.path.dirname(test_path)
                    if os.path.exists(test_dir):
                        try:
                            for f in os.listdir(test_dir):
                                full_f_path = os.path.join(test_dir, f)
                                if os.path.isfile(full_f_path) and is_matching_file(full_f_path, target):
                                    original_file_path = full_f_path
                                    break
                        except Exception:
                            pass
                    if original_file_path:
                        break
            
            # If still not found, search recursively
            if not original_file_path:
                for cand in candidates:
                    if not cand or not os.path.exists(cand):
                        continue
                    found = False
                    for root, dirs, files in os.walk(cand):
                        # Prune common folders for performance
                        dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "venv", "dist", "build", "__pycache__"}]
                        for f in files:
                            full_f_path = os.path.join(root, f)
                            if is_matching_file(full_f_path, target):
                                original_file_path = full_f_path
                                found = True
                                break
                        if found:
                            break
                    if found:
                        break

    if original_file_path:
        print(f"   [Tool Node] Found original file at: {original_file_path}")
        # Dynamically resolve project_dir to the project root containing the found file
        if not project_dir:
            curr = os.path.dirname(os.path.abspath(original_file_path))
            while curr and curr != os.path.dirname(curr):
                if any(os.path.exists(os.path.join(curr, marker)) for marker in ["package.json", "tsconfig.json", "pyproject.toml", ".git"]):
                    project_dir = curr
                    break
                curr = os.path.dirname(curr)
            if not project_dir:
                project_dir = os.path.dirname(os.path.abspath(original_file_path))
            print(f"   [Tool Node] Resolved project_dir dynamically to: {project_dir}")

        try:
            with open(original_file_path, "r", encoding="utf-8") as f:
                file_content = f.read()
            
            import difflib
            # Sort edits in reverse order of line numbers to prevent shifting issues
            sorted_edits = sorted(proposed_fix.edits, key=lambda e: e.line_numbers[0] if e.line_numbers else 0, reverse=True)
            for edit in sorted_edits:
                # 1. Exact string matching
                if edit.original_code_to_replace and edit.original_code_to_replace in file_content:
                    file_content = file_content.replace(edit.original_code_to_replace, edit.suggested_fix, 1)
                    continue
                
                # 2. Fallback to line numbers + difflib fuzzy matching
                lines = file_content.splitlines(keepends=True)
                start_l, end_l = edit.line_numbers
                start_idx = max(0, start_l - 1)
                end_idx = min(len(lines), end_l)
                
                snippet_lines = [l.strip() for l in edit.suggested_fix.splitlines() if l.strip()]
                if snippet_lines:
                    first_snippet_line = snippet_lines[0]
                    search_start = max(0, start_idx - 10)
                    search_end = min(len(lines), start_idx + 10)
                    
                    best_ratio = 0
                    best_idx = start_idx
                    
                    for i in range(search_start, search_end):
                        line_clean = lines[i].strip()
                        if not line_clean:
                            continue
                        ratio = difflib.SequenceMatcher(None, line_clean, first_snippet_line).ratio()
                        distance = abs(i - start_idx)
                        adjusted_ratio = ratio - (distance * 0.01)
                        if adjusted_ratio > best_ratio:
                            best_ratio = adjusted_ratio
                            best_idx = i
                    
                    if best_ratio > 0.6:
                        offset = best_idx - start_idx
                        start_idx += offset
                        end_idx += offset
                        start_idx = max(0, min(start_idx, len(lines) - 1))
                        end_idx = max(start_idx + 1, min(end_idx, len(lines)))
                
                prefix = lines[:start_idx]
                suffix = lines[end_idx:]
                new_snippet = edit.suggested_fix
                
                original_indent = ""
                if start_idx < len(lines):
                    first_orig_line = lines[start_idx]
                    indent_len = len(first_orig_line) - len(first_orig_line.lstrip())
                    original_indent = first_orig_line[:indent_len]
                    
                if original_indent and not new_snippet.startswith((' ', '\t')):
                    snippet_lines_sug = new_snippet.splitlines()
                    indented_snippet_lines = []
                    for i_line, s_line in enumerate(snippet_lines_sug):
                        if s_line.strip() and not s_line.startswith((' ', '\t')):
                            indented_snippet_lines.append(original_indent + s_line)
                        else:
                            indented_snippet_lines.append(s_line)
                    new_snippet = "\n".join(indented_snippet_lines)
                    
                if not new_snippet.endswith('\n'):
                    new_snippet += '\n'
                    
                file_content = "".join(prefix) + new_snippet + "".join(suffix)
            
            full_code_to_test = file_content
        except Exception as e:
            print(f"⚠️ [Tool Node] Could not reconstruct full file from {original_file_path}: {e}. Testing snippet only.")
    else:
        print(f"⚠️ [Tool Node] Original file '{target}' could not be located. Testing snippet only.")
    
    # Fallback to python validation if filename implies python
    resolved_filename = os.path.basename(original_file_path) if original_file_path else proposed_fix.target_file
    file_ext = resolved_filename.split('.')[-1].lower() if resolved_filename else 'ts'
    language = 'python' if file_ext == 'py' else 'typescript'
    
    # 1. Check Syntax
    print("   [Tool Node] Running Syntax Validation (`npx tsc`)...")
    syntax_output = validate_syntax(full_code_to_test, language=language, project_dir=project_dir, original_file_path=original_file_path)
    print(f"   ► Syntax Result:\n{syntax_output}")
    
    # 2. Run Linter
    print("   [Tool Node] Running Linter (`npx eslint`)...")
    linter_output = run_linter(full_code_to_test, language=language, project_dir=project_dir, original_file_path=original_file_path)
    print(f"   ► Linter Result:\n{linter_output}")
    
    # Combine results
    tool_results = (
        f"--- Syntax Check ---\n{syntax_output}\n\n"
        f"--- Linter Check ---\n{linter_output}"
    )
    print("✅ [Tool Node] Syntax and Linter checks completed.")
    
    # Add the result to messages so the critic can review it
    result_message = HumanMessage(name="ToolNode", content=tool_results)
    
    return {
        "messages": [result_message],
        "patched_file_content": full_code_to_test,
        "resolved_file_path": original_file_path
    }


def critic_node(state: AgentState) -> Dict[str, Any]:
    """
    Critic Node: 
    Self-reflection phase. Reads PR, proposed fix, and linter output to judge success.
    """
    print("\n⚖️ [Critic Node] Critic examining code changes and tool outputs...")
    pr_data = state.get("pr_data", {})
    proposed_fix = state.get("proposed_fix")
    messages = state.get("messages", [])
    
    if not proposed_fix or not proposed_fix.edits:
        print("✅ [Critic Node] PR approved automatically as no edits were required.")
        return {
            "messages": [AIMessage(name="CriticNode", content="Critic Review PASSED.\nFeedback: The code is secure and no fixes were required.")]
        }
    
    # Get the latest tool results from the messages
    tool_results = "No tool results available."
    if messages and isinstance(messages[-1], HumanMessage) and messages[-1].name == "ToolNode":
        tool_results = messages[-1].content
        
    critic_system_prompt = SystemMessage(
        content="You are a Senior React Software Engineer reviewing a security patch. "
        "Review the original PR, the proposed fix, and the syntax/linter output. "
        "IMPORTANT REACT KNOWLEDGE: React automatically sanitizes variables rendered in standard JSX (e.g. <div>{value}</div>). Do not falsely flag standard JSX data binding as an XSS risk. "
        "CRITICAL INSTRUCTION: If the proposed fix successfully removes the security vulnerabilities present in the diff and passes the syntax/linter checks, you MUST set is_passed to true. Do NOT fail the review for minor stylistic nitpicks or hallucinate vulnerabilities that are not in the diff. Only fail if a real vulnerability remains or the code is broken."
    )
    
    fix_content = proposed_fix.json() if proposed_fix else "None"
    
    evaluation_prompt = f"""
    Evaluate the following proposed security fix.
    
    PR Context:
    Title: {pr_data.get('title')}
    Diff / Changes Under Review:
    {pr_data.get('diff', pr_data.get('description', 'No diff provided.'))}
    
    Proposed Fix:
    {fix_content}
    
    Tool Results from Linter/Syntax validation:
    {tool_results}
    
    Determine if this fix is secure, valid, and passes the tooling perfectly.
    If it fails, provide specific feedback on what the primary agent needs to change.
    """
    
    critic_human_prompt = HumanMessage(content=evaluation_prompt)
    
    print("🧠 [Critic Node] Calling local LLM (Ollama) to judge the output...")
    # Enforce Critic schema output
    try:
        critic_llm = llm.with_structured_output(CriticReview)
        review: CriticReview = critic_llm.invoke([critic_system_prompt, critic_human_prompt])
    except Exception as e:
        import re, json
        raw_response = llm.invoke([critic_system_prompt, critic_human_prompt]).content
        try:
            # Look for JSON block
            match = re.search(r'\{.*\}', raw_response, re.DOTALL)
            if match:
                parsed = json.loads(match.group(0))
                is_passed = bool(parsed.get('is_passed', False))
                feedback = str(parsed.get('feedback') or parsed.get('explanation') or "No specific feedback provided.")
                review = CriticReview(is_passed=is_passed, feedback=feedback)
            else:
                # If no JSON found at all, try to infer from text
                is_passed = "PASSED" in raw_response.upper() or "PASS" in raw_response.upper()
                review = CriticReview(is_passed=is_passed, feedback=raw_response.strip())
        except Exception as inner_e:
            review = CriticReview(is_passed=False, feedback=f"Critic node fallback failed to parse LLM evaluation: {inner_e}\nRaw Response: {raw_response}")
    
    # Format the review into the conversation history
    status_str = "PASSED" if review.is_passed else "FAILED"
    print(f"🚦 [Critic Node] Verdict: {status_str}")
    
    feedback_message = AIMessage(
        name="CriticNode", 
        content=f"Critic Review {status_str}.\nFeedback: {review.feedback}"
    )
    
    # We could also use the review data to mutate state flow (e.g. setting a flag) 
    # but storing it in the messages array allows LangGraph to route based on the content.
    return {
        "messages": [feedback_message]
    }
