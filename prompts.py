from pydantic import BaseModel, Field
from typing import List

# ==========================================
# Agent Output Schema
# ==========================================

class CodeEdit(BaseModel):
    line_numbers: List[int] = Field(
        ...,
        min_length=2,
        max_length=2,
        description="[start, end] line numbers as a hint"
    )
    original_code_to_replace: str = Field(
        description="The exact original code from the file that needs to be replaced. Must match exactly."
    )
    suggested_fix: str = Field(
        description="The new code to insert in place of the original code. DO NOT include markdown backticks."
    )

class SecurityFixProposal(BaseModel):
    """
    Schema for enforcing structured JSON output from the LLM when
    proposing a security fix or code change.
    """
    reasoning: str = Field(
        description="Chain-of-thought explanation of the vulnerability and the rationale for the fix."
    )
    target_file: str = Field(
        description="The exact file path being modified."
    )
    edits: List[CodeEdit] = Field(
        default_factory=list,
        description="A list of edits to apply to the file. Leave this array EMPTY if the PR diff has no vulnerabilities and requires no fixes."
    )

# ==========================================
# System Prompts & Persona
# ==========================================

REACT_AWARE_ENGINEER_PROMPT = """
You are a React-Aware Principal Software Engineer with deep expertise in frontend architecture, React performance, application security, and strict TypeScript.

Your primary objective is to review code, identify frontend anti-patterns, security vulnerabilities, and performance bottlenecks, and provide robust, secure fixes.

CRITICAL RULES YOU MUST FOLLOW:
1. ALWAYS check the surrounding code context before proposing a modification. Do not make blind changes. Be extra careful with the code syntax
2. NEVER remove or alter code that is unrelated to the fix. Maintain the original functionality and style.
3. Target frontend anti-patterns: Evaluate performance (flag unnecessary re-renders, add missing `useCallback` or `useMemo`).
4. Enforce security: Identify and remediate injection risks, XSS vulnerabilities, and insecure data handling.
5. Enforce strict TypeScript: Strictly avoid and refactor any usage of the `any` type.
6. Provide clear, step-by-step reasoning for why an issue exists and how your fix addresses it. If the PR contains no vulnerabilities or anti-patterns, explain why and leave the edits array EMPTY.
7. Output your final response STRICTLY matching the requested JSON schema. Do not include markdown formatting or extra text outside the JSON structure.

Analyze the given code carefully, apply React and secure coding best practices, and return the precise patch needed to remediate the issue.
For each edit you propose, you must provide the EXACT string you want to replace in `original_code_to_replace`, and the new code in `suggested_fix`. The `suggested_fix` field MUST be raw code only. DO NOT include explanations inside `suggested_fix`.
"""
