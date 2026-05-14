# codemorphx/parser/js_to_ir.py
"""
Convert a JavaScript ESTree-style AST (e.g. Esprima / Acorn output) into
CodeMorphX ModuleIR.

This expects ESTree-style JSON (from esprima/acorn/babel).
It does NOT parse JS itself — see js_parser.js bridge for Node.js.

Main entry:
  parse_program(ast_dict) -> ModuleIR
"""

from typing import Any, Dict, List, Optional

from codemorphx.ir import (
    ModuleIR, FunctionDeclIR, ClassDeclIR, ParamIR,
    BlockIR, VarDeclIR, ReturnIR, ExprStmtIR, ForCIR,
    IdentIR, LiteralIR, CallIR, MemberIR, AssignIR,
    BinaryIR, TemplateIR, ExprIR, ArrayLitIR, ObjectLitIR,
    IfIR, WhileIR, BreakIR, ContinueIR, PassIR,
    DestructuringIR, LambdaIR, NullCoalesceIR
)

# --- Operator maps ---
_LOGICAL_OP_MAP = {"&&": "and", "||": "or"}
_UNARY_OP_MAP = {"!": "not", "+": "+", "-": "-", "~": "~"}
_BINOP_MAP = {
    "+": "+", "-": "-", "*": "*", "/": "/", "%": "%", "**": "**",
    "<": "<", "<=": "<=", ">": ">", ">=": ">=", "==": "==", "===": "==",
    "!=": "!=", "!==": "!=", "|": "|", "&": "&", "^": "^", "<<": "<<", ">>": ">>"
}
_COMPARE_OPS = {"in": "in", "instanceof": "instanceof"}


# === Entry ===
def parse_program(ast: Dict[str, Any], module_name: str = "<module>") -> ModuleIR:
    assert isinstance(ast, dict) and ast.get("type") == "Program"
    decls = []
    for node in ast.get("body", []):
        d = _node_to_decl(node)
        if d is None:
            continue
        if isinstance(d, list):
            decls.extend(d)
        else:
            decls.append(d)
    return ModuleIR(version="cmx-ir/js-0.2", name=module_name, decls=decls)


# === Node dispatch ===
def _node_to_decl(node: Dict[str, Any]):
    t = node.get("type")
    if t == "FunctionDeclaration":
        return _func_decl(node)
    if t == "ClassDeclaration":
        return _class_decl(node)
    if t == "VariableDeclaration":
        decls = []
        kind = node.get("kind", "var")
        for declarator in node.get("declarations", []):
            target = declarator.get("id")
            init = declarator.get("init")
            if target is None:
                continue
            if target.get("type") in ("ArrayPattern", "ObjectPattern"):
                names = _names_from_pattern(target)
                val = _expr_from_node(init) if init else LiteralIR(None)
                decls.append(DestructuringIR(names=names, value=val))
            elif target.get("type") == "Identifier":
                name = target["name"]
                init_expr = _expr_from_node(init) if init else LiteralIR(None)
                decls.append(VarDeclIR(name=name, init=init_expr, mutable=(kind != "const")))
            else:
                decls.append(ExprStmtIR(expr=AssignIR(left=_expr_from_node(target),
                                                     right=_expr_from_node(init))))
        return decls
    if t == "ExpressionStatement":
        return ExprStmtIR(expr=_expr_from_node(node.get("expression")))
    if t == "ReturnStatement":
        return ReturnIR(expr=_expr_from_node(node.get("argument")))
    if t == "IfStatement":
        test = _expr_from_node(node.get("test"))
        then_block = _block_from_node(node.get("consequent"))
        else_block = _block_from_node(node.get("alternate")) if node.get("alternate") else None
        return IfIR(cond=test, then=then_block, else_=else_block)
    if t == "WhileStatement":
        return WhileIR(cond=_expr_from_node(node.get("test")), body=_block_from_node(node.get("body")))
    if t == "ForStatement":
        return _for_from_node(node)
    if t == "BreakStatement":
        return BreakIR()
    if t == "ContinueStatement":
        return ContinueIR()
    if t == "EmptyStatement":
        return PassIR()
    return None


