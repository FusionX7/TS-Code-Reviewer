import os
import ast
import subprocess
import tempfile
from typing import List

def view_file_context(file_path: str, start_line: int, end_line: int, context_padding: int = 25) -> str:
    """
    Returns the lines of a file roughly spanning from start_line to end_line,
    padded by context_padding lines before and after. Lines are 1-indexed.
    """
    if not os.path.exists(file_path):
        return f"Error: File '{file_path}' does not exist."
        
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
            
        # 1-indexed to 0-indexed translation
        start_idx = max(0, start_line - 1 - context_padding)
        end_idx = min(len(lines), end_line + context_padding)
        
        extracted_lines = lines[start_idx:end_idx]
        
        # Add line numbers to the output for better LLM context mapping
        formatted_output = []
        for i, line in enumerate(extracted_lines, start=start_idx + 1):
            formatted_output.append(f"{i:4d} | {line.rstrip()}")
            
        return "\n".join(formatted_output)
    except Exception as e:
        return f"Error reading file '{file_path}': {str(e)}"


def run_linter(code: str, language: str = "typescript", project_dir: str = None, original_file_path: str = None) -> str:
    """
    Runs a linter against the provided code by writing it to a temporary file.
    Captures and formats stdout and stderr for the LLM.
    """
    suffix = ".tsx" if language == "typescript" else ".py"
    if project_dir is not None:
        workspace_dir = project_dir if os.path.isabs(project_dir) else os.path.abspath(project_dir)
    else:
        workspace_dir = os.getcwd()
        
    if original_file_path and os.path.exists(os.path.dirname(original_file_path)):
        target_dir = os.path.dirname(original_file_path)
        base_name = os.path.splitext(os.path.basename(original_file_path))[0]
        prefix = f"{base_name}_temp_"
    else:
        target_dir = workspace_dir
        prefix = "temp_"
    
    with tempfile.NamedTemporaryFile(dir=target_dir, prefix=prefix, suffix=suffix, delete=False, mode="w", encoding="utf-8") as tmp_file:
        tmp_file.write(code)
        # print("es code:", code)
        tmp_path = tmp_file.name

    try:
        if language == "typescript":
            # Using standard npx eslint for TS
            cmd = ["npx", "--yes", "eslint", tmp_path]
        else:
            # Using flake8 (or you could adapt this for ruff)
            cmd = ["python", "-m", "flake8", tmp_path]
            
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=15,
            cwd=workspace_dir
        )
        
        # Format the output combining STDOUT and STDERR cleanly
        output = f"Linter Exit Code: {result.returncode}\n"
        if result.stdout.strip():
            output += f"--- STDOUT ---\n{result.stdout.strip()}\n"
        if result.stderr.strip():
            output += f"--- STDERR ---\n{result.stderr.strip()}\n"
        
        if result.returncode == 0 and not result.stdout.strip() and not result.stderr.strip():
            output += "No linter errors found. Code looks clean.\n"
            
        return output
        
    except subprocess.TimeoutExpired:
        return f"Linter execution timed out after 15 seconds."
    except Exception as e:
        return f"Failed to execute linter: {str(e)}"
    finally:
        # Clean up the temporary file
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def validate_syntax(code: str, language: str = "python", project_dir: str = None, original_file_path: str = None) -> str:
    """
    Validates base-level syntax to catch compilation errors early.
    For Python, it utilizes the built-in `ast.parse()`.
    """
    if language == "python":
        try:
            ast.parse(code)
            return "Syntax is valid."
        except SyntaxError as e:
            error_msg = f"SyntaxError: {e.msg} at line {e.lineno}, offset {e.offset}\n"
            if e.text:
                error_msg += f"Code: {e.text.strip()}\n"
            return error_msg
        except Exception as e:
            return f"Parsing Error: {str(e)}"
    elif language == "typescript":
        # Since ast.parse is Python-specific, we can use a quick node syntax checker for JS/TS
        # by checking if it parses with 'node -c'
        # Though the prompt explicitly mentioned utilizing `ast.parse()` in Python,
        # fallback behavior provides TS syntax check support for your system.
        if project_dir is not None:
            workspace_dir = project_dir if os.path.isabs(project_dir) else os.path.abspath(project_dir)
        else:
            workspace_dir = os.getcwd()
            
        if original_file_path and os.path.exists(os.path.dirname(original_file_path)):
            target_dir = os.path.dirname(original_file_path)
            base_name = os.path.splitext(os.path.basename(original_file_path))[0]
            prefix = f"{base_name}_temp_"
        else:
            target_dir = workspace_dir
            prefix = "temp_"
            
        with tempfile.NamedTemporaryFile(dir=target_dir, prefix=prefix, suffix=".tsx", delete=False, mode="w", encoding="utf-8") as tmp_file:
            # print("ts code:", code)
            tmp_file.write(code)
            tmp_path = tmp_file.name
            
        try:
            # node --check isn't perfect for TS specifically without un-stripping types, 
            # but standard tsc --noEmit is the equivalent TS syntax validate
            result = subprocess.run(
                ["npx", "--yes", "tsc", "--noEmit", "--skipLibCheck"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15,
                cwd=workspace_dir
            )
            if result.returncode == 0:
                return "Syntax is valid."
            else:
                return f"Syntax/Compilation Error:\n{result.stdout}\n{result.stderr}"
        except subprocess.TimeoutExpired:
            return "Syntax validation timed out after 15 seconds."
        except Exception as e:
            return f"Failed to validate TS syntax: {str(e)}"
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
    else:
        return f"Syntax validation not implemented for language: {language}"

if __name__ == "__main__":
    # Test valid python syntax
    print("Testing valid Python syntax:")
    print(validate_syntax("def hello():\n    return 'world'", language="python"))
    
    # Test invalid python syntax
    print("\nTesting invalid Python syntax:")
    print(validate_syntax("def hello() return 'world'", language="python"))
