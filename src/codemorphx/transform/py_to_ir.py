"""
py_to_ir.py

Transform Python AST into CodeMorphX Intermediate Representation (IR).

Features included:
 - Functions, classes, top-level assignments/exprs
 - VarDecl vs Assign detection using scope to avoid duplicate 'let'
 - For-loops over range(...) -> ForCIR (init, cond, step)
 - If, While, Break, Continue, Pass
 - Calls: print -> console.log, len(x) -> x.length
 - Many attribute-call mappings:
     list.append/pop/insert/remove -> push/pop/shift/splice
     dict.keys/values/items -> Object.keys/values/entries
     set() -> NewSet sentinel (codegen will turn into new Set())
 - Subscript handling (including negative indices)
 - Compare `in` / `not in` mapping: prefers .includes/.has where appropriate
 - Tuple/list unpacking on LHS -> expanded into individual VarDecl/Assign IRs
"""

import ast
from typing import Optional, List, Dict, Any

from codemorphx.ir import (
    # Module / Decls
    ModuleIR, FunctionDeclIR, ClassDeclIR, ParamIR,

    # Blocks & Stmts
    BlockIR, VarDeclIR, ReturnIR, ExprStmtIR, ForCIR, WhileIR,
    IfIR, BreakIR, ContinueIR, PassIR, DestructuringIR, SwitchIR, CaseIR, DefaultIR,

    # Expressions
    IdentIR, LiteralIR, CallIR, MemberIR, AssignIR, BinaryIR, TemplateIR, ExprIR,
    ArrayLitIR, ObjectLitIR, LambdaIR,

    # Special nodes
    TernaryIR,  # for conditional expressions (a ? b : c)
)



CMX_VERSION = "cmx-ir/0.9"


def ast_to_ir(py_module: ast.Module, module_name: str) -> ModuleIR:
    decls: List = []
    for node in py_module.body:
        if isinstance(node, ast.FunctionDef):
            decls.append(_funcdef_to_ir(node))
        elif isinstance(node, ast.ClassDef):
            decls.append(_classdef_to_ir(node))
        elif isinstance(node, ast.Assign):
            decls.extend(_top_assign_to_decls(node))
        elif isinstance(node, ast.Expr):
            decls.append(ExprStmtIR(expr=_expr(node.value)))
        elif isinstance(node, ast.If):
            decls.append(_if_to_ir(node, scope=set(), env={}))
        elif isinstance(node, ast.While):
            decls.append(_while_to_ir(node, scope=set(), env={}))
        elif isinstance(node, ast.For):
            decls.append(_for_to_ir(node, scope=set(), env={}))
        elif hasattr(ast, "Match") and isinstance(node, ast.Match):
            # top-level match/case
            decls.append(_expr(node))  # converted into SwitchIR
        # ignore others in MVP
    return ModuleIR(version=CMX_VERSION, name=module_name, decls=decls)


def _top_assign_to_decls(node: ast.Assign) -> List:
    """Handle top-level assignments → VarDeclIR or ExprStmtIR."""
    items = []
    value_expr = _expr(node.value)

    for t in node.targets:
        # Case: simple variable name
        if isinstance(t, ast.Name):
            # Use heuristic to capture type info (list/dict/set detection)
            decl = VarDeclIR(name=t.id, init=value_expr, mutable=True)
            items.append(decl)

        # Case: tuple/list unpacking: (a, b) = rhs
        elif isinstance(t, (ast.Tuple, ast.List)):
            for idx, elt in enumerate(t.elts):
                if isinstance(elt, ast.Name):
                    element_expr = MemberIR(obj=value_expr, prop=LiteralIR(idx), computed=True)
                    items.append(VarDeclIR(name=elt.id, init=element_expr, mutable=True))
                else:
                    # fallback to assignment if not a simple name
                    items.append(ExprStmtIR(expr=AssignIR(left=_expr(elt), right=value_expr)))

        # Case: attribute assignment (obj.attr = rhs) or subscript assignment
        else:
            items.append(ExprStmtIR(expr=AssignIR(left=_expr(t), right=value_expr)))

    return items