# === Function/Class ===
def _func_decl(node: Dict[str, Any]) -> FunctionDeclIR:
    name = node.get("id", {}).get("name") if node.get("id") else "<anon>"
    params = []
    for p in node.get("params", []):
        if p.get("type") == "AssignmentPattern":
            pname = p["left"]["name"]
            default = _expr_from_node(p.get("right"))
            params.append(ParamIR(name=pname, default=default, type=None))
        elif p.get("type") == "Identifier":
            params.append(ParamIR(name=p["name"], default=None, type=None))
        else:
            params.append(ParamIR(name=_pattern_to_name(p), default=None, type=None))
    body_block = _block_from_node(node.get("body"))
    return FunctionDeclIR(name=name, params=params, body=body_block)


def _class_decl(node: Dict[str, Any]) -> ClassDeclIR:
    name = node.get("id", {}).get("name") if node.get("id") else "<anon>"
    methods, fields = [], []
    for el in node.get("body", {}).get("body", []):
        if el.get("type") == "MethodDefinition":
            key = el.get("key")
            mname = key.get("name") if key else "<anon>"
            fn = el.get("value")
            if fn and fn.get("type") in ("FunctionExpression", "ArrowFunctionExpression"):
                fd = _func_decl(fn)
                fd.name = "__init__" if mname == "constructor" else mname
                methods.append(fd)
        elif el.get("type") in ("ClassProperty", "PropertyDefinition"):
            key = el.get("key")
            if key and key.get("type") == "Identifier":
                fields.append(VarDeclIR(name=key["name"], init=_expr_from_node(el.get("value"))))
    return ClassDeclIR(name=name, fields=fields, methods=methods)


def _block_from_node(node: Optional[Dict[str, Any]]) -> BlockIR:
    if node is None:
        return BlockIR(stmts=[])
    if node.get("type") == "BlockStatement":
        stmts = []
        for st in node.get("body", []):
            d = _node_to_decl(st)
            if d is None:
                continue
            if isinstance(d, list):
                stmts.extend(d)
            else:
                stmts.append(d)
        return BlockIR(stmts=stmts)
    s = _node_to_decl(node)
    return BlockIR(stmts=[s] if s else [])


# === ForStatement ===
def _for_from_node(node: Dict[str, Any]) -> ForCIR:
    init_node, test_node, update_node = node.get("init"), node.get("test"), node.get("update")
    if init_node is None:
        init_stmt = ExprStmtIR(expr=LiteralIR(None))
    elif init_node.get("type") == "VariableDeclaration":
        decls = _node_to_decl(init_node)
        init_stmt = decls[0] if decls and isinstance(decls[0], VarDeclIR) else ExprStmtIR(expr=LiteralIR(None))
    else:
        init_stmt = ExprStmtIR(expr=_expr_from_node(init_node))
    cond = _expr_from_node(test_node) if test_node else LiteralIR(True)
    step_expr = _expr_from_node(update_node) if update_node else LiteralIR(None)
    return ForCIR(init=init_stmt, cond=cond, step=step_expr, body=_block_from_node(node.get("body")))


# === Expressions ===
def _expr_from_node(node: Optional[Dict[str, Any]]) -> ExprIR:
    return _expr(node) if node else LiteralIR(None)


