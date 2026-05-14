# codemorphx/transform/c_to_ir.py
"""
C -> CodeMorphX IR transformer using pycparser.

Features:
 - Parse C source (or accept pycparser AST) and produce ModuleIR
 - Support: functions, global variable declarations, struct declarations,
   simple typedefs, function calls, binary/unary ops, array subscripts,
   struct field access, pointer address-of (&) and dereference (*),
   if/while/for, return, break, continue, expression statements.
 - Pointer operations are represented using CallIR(callee=IdentIR('DEREF') / 'ADDR', args=[...])
   so downstream codegen can decide how to render them.
"""

from typing import Optional, List, Union
from pathlib import Path

# Try to import pycparser, provide helpful error if missing
try:
    from pycparser import c_parser, c_ast
except Exception as e:
    raise ImportError(
        "pycparser is required for C -> IR transformation. Install it with:\n\n"
        "    pip install pycparser\n"
    ) from e

from codemorphx.ir import (
    ModuleIR, FunctionDeclIR, ClassDeclIR, ParamIR,
    BlockIR, VarDeclIR, ReturnIR, ExprStmtIR, ForCIR,
    IdentIR, LiteralIR, CallIR, MemberIR, AssignIR,
    BinaryIR, TemplateIR, ExprIR, ArrayLitIR, ObjectLitIR,
    IfIR, WhileIR, BreakIR, ContinueIR, PassIR,SwitchIR
)

CMX_VERSION = "cmx-ir/c-0.1"


# ---------------------------
# Helpers to read/parse C
# ---------------------------
_parser = c_parser.CParser()


def parse_c_source(src: str) -> c_ast.FileAST:
    """Parse C source string into pycparser AST (FileAST)."""
    # pycparser expects a full translation unit. If the source is a fragment,
    # pycparser may raise; leave error to the caller with context.
    return _parser.parse(src)


# ---------------------------
# Top-level transform entry
# ---------------------------
def transform(tree: Union[c_ast.FileAST, str], module_name: str = "<module>") -> ModuleIR:
    """
    Convert a pycparser FileAST OR a C source string to ModuleIR.
    """
    if isinstance(tree, str):
        # treat as source string
        file_ast = parse_c_source(tree)
    else:
        file_ast = tree

    if not isinstance(file_ast, c_ast.FileAST):
        raise TypeError(f"Expected pycparser.c_ast.FileAST or source string, got {type(tree)}")

    decls = []
    for ext in getattr(file_ast, "ext", []) or []:
        conv = _top_level_ext_to_ir(ext)
        if conv is None:
            continue
        if isinstance(conv, list):
            decls.extend(conv)
        else:
            decls.append(conv)

    return ModuleIR(version=CMX_VERSION, name=module_name, decls=decls)


# ---------------------------
# Top-level translation
# ---------------------------
def _top_level_ext_to_ir(node):
    """Translate top-level external declarations (Decl, FuncDef, Typedef, etc)."""
    if isinstance(node, c_ast.FuncDef):
        return _funcdef_to_ir(node)
    if isinstance(node, c_ast.Decl):
        # Could be global var or struct/typedef
        # Struct/union declarations => ClassDeclIR
        t = node.type
        if isinstance(t, c_ast.Struct):
            return _struct_to_ir(node, t)
        # Function prototypes (Decl with FuncDecl but no body) -> ignore or create stub
        if isinstance(t, c_ast.FuncDecl) and node.name:
            # create a FunctionDeclIR with empty body (prototype)
            params = []
            if t.args and t.args.params:
                for p in t.args.params:
                    pname = getattr(p, "name", None) or "arg"
                    params.append(ParamIR(name=pname, default=None, type=None))
            return FunctionDeclIR(name=node.name, params=params, body=BlockIR(stmts=[]))
        # Global variable
        return _global_decl_to_ir(node)
    if isinstance(node, c_ast.Typedef):
        # For simplicity, ignore typedefs -- they rarely affect IR generation here
        return None
    # other nodes: ignore for now
    return None


def _struct_to_ir(decl_node: c_ast.Decl, struct_node: c_ast.Struct):
    """Create a ClassDeclIR for a struct declaration."""
    # name can be in decl_node.name or struct_node.name
    name = decl_node.name or struct_node.name or "anon_struct"
    fields = []
    # struct_node.decls may be None (empty struct)
    for m in struct_node.decls or []:
        if isinstance(m, c_ast.Decl):
            fname = m.name
            if m.init is not None:
                finit = _expr(m.init)
            else:
                finit = LiteralIR(None)
            fields.append(VarDeclIR(name=fname, init=finit, mutable=True))
    return ClassDeclIR(name=name, fields=fields, methods=[])


