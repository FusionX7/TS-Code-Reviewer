import tree_sitter_typescript as tsts
from tree_sitter import Language, Parser
from typing import List, Dict, Any, Optional

# Setup the Language and Parser for TypeScript
TS_LANGUAGE = Language(tsts.language_tsx())
parser = Parser(TS_LANGUAGE)

def extract_dependencies(node) -> List[str]:
    """
    Naively extract dependencies (function/method calls) from a node's subtree.
    """
    deps = set()
    if node.type == "call_expression":
        # Extract the name of the function or method being called
        function_node = node.child_by_field_name("function")
        if function_node:
            if function_node.type == "identifier":
                deps.add(function_node.text.decode("utf8"))
            elif function_node.type == "member_expression":
                property_node = function_node.child_by_field_name("property")
                if property_node and property_node.type == "property_identifier":
                    deps.add(property_node.text.decode("utf8"))
            
    for child in node.children:
        deps.update(extract_dependencies(child))
        
    return sorted(list(deps))

def chunk_ast(file_path: str, code: str) -> List[Dict[str, Any]]:
    """
    Parse TypeScript code and extract meaningful chunks (classes and functions),
    along with their metadata.
    """
    code_bytes = code.encode("utf8")
    tree = parser.parse(code_bytes)
    
    chunks = []
    
    def traverse(node, current_class: Optional[str] = None):
        if node.type == "class_declaration":
            # Extract class name
            name_node = node.child_by_field_name("name")
            class_name = name_node.text.decode("utf8") if name_node else "AnonymousClass"
            
            # Start and end lines are 0-indexed in tree_sitter, so add 1
            chunks.append({
                "file_path": file_path,
                "parent_class": None,
                "dependencies": extract_dependencies(node),
                "line_start": node.start_point.row + 1,
                "line_end": node.end_point.row + 1,
                "type": "class_definition",
                "name": class_name,
                "code": node.text.decode("utf8")
            })
            
            # Traverse into the class body with current_class context
            body_node = node.child_by_field_name("body")
            if body_node:
                for child in body_node.children:
                    traverse(child, current_class=class_name)

        elif node.type in ("function_declaration", "method_definition"):
            name_node = node.child_by_field_name("name")
            func_name = name_node.text.decode("utf8") if name_node else "AnonymousFunction"
            
            chunks.append({
                "file_path": file_path,
                "parent_class": current_class,
                "dependencies": extract_dependencies(node),
                "line_start": node.start_point.row + 1,
                "line_end": node.end_point.row + 1,
                "type": "function_definition",
                "name": func_name,
                "code": node.text.decode("utf8")
            })
            
            # Keep traversing down in case of nested functions inside this block
            for child in node.children:
                traverse(child, current_class)
                
        elif node.type == "lexical_declaration" or node.type == "variable_declaration":
            # For arrow functions: const myFunc = () => {}
            for child in node.children:
                if child.type == "variable_declarator":
                    val_node = child.child_by_field_name("value")
                    if val_node and val_node.type == "arrow_function":
                        name_node = child.child_by_field_name("name")
                        func_name = name_node.text.decode("utf8") if name_node else "AnonymousArrow"
                        
                        chunks.append({
                            "file_path": file_path,
                            "parent_class": current_class,
                            "dependencies": extract_dependencies(val_node),
                            "line_start": child.start_point.row + 1,
                            "line_end": child.end_point.row + 1,
                            "type": "function_definition",
                            "name": func_name,
                            "code": child.text.decode("utf8")
                        })
                        # Traverse inner nodes if needed
                        for arrow_child in val_node.children:
                            traverse(arrow_child, current_class)
                    else:
                        traverse(child, current_class)
                else:
                    traverse(child, current_class)
        else:
            for child in node.children:
                traverse(child, current_class)

    traverse(tree.root_node)
    return chunks

def chunk_markdown(file_path: str, content: str) -> List[Dict[str, Any]]:
    """
    Naively chunk a markdown file into smaller sections.
    """
    chunks = []
    lines = content.splitlines()
    
    current_chunk = []
    start_line = 1
    
    for i, line in enumerate(lines):
        current_chunk.append(line)
        # Split chunks roughly every 40 lines, or at a heading if we are past 20 lines
        if len(current_chunk) >= 40 or (len(current_chunk) > 20 and line.startswith("#")):
            chunks.append({
                "file_path": file_path,
                "parent_class": None,
                "dependencies": [],
                "line_start": start_line,
                "line_end": start_line + len(current_chunk) - 1,
                "type": "documentation",
                "name": f"Section {start_line}-{start_line + len(current_chunk) - 1}",
                "code": "\n".join(current_chunk)
            })
            start_line = start_line + len(current_chunk)
            current_chunk = []
            
    if current_chunk:
        chunks.append({
            "file_path": file_path,
            "parent_class": None,
            "dependencies": [],
            "line_start": start_line,
            "line_end": start_line + len(current_chunk) - 1,
            "type": "documentation",
            "name": f"Section {start_line}-{start_line + len(current_chunk) - 1}",
            "code": "\n".join(current_chunk)
        })
        
    return chunks

# Test chunker when run directly
if __name__ == "__main__":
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

    const helper = () => {
        return Math.random();
    };

    function process() {
        helper();
    }
    '''
    
    res = chunk_ast("sample.ts", sample_ts)
    import json
    print(json.dumps(res, indent=2))