def _expr(node: Dict[str, Any]) -> ExprIR:
    t = node.get("type")
    if t == "Identifier":
        return IdentIR(node["name"])
    if t == "Literal":
        return LiteralIR(node.get("value"))
    if t == "ThisExpression":
        return IdentIR("self")

    if t == "BinaryExpression":
        return _BINOP_OR_COMPARE(node["operator"], _expr(node["left"]), _expr(node["right"]))
    if t == "LogicalExpression":
        return BinaryIR(left=_expr(node["left"]),
                        op=_LOGICAL_OP_MAP.get(node["operator"], node["operator"]),
                        right=_expr(node["right"]))
    if t == "UnaryExpression":
        op = _UNARY_OP_MAP.get(node["operator"], "not")
        return BinaryIR(left=LiteralIR(None), op=op, right=_expr(node["argument"]))

    if t == "AssignmentExpression":
        left, right, op = _expr(node["left"]), _expr(node["right"]), node.get("operator", "=")
        if op == "=":
            return AssignIR(left=left, right=right, op="=")
        simple_op = op[:-1] if op.endswith("=") else op
        return AssignIR(left=left,
                        right=BinaryIR(left=left, op=_BINOP_MAP.get(simple_op, simple_op), right=right),
                        op="=")

    if t == "UpdateExpression":
        arg, op = _expr(node["argument"]), node["operator"]
        if op == "++":
            return AssignIR(left=arg, right=BinaryIR(left=arg, op="+", right=LiteralIR(1)), op="=")
        if op == "--":
            return AssignIR(left=arg, right=BinaryIR(left=arg, op="-", right=LiteralIR(1)), op="=")

    if t == "CallExpression":
        return CallIR(callee=_expr(node["callee"]),
                      args=[_expr(a) for a in node.get("arguments", [])])

    if t == "NewExpression":
        callee = node["callee"]
        if callee.get("type") == "Identifier" and callee.get("name") == "Set":
            # Map new Set(...) to special IdentIR("NewSet")
            return CallIR(callee=IdentIR("NewSet"), args=[_expr(a) for a in node.get("arguments", [])])
        return CallIR(callee=_expr(callee), args=[_expr(a) for a in node.get("arguments", [])])

    if t == "MemberExpression":
        obj = _expr(node["object"])
        if node.get("computed"):
            return MemberIR(obj=obj, prop=_expr(node["property"]), computed=True)
        else:
            pname = node["property"]["name"] if node["property"]["type"] == "Identifier" else str(node["property"])
            return MemberIR(obj=obj, prop=pname, computed=False)

    if t == "ArrayExpression":
        return ArrayLitIR(elements=[_expr(e) if e else LiteralIR(None) for e in node.get("elements", [])])
    if t == "ObjectExpression":
        props = []
        for p in node.get("properties", []):
            k_node = p["key"]
            key = k_node.get("name") if k_node.get("type") == "Identifier" else k_node.get("value")
            props.append((key, _expr(p["value"])))
        return ObjectLitIR(props=props)
    if t == "TemplateLiteral":
        parts = []
        for i, quasi in enumerate(node.get("quasis", [])):
            raw = quasi.get("value", {}).get("cooked", "")
            if raw:
                parts.append(raw)
            if i < len(node.get("expressions", [])):
                parts.append(_expr(node["expressions"][i]))
        return TemplateIR(parts=parts)

    if t == "ConditionalExpression":
        # cond ? a : b
        return NullCoalesceIR(left=_expr(node["consequent"]),
                              right=_expr(node["alternate"]))

    if t == "SequenceExpression":
        exprs = node.get("expressions", [])
        return _expr(exprs[-1]) if exprs else LiteralIR(None)

    if t in ("ArrowFunctionExpression", "FunctionExpression"):
        params = []
        for p in node.get("params", []):
            if p["type"] == "Identifier":
                params.append(p["name"])
        body_node = node.get("body")
        if body_node.get("type") == "BlockStatement":
            body = _block_from_node(body_node)
            return FunctionDeclIR(name="<lambda>", params=[ParamIR(n, None, None) for n in params], body=body)
        else:
            # expression body
            return LambdaIR(params=params, body_expr=_expr(body_node))

    return LiteralIR(None)


def _BINOP_OR_COMPARE(op: str, left: ExprIR, right: ExprIR) -> ExprIR:
    if op in _BINOP_MAP:
        return BinaryIR(left=left, op=_BINOP_MAP[op], right=right)
    if op in _COMPARE_OPS:
        return BinaryIR(left=left, op=_COMPARE_OPS[op], right=right)
    return BinaryIR(left=left, op=op, right=right)


# === Destructuring ===
def _names_from_pattern(pat: Dict[str, Any]) -> List[str]:
    if pat is None:
        return []
    t = pat["type"]
    if t == "ArrayPattern":
        names = []
        for el in pat.get("elements", []):
            if el is None:
                names.append("_")
            elif el["type"] == "Identifier":
                names.append(el["name"])
            else:
                names.append(_pattern_to_name(el))
        return names
    if t == "ObjectPattern":
        names = []
        for prop in pat.get("properties", []):
            val = prop.get("value")
            if val and val["type"] == "Identifier":
                names.append(val["name"])
            elif prop.get("key") and prop["key"]["type"] == "Identifier":
                names.append(prop["key"]["name"])
            else:
                names.append(_pattern_to_name(prop))
        return names
    if t == "Identifier":
        return [pat["name"]]
    return []


def _pattern_to_name(pat: Dict[str, Any]) -> str:
    if pat is None:
        return "_"
    if pat.get("type") == "Identifier":
        return pat["name"]
    if pat.get("type") in ("ArrayPattern", "ObjectPattern"):
        for el in (pat.get("elements") or []) + (pat.get("properties") or []):
            if isinstance(el, dict) and el.get("type") == "Identifier":
                return el["name"]
    return "_"
