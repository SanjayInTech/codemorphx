"""
python_parser.py

Parse Python source into a ModuleIR using the project's IR dataclasses.

Usage:
    from codemorphx.parser.python_parser import parse
    tree_ir = parse(python_source_code_str)
"""
import ast
from typing import List, Optional, Union

from codemorphx.ir import (
    ModuleIR, ImportDeclIR, FunctionDeclIR, ClassDeclIR, ParamIR,
    BlockIR, ExprStmtIR, ReturnIR, IfIR, WhileIR, ForCIR, VarDeclIR,
    TryIR, IdentIR, LiteralIR, CallIR, MemberIR, AssignIR, BinaryIR,
    ArrayLitIR, ObjectLitIR, TemplateIR, NullCoalesceIR, ExprIR, StmtIR,
    BreakIR, ContinueIR, PassIR, LambdaIR
)

# ---- Operator maps ----
_BINOP_MAP = {
    ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Mod: "%",
    ast.Pow: "**", ast.FloorDiv: "//", ast.BitOr: "|", ast.BitAnd: "&",
    ast.LShift: "<<", ast.RShift: ">>", ast.BitXor: "^"
}
_COMPARE_MAP = {
    ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=",
    ast.Gt: ">", ast.GtE: ">=", ast.In: "in", ast.NotIn: "not in",
    ast.Is: "is", ast.IsNot: "is not"
}
_BOOL_OP_MAP = {ast.And: "and", ast.Or: "or"}
_UNARY_OP_MAP = {ast.UAdd: "+", ast.USub: "-", ast.Not: "not", ast.Invert: "~"}

def _binop_to_str(op): return _BINOP_MAP.get(type(op), "?")
def _cmpop_to_str(op): return _COMPARE_MAP.get(type(op), "?")
def _boolop_to_str(op): return _BOOL_OP_MAP.get(type(op), "?")
def _unaryop_to_str(op): return _UNARY_OP_MAP.get(type(op), "?")


# ---- Entry ----
def parse(source: str) -> ModuleIR:
    py_ast = ast.parse(source)
    return _module_from_ast(py_ast)


# ---- Module ----
def _module_from_ast(module_node: ast.Module) -> ModuleIR:
    m = ModuleIR(name="<module>")
    decls: List = []
    for node in module_node.body:
        ir = _node_to_decl(node)
        if ir is None: continue
        decls.extend(ir) if isinstance(ir, list) else decls.append(ir)
    m.decls = decls
    return m


# ---- Top-level nodes ----
def _node_to_decl(node):
    if isinstance(node, ast.FunctionDef):
        return _functiondef_to_ir(node)
    if isinstance(node, ast.AsyncFunctionDef):
        return _functiondef_to_ir(node, is_async=True)
    if isinstance(node, ast.ClassDef):
        return _classdef_to_ir(node)
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return _import_to_ir(node)
    if isinstance(node, ast.Assign):
        val = _expr_from_ast(node.value) if node.value else LiteralIR(None)
        out = []
        for t in node.targets:
            if isinstance(t, ast.Name):
                out.append(VarDeclIR(name=t.id, init=val, mutable=True))
            else:
                out.append(ExprStmtIR(expr=AssignIR(left=_expr_from_ast(t), right=val)))
        return out
    if isinstance(node, ast.Expr):
        return ExprStmtIR(expr=_expr_from_ast(node.value))
    if isinstance(node, ast.Return):
        return ReturnIR(expr=_expr_from_ast(node.value) if node.value else None)
    if isinstance(node, ast.If):
        return _if_to_ir(node)
    if isinstance(node, ast.While):
        return WhileIR(cond=_expr_from_ast(node.test), body=_block_from_list(node.body))
    if isinstance(node, ast.For):
        return _for_to_ir(node)
    if isinstance(node, ast.Try):
        return _try_to_ir(node)
    return None


# ---- Import ----
def _import_to_ir(node):
    if isinstance(node, ast.ImportFrom):
        src = "." * (node.level or 0) + (node.module or "")
    else:
        src = ""
    specs = [{"local": a.asname or a.name, "imported": a.name, "typeOnly": False} for a in node.names]
    return ImportDeclIR(source=src, specs=specs)


# ---- Function / Class ----
def _functiondef_to_ir(node, is_async=False):
    defaults = list(node.args.defaults or [])
    num_defaults = len(defaults)
    total = len(node.args.args)
    params = []
    for i, arg in enumerate(node.args.args):
        default = None
        def_idx = i - (total - num_defaults)
        if def_idx >= 0:
            default = _expr_from_ast(defaults[def_idx])
        params.append(ParamIR(name=arg.arg, default=default, type=None))
    body = _block_from_list(node.body)
    return FunctionDeclIR(name=node.name, params=params, body=body, attrs={"async": is_async})