# === Functions / Classes ===
def _funcdef_to_ir(fn: ast.FunctionDef) -> FunctionDeclIR:
    """Convert Python ast.FunctionDef -> FunctionDeclIR."""
    params: List[ParamIR] = []
    defaults = list(fn.args.defaults or [])
    def_idx = len(fn.args.args) - len(defaults)

    # Build parameter list with defaults
    for i, arg in enumerate(fn.args.args):
        default_ir = None
        if i >= def_idx and defaults:
            try:
                default_ir = _expr(defaults[i - def_idx])
            except Exception:
                default_ir = None
        params.append(ParamIR(name=arg.arg, default=default_ir, type=None))

    # Function attributes
    attrs: Dict[str, Any] = {
        "async": isinstance(fn, ast.AsyncFunctionDef),
        "static": False,
        "visibility": "public",
    }

    # Function body translation
    scope: set = set()
    env: Dict[str, Optional[str]] = {}
    body_stmts: List = []
    for stmt in fn.body:
        conv = _stmt(stmt, scope, env)
        if conv is None:
            continue
        if isinstance(conv, list):
            body_stmts.extend(conv)
        else:
            body_stmts.append(conv)

    # Return type (use annotation if available, else fallback to "int")
    return_type: Optional[str] = None
    if fn.returns is not None:
        if isinstance(fn.returns, ast.Name):  # e.g., -> int
            return_type = fn.returns.id
        elif isinstance(fn.returns, ast.Attribute):  # e.g., -> typing.List
            return_type = fn.returns.attr
        else:
            return_type = "int"  # safe fallback
    else:
        return_type = "int"

    return FunctionDeclIR(
        name=fn.name,
        params=params,
        body=BlockIR(stmts=body_stmts),
        return_type=return_type,
        attrs=attrs,
    )


def _classdef_to_ir(node: ast.ClassDef) -> ClassDeclIR:
    """
    Convert Python AST ClassDef -> ClassDeclIR.
    - Collect class-level assignments (class attrs).
    - Collect instance attributes assigned in __init__ (self.x = ...) as fields.
    - Convert methods (normal + async) into FunctionDeclIR.
    - Preserve base classes and decorators in attrs.
    """
    fields: List[VarDeclIR] = []
    methods: List[FunctionDeclIR] = []

    # --- Collect class-level attributes & methods ---
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            methods.append(_funcdef_to_ir(item))
        elif isinstance(item, ast.Assign):
            # Only handle simple class vars:  X = <expr>
            if isinstance(item.targets[0], ast.Name):
                fields.append(VarDeclIR(name=item.targets[0].id, init=_expr(item.value)))

    # --- Inspect __init__ for self.x assignments ---
    for item in node.body:
        if isinstance(item, ast.FunctionDef) and item.name == "__init__":
            for stmt in item.body:
                if isinstance(stmt, ast.Assign):
                    for t in stmt.targets:
                        if (
                            isinstance(t, ast.Attribute)
                            and isinstance(t.value, ast.Name)
                            and t.value.id == "self"
                        ):
                            attr_name = t.attr
                            if not any(f.name == attr_name for f in fields):
                                fields.append(VarDeclIR(name=attr_name, init=None))

    # --- Collect base classes (inheritance) ---
    bases = [_expr(base) for base in node.bases] if node.bases else []

    # --- Collect decorators ---
    decorators = [_expr(d) for d in node.decorator_list] if node.decorator_list else []

    # --- Build IR ---
    return ClassDeclIR(
        name=node.name,
        fields=fields,
        methods=methods,
        super=bases[0] if bases else None,   # single inheritance for now
        attrs={"decorators": decorators} if decorators else None
    )