def _global_decl_to_ir(node: c_ast.Decl):
    """Convert a top-level Decl to VarDeclIR or more complex representation."""
    name = node.name
    if node.init is not None:
        init_expr = _expr(node.init)
    else:
        init_expr = LiteralIR(None)
    return VarDeclIR(name=name, init=init_expr, mutable=True)


# ---------------------------
# Functions
# ---------------------------
def _funcdef_to_ir(node: c_ast.FuncDef) -> FunctionDeclIR:
    """
    Convert a pycparser FuncDef to FunctionDeclIR.
    node.decl is the Decl with a FuncDecl type.
    """
    decl = node.decl
    func_type = decl.type
    params = []
    if isinstance(func_type, c_ast.FuncDecl) and func_type.args and func_type.args.params:
        for p in func_type.args.params:
            # p is a c_ast.Decl for parameter
            pname = getattr(p, "name", None) or "arg"
            params.append(ParamIR(name=pname, default=None, type=None))

    # Convert body compound statements
    body_block = _compound_to_block(node.body)
    return FunctionDeclIR(name=decl.name, params=params, body=body_block)


# ---------------------------
# Statements
# ---------------------------
def _compound_to_block(cnode: c_ast.Compound) -> BlockIR:
    stmts = []
    for item in cnode.block_items or []:
        s = _stmt(item)
        if s is None:
            continue
        if isinstance(s, list):
            stmts.extend(s)
        else:
            stmts.append(s)
    return BlockIR(stmts=stmts)


def _stmt(node):
    """Convert statement nodes to IR statements."""
    if node is None:
        return None

    if isinstance(node, c_ast.Switch):
        cond = _expr(node.cond)
        cases = []
        for item in node.stmt.block_items or []:
            if isinstance(item, c_ast.Case):
                case_val = _expr(item.expr)
                body = _single_or_block(c_ast.Compound(block_items=item.stmts))
                cases.append(("case", case_val, body))
            elif isinstance(item, c_ast.Default):
                body = _single_or_block(c_ast.Compound(block_items=item.stmts))
                cases.append(("default", None, body))
        return SwitchIR(cond=cond, cases=cases)

    # Declaration (local)
    if isinstance(node, c_ast.Decl):
        name = node.name
        init = _expr(node.init) if node.init is not None else LiteralIR(None)
        return VarDeclIR(name=name, init=init, mutable=True)

    # Expression statement
    if isinstance(node, c_ast.ExprList):
        # treat as a sequence of expressions
        exprs = []
        for e in node.exprs:
            exprs.append(ExprStmtIR(expr=_expr(e)))
        return exprs

    if isinstance(node, c_ast.FuncCall):
        return ExprStmtIR(expr=_expr(node))

    if isinstance(node, c_ast.Constant) or isinstance(node, c_ast.ID) or isinstance(node, c_ast.Assignment):
        return ExprStmtIR(expr=_expr(node))

    if isinstance(node, c_ast.Assignment):
        # Produce an AssignIR wrapped in ExprStmtIR
        left = _expr(node.lvalue)
        right = _expr(node.rvalue)
        op = getattr(node, "op", "=")
        # pycparser op like '=', '+=', '-='
        assign = AssignIR(left=left, right=right, op=op)
        return ExprStmtIR(expr=assign)

    if isinstance(node, c_ast.Return):
        return ReturnIR(expr=_expr(node.expr) if node.expr is not None else None)

    if isinstance(node, c_ast.If):
        cond = _expr(node.cond)
        then_block = _single_or_block(node.iftrue)
        else_block = _single_or_block(node.iffalse) if node.iffalse is not None else None
        return IfIR(cond=cond, then=then_block, else_=else_block)

    if isinstance(node, c_ast.While):
        cond = _expr(node.cond)
        body = _single_or_block(node.stmt)
        return WhileIR(cond=cond, body=body)

    if isinstance(node, c_ast.DoWhile):
        # represent do-while as while with post-check: We'll emit as while True: body; if not cond: break
        cond = _expr(node.cond)
        body = _single_or_block(node.stmt)
        # create body with appended condition-check -> translated at codegen time; here return WhileIR with cond True as placeholder
        # Simpler: return WhileIR(cond=LiteralIR(True), body=body) and attach a trailing conditional break as statement
        # We'll append a Break-check inside the body
        check_stmt = IfIR(cond=BinaryIR(left=LiteralIR(None), op="not", right=cond),
                          then=BlockIR(stmts=[BreakIR()]),
                          else_=None)
        # append check to body
        body.stmts.append(check_stmt)
        return WhileIR(cond=LiteralIR(True), body=body)

    if isinstance(node, c_ast.For):
        # Try to map to ForCIR if possible
        init = _for_init_to_ir(node.init)
        cond = _expr(node.cond) if node.cond is not None else LiteralIR(True)
        step = _expr(node.next) if node.next is not None else LiteralIR(None)
        body = _single_or_block(node.stmt)
        return ForCIR(init=init, cond=cond, step=step, body=body)

    if isinstance(node, c_ast.Break):
        return BreakIR()
    if isinstance(node, c_ast.Continue):
        return ContinueIR()
    if isinstance(node, c_ast.Compound):
        return _compound_to_block(node)
    if isinstance(node, c_ast.Label):
        # ignore label, output the inner statement
        return _stmt(node.stmt)

    # Fallback: expression statement
    # Many nodes (BinaryOp, UnaryOp, ArrayRef etc.) are expressions — wrap them as statement
    try:
        if isinstance(node, (c_ast.BinaryOp, c_ast.UnaryOp, c_ast.StructRef, c_ast.ArrayRef, c_ast.ID, c_ast.Constant, c_ast.FuncCall)):
            return ExprStmtIR(expr=_expr(node))
    except Exception:
        pass

    # Unknown / unhandled
    return None