def _classdef_to_ir(node: ast.ClassDef) -> ClassDeclIR:
    cls = ClassDeclIR(name=node.name, super=node.bases[0].id if node.bases else None)
    fields, methods = [], []
    for item in node.body:
        if isinstance(item, ast.FunctionDef):
            methods.append(_functiondef_to_ir(item))
        elif isinstance(item, ast.Assign):
            for t in item.targets:
                if isinstance(t, ast.Name):
                    fields.append(VarDeclIR(name=t.id, init=_expr_from_ast(item.value)))
    cls.fields, cls.methods = fields, methods
    return cls


# ---- Control Flow ----
def _if_to_ir(node: ast.If):
    return IfIR(
        cond=_expr_from_ast(node.test),
        then=_block_from_list(node.body),
        else_=_block_from_list(node.orelse) if node.orelse else None
    )

def _try_to_ir(node: ast.Try):
    return TryIR(
        try_block=_block_from_list(node.body),
        catch_param=node.handlers[0].name if node.handlers else None,
        catch_block=_block_from_list(node.handlers[0].body) if node.handlers else None,
        finally_block=_block_from_list(node.finalbody) if node.finalbody else None
    )

def _for_to_ir(node: ast.For):
    # fallback: Python for → generic loop that assigns iteration target to iterable (not fully semantic)
    init = ExprStmtIR(expr=AssignIR(left=_expr_from_ast(node.target), right=_expr_from_ast(node.iter)))
    cond = LiteralIR(True)
    step = ExprStmtIR(expr=LiteralIR(None))
    return ForCIR(init=init, cond=cond, step=step, body=_block_from_list(node.body))


# ---- Block ----
def _block_from_list(stmts: List[ast.stmt]) -> BlockIR:
    out = []
    for st in stmts:
        ir = _stmt_from_ast(st)
        if ir is None: continue
        out.extend(ir) if isinstance(ir, list) else out.append(ir)
    return BlockIR(stmts=out)


# ---- Statements ----
def _stmt_from_ast(node: ast.stmt) -> Optional[StmtIR]:
    if isinstance(node, ast.Return):
        return ReturnIR(expr=_expr_from_ast(node.value) if node.value else None)
    if isinstance(node, ast.Expr):
        return ExprStmtIR(expr=_expr_from_ast(node.value))
    if isinstance(node, ast.Assign):
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            return ExprStmtIR(expr=AssignIR(left=IdentIR(node.targets[0].id),
                                            right=_expr_from_ast(node.value)))
        return [ExprStmtIR(expr=AssignIR(left=_expr_from_ast(t), right=_expr_from_ast(node.value))) for t in node.targets]
    if isinstance(node, ast.AugAssign):
        left = _expr_from_ast(node.target)
        return ExprStmtIR(expr=AssignIR(left=left,
                                        right=BinaryIR(left=left, op=_binop_to_str(node.op), right=_expr_from_ast(node.value))))
    if isinstance(node, ast.If):
        return _if_to_ir(node)
    if isinstance(node, ast.While):
        return WhileIR(cond=_expr_from_ast(node.test), body=_block_from_list(node.body))
    if isinstance(node, ast.For):
        return _for_to_ir(node)
    if isinstance(node, ast.Try):
        return _try_to_ir(node)
    if isinstance(node, ast.Pass):
        return PassIR()
    if isinstance(node, ast.Break):
        return BreakIR()
    if isinstance(node, ast.Continue):
        return ContinueIR()
    if isinstance(node, ast.FunctionDef):
        return _functiondef_to_ir(node)
    if isinstance(node, ast.ClassDef):
        return _classdef_to_ir(node)
    return None