# === Statements ===
def _stmt(node: ast.stmt, scope: set = None, env: Dict[str, Optional[str]] = None):
    """
    Convert AST stmt -> IR stmt(s).
    `scope` tracks declared variables in current function/block to avoid redeclaring.
    `env` maps variable names to simple type hints: 'list', 'set', 'dict' or None.
    Returns either a single StmtIR or a list of StmtIRs (for multi-statement expansion).
    """
    if scope is None:
        scope = set()
    if env is None:
        env = {}

    # helper: map AugAssign operator to string like '+='
    def _augop(op):
        return {
            ast.Add: '+=', ast.Sub: '-=', ast.Mult: '*=', ast.Div: '/=',
            ast.Mod: '%=', ast.Pow: '**=', ast.LShift: '<<=', ast.RShift: '>>=',
            ast.BitOr: '|=', ast.BitXor: '^=', ast.BitAnd: '&='
        }.get(type(op), None)

    # ---------- Assign - support multiple targets and unpacking ----------
    if isinstance(node, ast.Assign):
        value_expr = _expr(node.value, env)
        results = []

        # helper to produce a decl/assign for a single target
        def _handle_single_target(t):
            # tuple/list unpack on LHS: a, b = rhs  (handled per target element)
            if isinstance(t, (ast.Tuple, ast.List)):
                stmts = []
                # if rhs is a simple expression, reference by index
                for idx, elt in enumerate(t.elts):
                    if isinstance(elt, ast.Name):
                        name = elt.id
                        elem_expr = MemberIR(obj=value_expr, prop=LiteralIR(idx), computed=True)
                        if name in scope:
                            stmts.append(ExprStmtIR(expr=AssignIR(left=IdentIR(name), right=elem_expr)))
                        else:
                            scope.add(name)
                            env.setdefault(name, None)
                            stmts.append(VarDeclIR(name=name, init=elem_expr, mutable=True))
                    else:
                        # fallback: assign whole rhs to nested pattern
                        stmts.append(ExprStmtIR(expr=AssignIR(left=_expr(elt, env), right=value_expr)))
                return stmts

            # simple name
            if isinstance(t, ast.Name):
                varname = t.id
                _update_env_for_decl(varname, node.value, env)
                if varname in scope:
                    return ExprStmtIR(expr=AssignIR(left=IdentIR(varname), right=value_expr))
                else:
                    scope.add(varname)
                    env.setdefault(varname, None)
                    return VarDeclIR(name=varname, init=value_expr, mutable=True)

            # attribute assignment: obj.attr = rhs
            if isinstance(t, ast.Attribute):
                return ExprStmtIR(expr=AssignIR(left=_expr(t, env), right=value_expr))

            # subscription assignment arr[i] = rhs
            return ExprStmtIR(expr=AssignIR(left=_expr(t, env), right=value_expr))

        # If there are multiple targets (a = b = c), produce per-target statements
        if len(node.targets) > 1:
            for t in node.targets:
                handled = _handle_single_target(t)
                if isinstance(handled, list):
                    results.extend(handled)
                else:
                    results.append(handled)
            return results if len(results) > 1 else results[0]

        # single target
        handled = _handle_single_target(node.targets[0])
        return handled

    # ---------- AugAssign (e.g. x += 1) ----------
    if isinstance(node, ast.AugAssign):
        target_ir = _expr(node.target, env)
        value_ir = _expr(node.value, env)
        op_str = _augop(node.op)
        if op_str is None:
            # fallback: produce explicit assign: x = x <op> value
            binop = BinaryIR(left=_expr(node.target, env), op=_binop(node.op), right=value_ir)
            return ExprStmtIR(expr=AssignIR(left=_expr(node.target, env), right=binop))
        # produce an AssignIR with augmented op token (e.g. '+=') if your IR expects that
        return ExprStmtIR(expr=AssignIR(left=_expr(node.target, env), right=value_ir, op=op_str))

    # ---------- AnnAssign (annotated assignment) ----------
    if isinstance(node, ast.AnnAssign):
        # simple annotated variable: x: int = expr  or x: int
        target = node.target
        value = node.value
        if isinstance(target, ast.Name):
            name = target.id
            init_expr = _expr(value, env) if value is not None else LiteralIR(None)
            _update_env_for_decl(name, value, env)
            if name in scope:
                return ExprStmtIR(expr=AssignIR(left=IdentIR(name), right=init_expr))
            scope.add(name)
            env.setdefault(name, None)
            return VarDeclIR(name=name, init=init_expr, mutable=True)
        else:
            # attribute/subscript annotated assign -> treat as assignment
            return ExprStmtIR(expr=AssignIR(left=_expr(target, env), right=_expr(value, env) if value is not None else LiteralIR(None)))

    # ---------- Expression-stmt ----------
    if isinstance(node, ast.Expr):
        return ExprStmtIR(expr=_expr(node.value, env))

    # ---------- Return ----------
    if isinstance(node, ast.Return):
        return ReturnIR(expr=_expr(node.value, env) if node.value else None)

    # ---------- For loop ----------
    if isinstance(node, ast.For):
        # prefer range(...) -> numeric ForCIR handled in _for_to_ir
        conv = _for_to_ir(node, scope, env)
        if conv is not None:
            return conv

        # fallback: translate `for target in iterable:` -> index-based ForCIR when possible
        iter_expr = _expr(node.iter, env)
        # unique index name using node identity
        idx_name = f"__iter_idx_{abs(id(node)) % 100000}"
        # declare target outside loop if it's a simple name and not yet in scope
        pre_stmts = []
        target_assign_inside = None

        if isinstance(node.target, ast.Name):
            tgt_name = node.target.id
            if tgt_name not in scope:
                scope.add(tgt_name)
                env.setdefault(tgt_name, None)
                pre_stmts.append(VarDeclIR(name=tgt_name, init=LiteralIR(None), mutable=True))
            # inside loop we assign: tgt = iterable[idx]
            target_assign_inside = ExprStmtIR(expr=AssignIR(left=IdentIR(tgt_name),
                                                             right=MemberIR(obj=iter_expr, prop=IdentIR(idx_name), computed=True)))
        else:
            # for complex target (tuple/attr/subscript) assign expression inside loop
            target_assign_inside = ExprStmtIR(expr=AssignIR(left=_expr(node.target, env),
                                                             right=MemberIR(obj=iter_expr, prop=IdentIR(idx_name), computed=True)))

        # loop header: for (int idx = 0; idx < iterable.length; idx = idx + 1) { ... }
        init = VarDeclIR(name=idx_name, init=LiteralIR(0), mutable=True)
        cond = BinaryIR(left=IdentIR(idx_name), op="<", right=MemberIR(obj=iter_expr, prop="length", computed=False))
        step = AssignIR(left=IdentIR(idx_name), right=BinaryIR(left=IdentIR(idx_name), op="+", right=LiteralIR(1)))

        # build body statements: first assign target, then original body converted
        body_stmts = []
        if target_assign_inside is not None:
            body_stmts.append(target_assign_inside)

        for s in node.body:
            conv = _stmt(s, scope, env)
            if isinstance(conv, list):
                body_stmts.extend(conv)
            elif conv is not None:
                body_stmts.append(conv)

        for_ir = ForCIR(init=init, cond=cond, step=step, body=BlockIR(stmts=body_stmts))
        # if we had pre-declarations, return them followed by the ForCIR
        if pre_stmts:
            return pre_stmts + [for_ir]
        return for_ir

    # ---------- If ----------
    if isinstance(node, ast.If):
        return _if_to_ir(node, scope, env)

    # ---------- While ----------
    if isinstance(node, ast.While):
        return _while_to_ir(node, scope, env)

    # ---------- Match (Python 3.10+) -> SwitchIR ----------
    if hasattr(ast, "Match") and isinstance(node, ast.Match):
        # subject
        cond = _expr(node.subject, env)
        cases = []
        for case in node.cases:
            body_list = []
            for s in case.body:
                conv = _stmt(s, set(scope), env)
                if isinstance(conv, list):
                    body_list.extend(conv)
                elif conv is not None:
                    body_list.append(conv)
            # pattern types: MatchValue -> literal value; MatchAs with name None -> default
            pat = case.pattern
            if isinstance(pat, ast.MatchValue):
                case_val = _expr(pat.value, env)
                cases.append(("case", case_val, BlockIR(stmts=body_list)))
            elif isinstance(pat, ast.MatchAs) and pat.name is None:
                cases.append(("default", None, BlockIR(stmts=body_list)))
            else:
                # unsupported pattern -> fallback to default-like behavior by comparing equality
                # attempt to extract a representative literal
                try:
                    lit = _expr(getattr(pat, "value", None), env)
                    cases.append(("case", lit, BlockIR(stmts=body_list)))
                except Exception:
                    cases.append(("default", None, BlockIR(stmts=body_list)))
        return SwitchIR(cond=cond, cases=cases)

    # ---------- Break / Continue / Pass ----------
    if isinstance(node, ast.Break):
        return BreakIR()
    if isinstance(node, ast.Continue):
        return ContinueIR()
    if isinstance(node, ast.Pass):
        return PassIR()

    # ---------- Fallback ----------
    try:
        # if node is some expression-like with .value produce an ExprStmtIR
        if hasattr(node, "value"):
            return ExprStmtIR(expr=_expr(getattr(node, "value"), env))
    except Exception:
        pass

    # Unknown / unsupported
    return None