def _single_or_block(node) -> BlockIR:
    """Return a BlockIR for either a single statement node or a Compound node."""
    if node is None:
        return BlockIR(stmts=[])
    if isinstance(node, c_ast.Compound):
        return _compound_to_block(node)
    s = _stmt(node)
    if isinstance(s, list):
        return BlockIR(stmts=s)
    if s is None:
        return BlockIR(stmts=[])
    return BlockIR(stmts=[s])


def _for_init_to_ir(init_node):
    """Map a for-init (which can be Decl, Assignment, or Expr) into something usable for ForCIR.init"""
    if init_node is None:
        return LiteralIR(None)
    if isinstance(init_node, c_ast.Decl):
        # local declaration inside for init
        name = init_node.name
        init_expr = _expr(init_node.init) if init_node.init is not None else LiteralIR(None)
        return VarDeclIR(name=name, init=init_expr, mutable=True)
    # if it's an assignment or expression
    if isinstance(init_node, c_ast.Assignment):
        left = _expr(init_node.lvalue)
        right = _expr(init_node.rvalue)
        return AssignIR(left=left, right=right, op=getattr(init_node, "op", "="))
    # fallback expression
    return ExprStmtIR(expr=_expr(init_node))


# ---------------------------
# Expressions
# ---------------------------
def _expr(node) -> ExprIR:
    """Convert expressions (pycparser nodes) to ExprIR."""
    if node is None:
        return LiteralIR(None)

    # Identifier
    if isinstance(node, c_ast.ID):
        return IdentIR(node.name)

    # Constant: node.value is string like '123', "'a'", '3.14'
    if isinstance(node, c_ast.Constant):
        raw = node.value
        # handle character literals 'a' and string literals "..."
        if raw.startswith("'") and raw.endswith("'") and len(raw) >= 2:
            # Char literal -> string of length 1
            val = raw[1:-1]
            return LiteralIR(val)
        if raw.startswith('"') and raw.endswith('"'):
            return LiteralIR(raw[1:-1])
        # try int
        try:
            if raw.startswith("0x") or raw.startswith("0X"):
                return LiteralIR(int(raw, 16))
            if "." in raw or "e" in raw or "E" in raw:
                return LiteralIR(float(raw))
            return LiteralIR(int(raw))
        except Exception:
            # fallback to string
            return LiteralIR(raw)

    # Binary operation
    if isinstance(node, c_ast.BinaryOp):
        left = _expr(node.left)
        right = _expr(node.right)
        op = _map_c_binop(node.op)
        return BinaryIR(left=left, op=op, right=right)

    # Assignment (pycparser has c_ast.Assignment separate from BinaryOp)
    if isinstance(node, c_ast.Assignment):
        left = _expr(node.lvalue)
        right = _expr(node.rvalue)
        op = getattr(node, "op", "=")
        return AssignIR(left=left, right=right, op=op)

    # Unary operation (including & / * / ! / -)
    if isinstance(node, c_ast.UnaryOp):
        op = node.op
        expr = node.expr
        # address-of
        if op == "&":
            return CallIR(callee=IdentIR("ADDR"), args=[_expr(expr)])
        # dereference
        if op == "*":
            return CallIR(callee=IdentIR("DEREF"), args=[_expr(expr)])
        # logical not
        if op == "!":
            return BinaryIR(left=LiteralIR(None), op="not", right=_expr(expr))
        # unary minus or plus
        if op == "-":
            return BinaryIR(left=LiteralIR(None), op="-", right=_expr(expr))
        if op == "+":
            return BinaryIR(left=LiteralIR(None), op="+", right=_expr(expr))
        # sizeof -> function-like
        if op == "sizeof":
            return CallIR(callee=IdentIR("sizeof"), args=[_expr(expr)])
        # postfix increment/decrement handled as op strings like 'p++' or 'p--' sometimes
        if op in ("p++", "p--", "++", "--"):
            # represent as call to INC/DEC for IR purposes
            callee = IdentIR("INC") if "++" in op else IdentIR("DEC")
            return CallIR(callee=callee, args=[_expr(expr)])
        # fallback to expression
        return BinaryIR(left=LiteralIR(None), op=op, right=_expr(expr))

    # Function call
    if isinstance(node, c_ast.FuncCall):
        callee = _expr(node.name)
        args = []
        if node.args:
            # node.args can be ExprList or single expr depending on parse
            if isinstance(node.args, c_ast.ExprList):
                args = [_expr(a) for a in node.args.exprs]
            else:
                args = [_expr(node.args)]
        return CallIR(callee=callee, args=args)

    # Array reference: name[subs]
    if isinstance(node, c_ast.ArrayRef):
        arr = _expr(node.name)
        idx = _expr(node.subscript)
        return MemberIR(obj=arr, prop=idx, computed=True)

    # Struct field access: node.name '.' node.field  OR pointer access '->'
    if isinstance(node, c_ast.StructRef):
        # node.name can itself be an expression
        obj = _expr(node.name)
        field = node.field.name if isinstance(node.field, c_ast.ID) else _expr(node.field)
        # treat both '.' and '->' similarly in the IR; codegen may need to deref for '->'
        return MemberIR(obj=obj, prop=field, computed=False)

    # Ternary / conditional operator: (cond ? iftrue : iffalse)
    if isinstance(node, c_ast.TernaryOp) or getattr(node, "__class__", None).__name__ == "TernaryOp":
        # pycparser older versions use c_ast.TernaryOp, newer names may differ; handle generically
        # Node fields are typically .cond, .iftrue, .iffalse
        cond = _expr(getattr(node, "cond", None) or getattr(node, "condexpr", None))
        iftrue = _expr(getattr(node, "iftrue", None) or getattr(node, "true", None))
        iffalse = _expr(getattr(node, "iffalse", None) or getattr(node, "false", None))
        # Represent ternary as a CallIR 'TERNARY' to keep structure
        return CallIR(callee=IdentIR("TERNARY"), args=[cond, iftrue, iffalse])

    # Cast (C style) -> just emit inner expression (type info lost)
    if isinstance(node, c_ast.Cast):
        return _expr(node.expr)

    # Parentheses / expr statement container
    if isinstance(node, c_ast.ExprList):
        # return last expression
        if node.exprs:
            return _expr(node.exprs[-1])
        return LiteralIR(None)
        # Init list (e.g. int arr[3] = {1,2,3}; )
        # Init list (e.g. int arr[3] = {1,2,3}; or struct init {val1, val2, ...})
       # Init list (e.g. int arr[3] = {1,2,3}; or struct init {val1, val2, ...})
    if isinstance(node, c_ast.InitList):
        elements = [_expr(e) for e in node.exprs or []]

        # Detect struct initializer: parent Decl with Struct type
        parent = getattr(node, "parent", None)
        if parent is not None and isinstance(parent, c_ast.InitList):
            # nested InitList → just return array
            return ArrayLitIR(elements=elements)

        parent_decl = getattr(node, "parent", None)
        if parent_decl is not None and isinstance(getattr(parent_decl, "type", None), c_ast.TypeDecl):
            t = parent_decl.type
            if isinstance(getattr(t, "type", None), c_ast.Struct):
                struct_node = t.type
                field_names = [m.name for m in (struct_node.decls or [])]
                if len(field_names) == len(elements):
                    props = list(zip(field_names, elements))
                    return ObjectLitIR(props=props)

        # Fallback: plain array literal
        return ArrayLitIR(elements=elements)


    # Default fallback: return None literal
    return LiteralIR(None)


def _map_c_binop(op: str) -> str:
    """Map C binary operator tokens to IR-friendly op strings."""
    # Many map straight through
    mapping = {
        "==": "==", "!=": "!=", "<": "<", "<=": "<=", ">": ">", ">=": ">=",
        "+": "+", "-": "-", "*": "*", "/": "/", "%": "%", "<<": "<<", ">>": ">>",
        "|": "|", "&": "&", "^": "^",
        "&&": "and", "||": "or",
        # pointer comparisons and others are left as-is
    }
    return mapping.get(op, op)


# ---------------------------
# Utility / debugging helpers
# ---------------------------
def _node_to_src_loc(node) -> str:
    """Return a friendly location string for a pycparser node (if available)."""
    coord = getattr(node, "coord", None)
    return f"{coord}" if coord is not None else "<unknown>"

