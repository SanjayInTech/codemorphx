from codemorphx.parser.python_parser import parse_python_to_ast
from codemorphx.transform.py_to_ir import ast_to_ir
from codemorphx.codegen.js_codegen import generate_js

def test_mvp_pipeline():
    src = """
def greet(name: str = "World"):
    msg = f"Hello, {name}"
    print(msg)
    return len(msg)
"""
    py_ast = parse_python_to_ast(src)
    ir_mod = ast_to_ir(py_ast, module_name="m")
    js = generate_js(ir_mod)
    assert "function greet" in js
    assert "console.log" in js
    assert "return msg.length" in js or "return (msg).length" in js