def _update_env_for_decl(varname: str, value_node: ast.AST, env: Dict[str, Optional[str]]):
    """Heuristic: set env[varname] = 'list'/'set'/'dict' when initializer indicates that type."""
    if isinstance(value_node, ast.List):
        env[varname] = "list"
    elif isinstance(value_node, ast.Dict):
        env[varname] = "dict"
    elif isinstance(value_node, ast.Call) and isinstance(value_node.func, ast.Name) and value_node.func.id == "set":
        env[varname] = "set"
    else:
        # unknown / other -> leave as-is
        env.setdefault(varname, None)


# === For loop mapping (range-based) ===
def _for_to_ir(node: ast.For, scope: set, env: Dict[str, Optional[str]]):
    """
    Convert Python 'for' loop to IR.
    - for i in range(...): → C-style ForCIR
    - for x in iterable:   → index-based ForCIR (fallback)
    """
    # ---------- Case 1: for i in range(...) ----------
    if (
        isinstance(node.target, ast.Name)
        and isinstance(node.iter, ast.Call)
        and isinstance(node.iter.func, ast.Name)
        and node.iter.func.id == "range"
    ):
        args = node.iter.args
        if len(args) == 1:
            start, stop, step = LiteralIR(0), _expr(args[0], env), LiteralIR(1)
        elif len(args) == 2:
            start, stop, step = _expr(args[0], env), _expr(args[1], env), LiteralIR(1)
        elif len(args) == 3:
            start, stop, step = _expr(args[0], env), _expr(args[1], env), _expr(args[2], env)
        else:
            return None

        i_ident = IdentIR(node.target.id)
        scope.add(node.target.id)

        # initializer
        init = VarDeclIR(name=node.target.id, init=start, mutable=True)

        # condition: i < stop  (or i > stop if step < 0)
        if isinstance(step, LiteralIR) and isinstance(step.value, int) and step.value < 0:
            cond = BinaryIR(left=i_ident, op=">", right=stop)
        else:
            cond = BinaryIR(left=i_ident, op="<", right=stop)

        # step expression: i = i + step
        step_expr = AssignIR(left=i_ident, right=BinaryIR(left=i_ident, op="+", right=step))

        # body
        body_stmts = []
        for s in node.body:
            conv = _stmt(s, scope, env)
            if isinstance(conv, list):
                body_stmts.extend(conv)
            elif conv is not None:
                body_stmts.append(conv)

        return ForCIR(init=init, cond=cond, step=step_expr, body=BlockIR(stmts=body_stmts))

    # ---------- Case 2: fallback for "for x in iterable" ----------
    iter_expr = _expr(node.iter, env)

    # generate unique loop index name
    idx_name = f"__idx_{abs(id(node)) % 100000}"
    idx_ident = IdentIR(idx_name)

    # declare index variable
    init = VarDeclIR(name=idx_name, init=LiteralIR(0), mutable=True)

    # condition: idx < iterable.length
    cond = BinaryIR(left=idx_ident, op="<", right=MemberIR(obj=iter_expr, prop="length", computed=False))

    # step: idx = idx + 1
    step = AssignIR(left=idx_ident, right=BinaryIR(left=idx_ident, op="+", right=LiteralIR(1)))

    # body: assign loop target = iterable[idx], then original body
    body_stmts = []
    if isinstance(node.target, ast.Name):
        target_name = node.target.id
        if target_name not in scope:
            scope.add(target_name)
            env.setdefault(target_name, None)
            body_stmts.append(VarDeclIR(name=target_name, init=LiteralIR(None), mutable=True))
        assign_stmt = ExprStmtIR(expr=AssignIR(left=IdentIR(target_name),
                                               right=MemberIR(obj=iter_expr, prop=idx_ident, computed=True)))
        body_stmts.append(assign_stmt)
    else:
        # complex target (like tuple unpacking)
        assign_stmt = ExprStmtIR(expr=AssignIR(left=_expr(node.target, env),
                                               right=MemberIR(obj=iter_expr, prop=idx_ident, computed=True)))
        body_stmts.append(assign_stmt)

    for s in node.body:
        conv = _stmt(s, scope, env)
        if isinstance(conv, list):
            body_stmts.extend(conv)
        elif conv is not None:
            body_stmts.append(conv)

    return ForCIR(init=init, cond=cond, step=step, body=BlockIR(stmts=body_stmts))