# ---- Expressions ----
def _expr_from_ast(node: ast.AST) -> ExprIR:
    if node is None:
        return LiteralIR(None)

    # Constants
    if isinstance(node, ast.Constant):
        return LiteralIR(node.value)
    if isinstance(node, ast.Name):
        return IdentIR(node.id)

    # Attribute: a.b
    if isinstance(node, ast.Attribute):
        return MemberIR(obj=_expr_from_ast(node.value), prop=node.attr, computed=False)

    # Subscript: a[b]
    if isinstance(node, ast.Subscript):
        # unify slice handling: try constant/index or full expression
        try:
            idx = node.slice.value if isinstance(node.slice, ast.Index) else node.slice
        except Exception:
            idx = node.slice
        return MemberIR(obj=_expr_from_ast(node.value), prop=_expr_from_ast(idx), computed=True)

    # Call
    if isinstance(node, ast.Call):
        callee = _expr_from_ast(node.func)
        args = [_expr_from_ast(a) for a in node.args]
        # handle builtins and common methods
        if isinstance(callee, IdentIR) and callee.name == "print":
            return CallIR(callee=MemberIR(obj=IdentIR("console"), prop="log"), args=args)
        if isinstance(callee, IdentIR) and callee.name == "len" and args:
            return MemberIR(obj=args[0], prop="length", computed=False)
        if isinstance(callee, IdentIR) and callee.name == "input":
            return CallIR(callee=IdentIR("prompt"), args=[])
        if isinstance(callee, IdentIR) and callee.name == "set":
            return CallIR(callee=IdentIR("NewSet"), args=args)
        # attribute calls (handled later by codegen mapping for append/pop/remove/insert)
        return CallIR(callee=callee, args=args)

    # Binary operation
    if isinstance(node, ast.BinOp):
        return BinaryIR(left=_expr_from_ast(node.left), op=_binop_to_str(node.op), right=_expr_from_ast(node.right))

    # Boolean op -> chain into BinaryIR
    if isinstance(node, ast.BoolOp):
        vals = [_expr_from_ast(v) for v in node.values]
        cur = vals[0]
        for v in vals[1:]:
            cur = BinaryIR(left=cur, op=_boolop_to_str(node.op), right=v)
        return cur

    # Unary op
    if isinstance(node, ast.UnaryOp):
        return BinaryIR(left=LiteralIR(None), op=_unaryop_to_str(node.op), right=_expr_from_ast(node.operand))

    # Compare (including in / not in)
    if isinstance(node, ast.Compare):
        left = _expr_from_ast(node.left)
        if node.ops and node.comparators:
            op = _cmpop_to_str(node.ops[0])
            right = _expr_from_ast(node.comparators[0])
            return BinaryIR(left=left, op=op, right=right)
        return LiteralIR(None)

    # List / Tuple
    if isinstance(node, (ast.List, ast.Tuple)):
        elts = [_expr_from_ast(e) for e in node.elts]
        return ArrayLitIR(elements=elts)

    # Dict
    if isinstance(node, ast.Dict):
        props = []
        for k, v in zip(node.keys, node.values):
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                key = k.value
            elif isinstance(k, ast.Name):
                key = k.id
            else:
                key = str(k)
            props.append((key, _expr_from_ast(v)))
        return ObjectLitIR(props=props)

    # Lambda -> LambdaIR
    if isinstance(node, ast.Lambda):
        params = [arg.arg for arg in node.args.args]
        return LambdaIR(params=params, body_expr=_expr_from_ast(node.body))

    # JoinedStr (f-strings)
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, ast.Str) or (isinstance(v, ast.Constant) and isinstance(v.value, str)):
                parts.append(v.s if hasattr(v, "s") else v.value)
            elif isinstance(v, ast.FormattedValue):
                parts.append(_expr_from_ast(v.value))
        return TemplateIR(parts=parts)

    # --- List comprehension support (single generator only) ---
    if isinstance(node, ast.ListComp):
        # only support single comprehension generator for MVP
        if len(node.generators) != 1:
            # fallback: return LiteralIR so codegen doesn't crash
            return LiteralIR(repr(node))
        gen = node.generators[0]
        iter_expr = _expr_from_ast(gen.iter)
        # target name(s)
        if isinstance(gen.target, ast.Name):
            loop_var = gen.target.id
            # build lambda for mapping: params -> element expression
            map_lambda = LambdaIR(params=[loop_var], body_expr=_expr_from_ast(node.elt))

            # if there are filters (ifs), wrap with filter then map
            if gen.ifs:
                # combine ifs into single boolean expression
                conds = [_expr_from_ast(ifnode) for ifnode in gen.ifs]
                cond_expr = conds[0]
                for c in conds[1:]:
                    cond_expr = BinaryIR(left=cond_expr, op="and", right=c)
                filter_lambda = LambdaIR(params=[loop_var], body_expr=cond_expr)
                # produce MemberIR(CallIR(MemberIR(iter, "filter"), [filter_lambda]) , "map") pattern
                filter_call = CallIR(callee=MemberIR(obj=iter_expr, prop="filter", computed=False), args=[filter_lambda])
                map_call = CallIR(callee=MemberIR(obj=filter_call, prop="map", computed=False), args=[map_lambda])
                return map_call
            else:
                # simple map
                return CallIR(callee=MemberIR(obj=iter_expr, prop="map", computed=False), args=[map_lambda])
        else:
            # complex target (tuple unpack) not supported in MVP
            return LiteralIR(repr(node))

    # Fallback: stringify node for safety
    return LiteralIR(repr(node))