# === If / While mappings ===
def _if_to_ir(node: ast.If, scope: set, env: Dict[str, Optional[str]]):
    cond = _expr(node.test, env)
    then_scope = set(scope)
    then_list = []
    for s in node.body:
        conv = _stmt(s, then_scope, env)
        if isinstance(conv, list):
            then_list.extend(conv)
        elif conv is not None:
            then_list.append(conv)

    else_block = None
    if node.orelse:
        else_scope = set(scope)
        else_list = []
        for s in node.orelse:
            conv = _stmt(s, else_scope, env)
            if isinstance(conv, list):
                else_list.extend(conv)
            elif conv is not None:
                else_list.append(conv)
        else_block = BlockIR(stmts=else_list)

    then_block = BlockIR(stmts=then_list)
    return IfIR(cond=cond, then=then_block, else_=else_block)


def _while_to_ir(node: ast.While, scope: set, env: Dict[str, Optional[str]]):
    cond = _expr(node.test, env)
    body_stmts = []
    for s in node.body:
        conv = _stmt(s, scope, env)
        if isinstance(conv, list):
            body_stmts.extend(conv)
        elif conv is not None:
            body_stmts.append(conv)
    return WhileIR(cond=cond, body=BlockIR(stmts=body_stmts))


# === Expressions ===
def _expr(node: Optional[ast.AST], env: Dict[str, Optional[str]] = None) -> ExprIR:
    """
    Convert a Python ast expression node into CodeMorphX ExprIR.

    Improvements / fixes:
      - Properly extract dict keys from ast.Dict (use constant values when available).
      - Support lambda expressions -> LambdaIR.
      - Ternary (IfExp) -> TernaryIR.
      - Match (Python 3.10+) -> SwitchIR with CaseIR/DefaultIR.
      - Subscript: handle ast.Index (py<3.9) and negative indices robustly.
      - JoinedStr (f-strings): include FormattedValue expressions.
      - Common builtins: int/float/str/list/dict/tuple/range handled more sensibly.
      - Avoid leaking stringified AST nodes (eg "<ast.Constant ...>") into IR.
    """
    if env is None:
        env = {}

    # small helper to normalize AST slice nodes across Python versions
    def _normalize_slice(s):
        # ast.Index was removed in 3.9; accept both patterns
        if s is None:
            return None
        if hasattr(ast, "Index") and isinstance(s, ast.Index):
            return s.value
        return s

    if node is None:
        return LiteralIR(None)

    # ---------- Constant ----------
    if isinstance(node, ast.Constant):
        return LiteralIR(node.value)

    # ---------- Name / Identifier ----------
    if isinstance(node, ast.Name):
        return IdentIR(node.id)

    # ---------- Binary operation ----------
    if isinstance(node, ast.BinOp):
        return BinaryIR(left=_expr(node.left, env), op=_binop(node.op), right=_expr(node.right, env))

    # ---------- Compare (including in / not in) ----------
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        left = _expr(node.left, env)
        op = node.ops[0]
        comp_node = node.comparators[0]

        # 'in' / 'not in' special-casing
        if isinstance(op, ast.In):
            # x in [1,2] => arr.includes(x)
            if isinstance(comp_node, (ast.List, ast.Tuple)):
                arr_expr = _expr(comp_node, env)
                return CallIR(callee=MemberIR(obj=arr_expr, prop="includes", computed=False), args=[left])
            # x in name -> use env hint
            if isinstance(comp_node, ast.Name):
                comp_name = comp_node.id
                t = env.get(comp_name)
                if t == "list":
                    return CallIR(callee=MemberIR(obj=IdentIR(comp_name), prop="includes", computed=False), args=[left])
                if t == "set":
                    return CallIR(callee=MemberIR(obj=IdentIR(comp_name), prop="has", computed=False), args=[left])
                if t == "dict":
                    return BinaryIR(left=left, op="in", right=IdentIR(comp_name))
            # fallback
            return BinaryIR(left=left, op="in", right=_expr(comp_node, env))

        if isinstance(op, ast.NotIn):
            if isinstance(comp_node, (ast.List, ast.Tuple)):
                arr_expr = _expr(comp_node, env)
                includes_call = CallIR(callee=MemberIR(obj=arr_expr, prop="includes", computed=False), args=[left])
                return BinaryIR(left=LiteralIR(None), op="not", right=includes_call)
            if isinstance(comp_node, ast.Name):
                comp_name = comp_node.id
                t = env.get(comp_name)
                if t == "list":
                    includes_call = CallIR(callee=MemberIR(obj=IdentIR(comp_name), prop="includes", computed=False), args=[left])
                    return BinaryIR(left=LiteralIR(None), op="not", right=includes_call)
                if t == "set":
                    has_call = CallIR(callee=MemberIR(obj=IdentIR(comp_name), prop="has", computed=False), args=[left])
                    return BinaryIR(left=LiteralIR(None), op="not", right=has_call)
                if t == "dict":
                    return BinaryIR(left=LiteralIR(None), op="not", right=BinaryIR(left=left, op="in", right=IdentIR(comp_name)))
            return BinaryIR(left=LiteralIR(None), op="not", right=BinaryIR(left=left, op="in", right=_expr(comp_node, env)))

        # default comparisons
        return BinaryIR(left=left, op=_cmpop(op), right=_expr(comp_node, env))

    # ---------- Call ----------
    if isinstance(node, ast.Call):
        # print(...) -> console.log(...)
        if isinstance(node.func, ast.Name) and node.func.id == "print":
            return CallIR(callee=MemberIR(obj=IdentIR("console"), prop="log", computed=False),
                          args=[_expr(a, env) for a in node.args])

        # len(x) -> x.length
        if isinstance(node.func, ast.Name) and node.func.id == "len" and len(node.args) == 1:
            return MemberIR(obj=_expr(node.args[0], env), prop="length", computed=False)

        # builtins: int/float/str -> represent as simple calls (codegen should map to casts if needed)
        if isinstance(node.func, ast.Name) and node.func.id in ("int", "float", "str"):
            callee = IdentIR(node.func.id)
            return CallIR(callee=callee, args=[_expr(a, env) for a in node.args])

        # builtins: list/tuple/dict -> prefer array / object IR forms when literal args are present
        if isinstance(node.func, ast.Name) and node.func.id in ("list", "tuple") and node.args:
            # list([...]) or list((...)) -> ArrayLitIR when argument is literal
            arg0 = node.args[0]
            if isinstance(arg0, (ast.List, ast.Tuple)):
                return ArrayLitIR(elements=[_expr(e, env) for e in arg0.elts])
            return CallIR(callee=IdentIR("Array.from"), args=[_expr(arg0, env)])
        if isinstance(node.func, ast.Name) and node.func.id == "dict" and node.args:
            # dict([...]) fallback -> keep as generic call (codegen may handle)
            return CallIR(callee=IdentIR("Object.fromEntries"), args=[_expr(node.args[0], env)])

        # set() -> NewSet sentinel (codegen will produce new Set())
        if isinstance(node.func, ast.Name) and node.func.id == "set":
            return CallIR(callee=IdentIR("NewSet"), args=[])

        # attribute calls: obj.method(...)
        if isinstance(node.func, ast.Attribute):
            obj_expr = _expr(node.func.value, env)
            attr_name = node.func.attr
            obj_type = None
            if isinstance(node.func.value, ast.Name):
                obj_type = env.get(node.func.value.id)

            # list methods
            if attr_name == "append":
                return CallIR(callee=MemberIR(obj=obj_expr, prop="push", computed=False),
                              args=[_expr(a, env) for a in node.args])
            if attr_name == "pop":
                if len(node.args) == 0:
                    return CallIR(callee=MemberIR(obj=obj_expr, prop="pop", computed=False), args=[])
                if len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and node.args[0].value == 0:
                    return CallIR(callee=MemberIR(obj=obj_expr, prop="shift", computed=False), args=[])
                return CallIR(callee=MemberIR(obj=obj_expr, prop="splice", computed=False),
                              args=[_expr(node.args[0], env), LiteralIR(1)])
            if attr_name == "insert":
                return CallIR(callee=MemberIR(obj=obj_expr, prop="splice", computed=False),
                              args=[_expr(node.args[0], env), LiteralIR(0), _expr(node.args[1], env)])
            if attr_name == "remove":
                if obj_type == "set":
                    return CallIR(callee=MemberIR(obj=obj_expr, prop="delete", computed=False),
                                  args=[_expr(node.args[0], env)])
                return CallIR(callee=MemberIR(obj=obj_expr, prop="splice", computed=False),
                              args=[CallIR(callee=MemberIR(obj=obj_expr, prop="indexOf", computed=False),
                                           args=[_expr(node.args[0], env)]), LiteralIR(1)])

            # dict methods
            if attr_name == "keys":
                return CallIR(callee=IdentIR("Object.keys"), args=[obj_expr])
            if attr_name == "values":
                return CallIR(callee=IdentIR("Object.values"), args=[obj_expr])
            if attr_name == "items":
                return CallIR(callee=IdentIR("Object.entries"), args=[obj_expr])

            # set methods
            if attr_name == "add":
                return CallIR(callee=MemberIR(obj=obj_expr, prop="add", computed=False),
                              args=[_expr(node.args[0], env)] if node.args else [])
            if attr_name in ("discard", "remove"):
                return CallIR(callee=MemberIR(obj=obj_expr, prop="delete", computed=False),
                              args=[_expr(node.args[0], env)] if node.args else [])

            # default attribute call
            return CallIR(callee=MemberIR(obj=obj_expr, prop=attr_name, computed=False),
                          args=[_expr(a, env) for a in node.args])

        # regular call
        return CallIR(callee=_expr(node.func, env), args=[_expr(a, env) for a in node.args])

    # ---------- Attribute access ----------
    if isinstance(node, ast.Attribute):
        return MemberIR(obj=_expr(node.value, env), prop=node.attr, computed=False)

    # ---------- Ternary / IfExp ----------
    if isinstance(node, ast.IfExp):
        cond = _expr(node.test, env)
        iftrue = _expr(node.body, env)
        iffalse = _expr(node.orelse, env)
        # Use TernaryIR (safer than CallIR('TERNARY', ...))
        return TernaryIR(cond=cond, iftrue=iftrue, iffalse=iffalse)

    if isinstance(node, TernaryIR):
        return f"({ _emit_expr(e.cond) } ? { _emit_expr(e.iftrue) } : { _emit_expr(e.iffalse) })"

    # ---------- Match / Case (Python 3.10+) ----------
    if hasattr(ast, "Match") and isinstance(node, ast.Match):
        cond = _expr(node.subject, env)
        cases = []
        for case in node.cases:
            # convert body
            case_body = []
            for stmt in case.body:
                conv = _stmt(stmt, scope=set(), env=env)  # local scope for pattern body
                if isinstance(conv, list):
                    case_body.extend(conv)
                elif conv is not None:
                    case_body.append(conv)

            pat = case.pattern
            if isinstance(pat, ast.MatchValue):
                case_val = _expr(pat.value, env)
                # prefer CaseIR if available
                try:
                    cases.append(CaseIR(value=case_val, body=BlockIR(stmts=case_body)))
                except Exception:
                    cases.append(("case", case_val, BlockIR(stmts=case_body)))
            elif isinstance(pat, ast.MatchAs) and pat.name is None:
                try:
                    cases.append(DefaultIR(body=BlockIR(stmts=case_body)))
                except Exception:
                    cases.append(("default", None, BlockIR(stmts=case_body)))
            else:
                # unsupported pattern -> fallback to equality check by rendering as case or default
                try:
                    lit = _expr(getattr(pat, "value", None), env)
                    cases.append(CaseIR(value=lit, body=BlockIR(stmts=case_body)))
                except Exception:
                    cases.append(DefaultIR(body=BlockIR(stmts=case_body)))
        return SwitchIR(cond=cond, cases=cases)

    # ---------- Subscript a[b] ----------
    if isinstance(node, ast.Subscript):
        value_expr = _expr(node.value, env)
        sl = _normalize_slice(node.slice)
        # constant index
        if isinstance(sl, ast.Constant) and isinstance(sl.value, int):
            idx = sl.value
            if idx < 0:
                length = MemberIR(obj=value_expr, prop="length", computed=False)
                return MemberIR(obj=value_expr, prop=BinaryIR(left=length, op="-", right=LiteralIR(abs(idx))), computed=True)
            return MemberIR(obj=value_expr, prop=LiteralIR(idx), computed=True)
        # unary negative like -1 (py <3.9 may be represented differently)
        if isinstance(sl, ast.UnaryOp) and isinstance(sl.op, ast.USub) and isinstance(sl.operand, ast.Constant) and isinstance(sl.operand.value, int):
            val = sl.operand.value
            length = MemberIR(obj=value_expr, prop="length", computed=False)
            return MemberIR(obj=value_expr, prop=BinaryIR(left=length, op="-", right=LiteralIR(val)), computed=True)
        # dynamic subscript
        return MemberIR(obj=value_expr, prop=_expr(sl, env), computed=True)

    # ---------- f-strings / JoinedStr ----------
    if isinstance(node, ast.JoinedStr):
        parts = []
        for p in node.values:
            if isinstance(p, ast.Constant) and isinstance(p.value, str):
                parts.append(p.value)
            elif hasattr(ast, "Str") and isinstance(p, ast.Str):  # older AST form
                parts.append(p.s)
            elif isinstance(p, ast.FormattedValue):
                # include the inner expression (format spec ignored for now)
                parts.append(_expr(p.value, env))
            else:
                try:
                    parts.append(_expr(p, env))
                except Exception:
                    parts.append("")
        return TemplateIR(parts=parts)

    # ---------- Boolean op (and/or) ----------
    if isinstance(node, ast.BoolOp):
        values = [_expr(v, env) for v in node.values]
        op = _boolop(node.op)
        cur = values[0]
        for v in values[1:]:
            cur = BinaryIR(left=cur, op=op, right=v)
        return cur

    # ---------- Unary op ----------
    if isinstance(node, ast.UnaryOp):
        return BinaryIR(left=LiteralIR(None), op=_unaryop(node.op), right=_expr(node.operand, env))

    # ---------- List / Tuple ----------
    if isinstance(node, (ast.List, ast.Tuple)):
        return ArrayLitIR(elements=[_expr(e, env) for e in node.elts])

    # ---------- Lambda ----------
    if isinstance(node, ast.Lambda):
        params = [arg.arg for arg in node.args.args]
        body_expr = _expr(node.body, env)
        return LambdaIR(params=params, body_expr=body_expr)

    # ---------- Dict ----------
    if isinstance(node, ast.Dict):
        props = []
        for k_node, v_node in zip(node.keys, node.values):
            # determine key string safely (avoid str(ast.*) leakage)
            if isinstance(k_node, ast.Constant):
                if isinstance(k_node.value, str):
                    key = k_node.value
                else:
                    # Non-string constant keys: convert to string representation
                    key = str(k_node.value)
            else:
                # Try to evaluate simple constant-like keys (Name/Attribute not supported as literal keys)
                try:
                    k_ir = _expr(k_node, env)
                    if isinstance(k_ir, LiteralIR) and isinstance(k_ir.value, str):
                        key = k_ir.value
                    else:
                        key = str(k_node)  # fallback, but avoids "<ast.Constant...>" for constant nodes
                except Exception:
                    key = str(k_node)
            props.append((key, _expr(v_node, env)))
        return ObjectLitIR(props=props)

    # ---------- Fallback ----------
    return LiteralIR(None)


# === Helpers: operator mapping ===
def _binop(op: ast.operator) -> str:
    return {
        ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Mod: "%",
        ast.Pow: "**"
    }.get(type(op), "?")

def _cmpop(op: ast.cmpop) -> str:
    return {
        ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=",
        ast.Gt: ">", ast.GtE: ">="
    }.get(type(op), "??")

def _boolop(op: ast.boolop) -> str:
    return {ast.And: "and", ast.Or: "or"}.get(type(op), "??")

def _unaryop(op: ast.unaryop) -> str:
    return {ast.UAdd: "+", ast.USub: "-", ast.Not: "not", ast.Invert: "~"}.get(type(op), "??")


# === Entry point ===
def transform(tree: ast.AST, module_name: str = "<module>") -> ModuleIR:
    """
    Entry point: Convert a Python AST (from ast.parse) into a CodeMorphX ModuleIR.
    
    Args:
        tree: ast.Module (root of parsed Python code)
        module_name: Optional name to tag the resulting ModuleIR
    
    Returns:
        ModuleIR representing the transformed code.
    
    Raises:
        TypeError if the input tree is not an ast.Module.
    """
    if not isinstance(tree, ast.Module):
        raise TypeError(f"transform() expected ast.Module, got {type(tree).__name__}")
    
    return ast_to_ir(tree, module_name)
