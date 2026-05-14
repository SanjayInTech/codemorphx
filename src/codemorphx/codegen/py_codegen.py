# codemorphx/codegen/py_codegen.py
"""
IR -> Python code generator for CodeMorphX.

Produces readable Python from the CodeMorphX IR produced from JS/C frontends.
Maps common JS/C idioms back to natural Python:
 - console.log(...) -> print(...)
 - Array / push/pop/shift/splice/indexOf/includes -> list operations
 - Object.keys/values/entries -> list(dict.keys()) / list(dict.values()) / list(dict.items())
 - new Set() -> set(), Set.add/delete -> set.add / set.discard
 - .length -> len(...)
 - obj.includes(x) -> x in obj
 - ForCIR produced from range-like loops -> for ... in range(...)
 - TemplateIR -> f-strings
 - LambdaIR -> python lambda
 - DestructuringIR -> tuple/list unpacking
 - NullCoalesceIR -> (a if a is not None else b)

Pointer emulation (pragmatic):
 - If a function uses ADDR(x), the codegen marks x as a "memory variable".
 - The function body begins with: __memory = {}
 - Memory variables are stored as __memory['varname'] so ADDR/DEREF can be implemented:
     ADDR(x) -> ('__memref__', 'x')
     DEREF(p)  (read) -> __memory[p[1]]
     DEREF(p) = v  (write) -> __memory[p[1]] = v
This is a local, safe emulation suitable for typical C examples where local variable addresses are taken.
"""

from typing import Optional, Set

from codemorphx.ir import (
    ModuleIR, FunctionDeclIR, ClassDeclIR, ParamIR,
    BlockIR, VarDeclIR, ReturnIR, ExprStmtIR, ForCIR,
    IdentIR, LiteralIR, CallIR, MemberIR, AssignIR,
    BinaryIR, TemplateIR, ExprIR, ArrayLitIR, ObjectLitIR,
    IfIR, WhileIR, BreakIR, ContinueIR, PassIR, LambdaIR,
    DestructuringIR, NullCoalesceIR
)

# When emitting class method bodies, map 'this' to 'self'
_replace_this_ident = False

# Current set of variable names inside a function whose address is taken.
# When non-empty we will emit a local "__memory = {}" mapping and rewrite
# read/writes of those variables to __memory['name'].
_current_mem_vars: Set[str] = set()


def _escape_fstring_part(s: str) -> str:
    # escape braces for safe f-strings and escape quotes
    return s.replace("{", "{{").replace("}", "}}").replace('"', '\\"')


def _emit_literal_value(v) -> str:
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, str):
        # multiline -> triple-quoted; otherwise use repr for safe escaping
        if "\n" in v:
            safe = v.replace('"""', r'\"\"\"')
            return f'"""{safe}"""'
        return repr(v)
    # numbers and others
    return repr(v)


# ---- Collect ADDR targets (analysis pass per-function) ----
def _collect_addr_targets_in_expr(e: ExprIR, targets: Set[str]):
    """Recursively scan an expression for CallIR(callee=IdentIR('ADDR'), args=[IdentIR(name)])"""
    if e is None:
        return
    if isinstance(e, CallIR):
        if isinstance(e.callee, IdentIR) and e.callee.name == "ADDR":
            if e.args and isinstance(e.args[0], IdentIR):
                targets.add(e.args[0].name)
        # descend into callee (if expression) and args
        if not isinstance(e.callee, IdentIR):
            _collect_addr_targets_in_expr(e.callee, targets)
        for a in e.args:
            _collect_addr_targets_in_expr(a, targets)
    elif isinstance(e, MemberIR):
        _collect_addr_targets_in_expr(e.obj, targets)
        if isinstance(e.prop, ExprIR):
            _collect_addr_targets_in_expr(e.prop, targets)
    elif isinstance(e, BinaryIR):
        _collect_addr_targets_in_expr(e.left, targets)
        _collect_addr_targets_in_expr(e.right, targets)
    elif isinstance(e, AssignIR):
        _collect_addr_targets_in_expr(e.left, targets)
        _collect_addr_targets_in_expr(e.right, targets)
    elif isinstance(e, TemplateIR):
        for p in e.parts:
            if not isinstance(p, str):
                _collect_addr_targets_in_expr(p, targets)
    elif isinstance(e, ArrayLitIR):
        for el in e.elements:
            _collect_addr_targets_in_expr(el, targets)
    elif isinstance(e, ObjectLitIR):
        for _, v in e.props:
            _collect_addr_targets_in_expr(v, targets)
    elif isinstance(e, LambdaIR):
        _collect_addr_targets_in_expr(e.body_expr, targets)
    elif isinstance(e, NullCoalesceIR):
        _collect_addr_targets_in_expr(e.left, targets)
        _collect_addr_targets_in_expr(e.right, targets)
    # IdentIR, LiteralIR have no nested expressions to scan


def _collect_addr_targets_in_stmt(s: object, targets: Set[str]):
    """Recursively scan a statement for ADDR(...) usage."""
    if s is None:
        return
    # VarDeclIR
    if isinstance(s, VarDeclIR):
        if s.init:
            _collect_addr_targets_in_expr(s.init, targets)
    elif isinstance(s, ExprStmtIR):
        _collect_addr_targets_in_expr(s.expr, targets)
    elif isinstance(s, ReturnIR):
        if s.expr:
            _collect_addr_targets_in_expr(s.expr, targets)
    elif isinstance(s, ForCIR):
        # scan init/cond/step/body
        if isinstance(s.init, VarDeclIR):
            _collect_addr_targets_in_stmt(s.init, targets)
        else:
            try:
                _collect_addr_targets_in_expr(s.init, targets)
            except Exception:
                pass
        _collect_addr_targets_in_expr(s.cond, targets)
        # step might be AssignIR or ExprStmtIR
        if isinstance(s.step, ExprStmtIR):
            _collect_addr_targets_in_stmt(s.step, targets)
        else:
            _collect_addr_targets_in_expr(s.step, targets)
        _collect_addr_targets_in_stmt(s.body, targets)
    elif isinstance(s, WhileIR):
        _collect_addr_targets_in_expr(s.cond, targets)
        _collect_addr_targets_in_stmt(s.body, targets)
    elif isinstance(s, IfIR):
        _collect_addr_targets_in_expr(s.cond, targets)
        _collect_addr_targets_in_stmt(s.then, targets)
        if s.else_:
            _collect_addr_targets_in_stmt(s.else_, targets)
    elif isinstance(s, BlockIR):
        for st in s.stmts:
            _collect_addr_targets_in_stmt(st, targets)
    elif isinstance(s, DestructuringIR):
        _collect_addr_targets_in_expr(s.value, targets)
    # BreakIR/ContinueIR/PassIR are no-ops for this scan


# ---- ID / member helpers aware of memory-vars ----
def _format_ident(name: str) -> str:
    if name in _current_mem_vars:
        return f"__memory[{repr(name)}]"
    # preserve self/this replacement in callers via _replace_this_ident
    return name


# === Expression emitter ===
def _emit_expr(e: ExprIR) -> str:
    """Emit an expression to Python source."""

    # short-circuit
    if e is None:
        return "None"

    # Ident
    if isinstance(e, IdentIR):
        if _replace_this_ident and e.name in ("this", "self"):
            return "self"
        return _format_ident(e.name)

    # Literal
    if isinstance(e, LiteralIR):
        return _emit_literal_value(e.value)

    # Member (obj.prop or obj[expr])
    if isinstance(e, MemberIR):
        obj_code = _emit_expr(e.obj)
        if not e.computed:
            if isinstance(e.prop, str) and e.prop == "length":
                return f"len({obj_code})"
            if isinstance(e.prop, str):
                return f"{obj_code}.{e.prop}"
            return f"{obj_code}.{_emit_expr(e.prop)}"
        prop_code = _emit_expr(e.prop) if isinstance(e.prop, ExprIR) else repr(e.prop)
        return f"{obj_code}[{prop_code}]"

    # Template -> f-string
    if isinstance(e, TemplateIR):
        parts = []
        for p in e.parts:
            if isinstance(p, str):
                parts.append(_escape_fstring_part(p))
            else:
                parts.append("{" + _emit_expr(p) + "}")
        joined = "".join(parts)
        return f"f\"{joined}\""

    # Binary operators (including sizeof idiom and percent-format)
    if isinstance(e, BinaryIR):
        # sizeof(arr)/sizeof(arr[0]) => len(arr)
        if e.op == "/" and isinstance(e.left, CallIR) and isinstance(e.right, CallIR):
            if isinstance(e.left.callee, IdentIR) and e.left.callee.name == "sizeof" and \
               isinstance(e.right.callee, IdentIR) and e.right.callee.name == "sizeof":
                left_arg = e.left.args[0] if e.left.args else None
                right_arg = e.right.args[0] if e.right.args else None
                # pattern sizeof(arr) / sizeof(arr[0]) => len(arr)
                if isinstance(right_arg, MemberIR) and isinstance(right_arg.obj, IdentIR):
                    # ensure right is arr[0] or arr[...]
                    if isinstance(left_arg, IdentIR) and left_arg.name == right_arg.obj.name:
                        return f"len({_emit_expr(left_arg)})"

        # unary minus encoded as (None - x)
        if e.op == "-" and isinstance(e.left, LiteralIR) and e.left.value is None:
            return f"-{_emit_expr(e.right)}"

        if e.op == "not":
            return f"(not {_emit_expr(e.right)})"
        if e.op == "?":
            return f"({_emit_expr(e.left)} // {_emit_expr(e.right)})"
        if e.op in ("in", "not in"):
            return f"({_emit_expr(e.left)} {e.op} {_emit_expr(e.right)})"

        # percent-formatting "fmt % var"
        if e.op == "%" and isinstance(e.left, LiteralIR) and isinstance(e.left.value, str):
            fmt_raw = e.left.value  # raw python string from IR
            # if rhs is array/tuple literal, expand multiple args
            if isinstance(e.right, ArrayLitIR):
                exprs = [_emit_expr(el) for el in e.right.elements]
            else:
                exprs = [_emit_expr(e.right)]
            # convert C-style format to Python .format-style placeholders
            fmt_clean = fmt_raw.replace("%d", "{}").replace("%f", "{}").replace("%s", "{}")
            # remove trailing newline if present (we will let print handle newline)
            if fmt_clean.endswith("\\n"):
                fmt_clean = fmt_clean[:-2] if fmt_clean.endswith("\\n") else fmt_clean
            if exprs:
                return f'("{fmt_clean}".format({", ".join(exprs)}))'
            return f'("{fmt_clean}")'

        # default mapping for boolean / arithmetic ops
        op_map = {"and": "and", "or": "or", "&&": "and", "||": "or"}
        op = op_map.get(e.op, e.op)
        return f"({_emit_expr(e.left)} {op} {_emit_expr(e.right)})"

    # Assignment expression (used rarely inside expr contexts)
    if isinstance(e, AssignIR):
        return f"{_emit_expr(e.left)} {e.op} {_emit_expr(e.right)}"

    # Calls
    if isinstance(e, CallIR):
        # NewObject / NewSet / Object.* are handled below
        # ADDR -> ('__memref__', 'name') (stringified pointer)
        if isinstance(e.callee, IdentIR) and e.callee.name == "ADDR":
            if e.args and isinstance(e.args[0], IdentIR):
                name = e.args[0].name
                return f"('__memref__', {repr(name)})"
            if e.args:
                return f"('__memref__', str({_emit_expr(e.args[0])}))"
            return "('__memref__', None)"

        # DEREF -> __memory[p[1]] (read)
        if isinstance(e.callee, IdentIR) and e.callee.name == "DEREF":
            if e.args:
                arg_code = _emit_expr(e.args[0])
                return f"__memory[{arg_code}[1]]"
            return "None"

        # printf -> print( ... ) using .format where possible
        if isinstance(e.callee, IdentIR) and e.callee.name == "printf":
            if not e.args:
                return "print()"
            first = e.args[0]
            rest = e.args[1:]
            if isinstance(first, LiteralIR) and isinstance(first.value, str):
                # use raw literal value for transformation (avoid calling _emit_expr which returns quoted repr)
                fmt_raw = first.value
                fmt_clean = fmt_raw.replace("%d", "{}").replace("%f", "{}").replace("%s", "{}")
                if fmt_clean.endswith("\\n"):
                    fmt_clean = fmt_clean[:-2]
                if rest:
                    rest_exprs = ", ".join(_emit_expr(a) for a in rest)
                    return f'print("{fmt_clean}".format({rest_exprs}))'
                return f'print("{fmt_clean}")'
            # fallback: print all args joined by commas
            args_code = ", ".join(_emit_expr(a) for a in e.args)
            return f"print({args_code})"

        # console.log -> print(...)
        if isinstance(e.callee, MemberIR) and isinstance(e.callee.obj, IdentIR) and e.callee.obj.name == "console" and e.callee.prop == "log":
            args_code = ", ".join(_emit_expr(a) for a in e.args)
            return f"print({args_code})"

        # Object.keys/values/entries -> list(dict.*)
        if isinstance(e.callee, IdentIR) and e.callee.name in ("Object.keys", "Object.values", "Object.entries"):
            if e.args:
                obj = _emit_expr(e.args[0])
                if e.callee.name == "Object.keys":
                    return f"list({obj}.keys())"
                if e.callee.name == "Object.values":
                    return f"list({obj}.values())"
                return f"list({obj}.items())"
            return "list()"

        # Array.from(...) -> list(...)
        if isinstance(e.callee, IdentIR) and e.callee.name == "Array.from" and len(e.args) >= 1:
            return f"list({_emit_expr(e.args[0])})"

        # prompt -> input
        if isinstance(e.callee, IdentIR) and e.callee.name == "prompt":
            return f"input({_emit_expr(e.args[0])})" if e.args else "input()"

        # Member method calls mapped to Python list/dict/set APIs
        if isinstance(e.callee, MemberIR):
            obj_code = _emit_expr(e.callee.obj)
            prop = e.callee.prop
            # includes -> in
            if prop == "includes" and len(e.args) == 1:
                return f"({_emit_expr(e.args[0])} in {obj_code})"
            if prop == "push" and len(e.args) >= 1:
                return f"{obj_code}.append({_emit_expr(e.args[0])})"
            if prop == "pop":
                return f"{obj_code}.pop({_emit_expr(e.args[0])})" if e.args else f"{obj_code}.pop()"
            if prop == "shift":
                return f"{obj_code}.pop(0)"
            if prop == "splice":
                # (i, 0, x) -> insert; (i, 1) -> pop(i); (i, j) -> del slice
                if len(e.args) >= 3 and isinstance(e.args[1], LiteralIR) and e.args[1].value == 0:
                    return f"{obj_code}.insert({_emit_expr(e.args[0])}, {_emit_expr(e.args[2])})"
                if len(e.args) >= 2 and isinstance(e.args[1], LiteralIR) and e.args[1].value == 1:
                    return f"{obj_code}.pop({_emit_expr(e.args[0])})"
                if len(e.args) == 2:
                    i = _emit_expr(e.args[0]); j = _emit_expr(e.args[1])
                    return f"del {obj_code}[{i}:{i} + {j}]"
            if prop == "indexOf" and len(e.args) == 1:
                return f"{obj_code}.index({_emit_expr(e.args[0])})"
            # dict methods
            if prop == "keys":
                return f"list({obj_code}.keys())"
            if prop == "values":
                return f"list({obj_code}.values())"
            if prop == "items":
                return f"list({obj_code}.items())"
            # set methods
            if prop == "add" and len(e.args) == 1:
                return f"{obj_code}.add({_emit_expr(e.args[0])})"
            if prop in ("delete", "remove", "discard") and len(e.args) == 1:
                return f"{obj_code}.discard({_emit_expr(e.args[0])})"
            # default method call
            args_code = ", ".join(_emit_expr(a) for a in e.args)
            return f"{obj_code}.{prop}({args_code})"

        # fallback call
        callee_code = _emit_expr(e.callee)
        args_code = ", ".join(_emit_expr(a) for a in e.args)
        return f"{callee_code}({args_code})"

    # Array literal -> python list
    if isinstance(e, ArrayLitIR):
        elems = ", ".join(_emit_expr(a) for a in e.elements)
        return f"[{elems}]"

    # Object literal -> dict
    if isinstance(e, ObjectLitIR):
        items = ", ".join(f"{repr(k)}: {_emit_expr(v)}" for k, v in e.props)
        return f"{{{items}}}"

    # Lambda -> python lambda
    if isinstance(e, LambdaIR):
        params = ", ".join(e.params)
        body = _emit_expr(e.body_expr)
        return f"lambda {params}: {body}"

    # Null coalesce
    if isinstance(e, NullCoalesceIR):
        left_code = _emit_expr(e.left)
        right_code = _emit_expr(e.right)
        return f"({left_code} if {left_code} is not None else {right_code})"

    # fallback
    return "None"


# === Statement emitter ===
def _try_missing_key_header(cond_ir: ExprIR) -> Optional[str]:
    """
    Convert pattern like (not MemberIR(computed=True)) into membership check:
      if key not in container:
    This handles JS idiom `if (!obj[key])` -> Python `if key not in obj:`.
    """
    if not isinstance(cond_ir, BinaryIR):
        return None
    if cond_ir.op != "not":
        return None
    right = cond_ir.right
    if not isinstance(right, MemberIR) or not right.computed:
        return None
    try:
        key_code = _emit_expr(right.prop)
        container_code = _emit_expr(right.obj)
    except Exception:
        return None
    return f"if {key_code} not in {container_code}:"


def _forcir_to_py_for(s: ForCIR) -> Optional[str]:
    """
    Recognize ForCIR patterns produced from range-like loops and produce a Python 'for' header.
    """
    init = s.init
    cond = s.cond
    step = s.step

    # init may be VarDeclIR or ExprStmtIR(AssignIR)
    if isinstance(init, VarDeclIR):
        varname = init.name
        start_expr = init.init
    elif isinstance(init, ExprStmtIR) and isinstance(init.expr, AssignIR) and isinstance(init.expr.left, IdentIR):
        varname = init.expr.left.name
        start_expr = init.expr.right
    else:
        return None

    # must be a simple comparison like "i < N" or "i <= N"
    if not isinstance(cond, BinaryIR):
        return None
    if not (isinstance(cond.left, IdentIR) and cond.left.name == varname):
        return None

    stop_expr = cond.right
    inclusive = False
    if cond.op == "<=":
        inclusive = True
    elif cond.op != "<":
        return None

    # detect step value (1, -1 or arbitrary)
    stp_val = None
    # case: step is an AssignIR like "i = i + 1" or "i = i - 1"
    if isinstance(step, AssignIR) and isinstance(step.left, IdentIR):
        r = step.right
        if isinstance(r, BinaryIR) and isinstance(r.left, IdentIR) and r.left.name == varname:
            if r.op == "+":
                stp_val = r.right
            elif r.op == "-":
                # represent negative step as Literal -1 * value? keep as -(value) expression
                stp_val = r.right  # caller will format sign by op
    # case: step wrapped in ExprStmtIR containing AssignIR
    if isinstance(step, ExprStmtIR) and isinstance(step.expr, AssignIR):
        assign = step.expr
        if isinstance(assign.left, IdentIR) and isinstance(assign.right, BinaryIR) and isinstance(assign.right.left, IdentIR) and assign.right.left.name == varname:
            if assign.right.op == "+" or assign.right.op == "-":
                stp_val = assign.right.right

    # step can also be an INC/DEC call: INC(i) or DEC(i)
    if stp_val is None:
        if isinstance(step, CallIR) and isinstance(step.callee, IdentIR):
            if step.callee.name == "INC":
                stp_val = LiteralIR(1)
            elif step.callee.name == "DEC":
                stp_val = LiteralIR(-1)
        if isinstance(step, ExprStmtIR) and isinstance(step.expr, CallIR) and isinstance(step.expr.callee, IdentIR):
            if step.expr.callee.name == "INC":
                stp_val = LiteralIR(1)
            elif step.expr.callee.name == "DEC":
                stp_val = LiteralIR(-1)

    if stp_val is None:
        return None

    start_code = _emit_expr(start_expr)
    stop_code = _emit_expr(stop_expr)
    step_code = _emit_expr(stp_val)

    # adjust for inclusive range (<=)
    if inclusive:
        stop_code = f"({stop_code} + 1)"

    # Helper: check if start_expr is literal 0 and step is literal 1
    is_start_zero = isinstance(start_expr, LiteralIR) and getattr(start_expr, "value", None) == 0
    is_step_one = isinstance(stp_val, LiteralIR) and getattr(stp_val, "value", None) == 1
    is_step_minus_one = isinstance(stp_val, LiteralIR) and getattr(stp_val, "value", None) == -1

    # Build appropriate range(...) header
    if is_start_zero and is_step_one:
        # range(stop)
        return f"for {varname} in range({stop_code}):"
    if is_start_zero:
        return f"for {varname} in range(0, {stop_code}, {step_code}):"
    if is_step_one:
        return f"for {varname} in range({start_code}, {stop_code}):"
    # support negative step (descending loops)
    return f"for {varname} in range({start_code}, {stop_code}, {step_code}):"


def _emit_stmt(s, indent: int, declared: set = None) -> str:
    """Emit a statement (StmtIR) as Python source (with trailing newline)."""
    if declared is None:
        declared = set()
    I = "    " * indent

    # VarDeclIR -> assignment
    if isinstance(s, VarDeclIR):
        init_code = _emit_expr(s.init) if getattr(s, "init", None) is not None else "None"
        # If this variable is a memory-var, store in __memory dict rather than local var
        if s.name in _current_mem_vars:
            return f"{I}__memory[{repr(s.name)}] = {init_code}\n"
        return f"{I}{s.name} = {init_code}\n"

    # ExprStmtIR -> single expression as a statement
    if isinstance(s, ExprStmtIR):
        expr = s.expr

        # --- Handle INC/DEC as statements (preferred) ---
        if isinstance(expr, CallIR) and isinstance(expr.callee, IdentIR):
            if expr.callee.name == "INC" and expr.args:
                return f"{I}{_emit_expr(expr.args[0])} += 1\n"
            if expr.callee.name == "DEC" and expr.args:
                return f"{I}{_emit_expr(expr.args[0])} -= 1\n"

        # Generic expression: skip if expression emits "None"
        code = _emit_expr(expr)
        if code == "None":
            return ""
        return f"{I}{code}\n"

    # Return
    if isinstance(s, ReturnIR):
        if s.expr is None:
            return f"{I}return\n"
        return f"{I}return {_emit_expr(s.expr)}\n"

    # ---------- For (C-style) ----------
    if isinstance(s, ForCIR):
        # Try to generate a Pythonic for-range if pattern matches
        head = _forcir_to_py_for(s)
        if head:
            out = f"{I}{head}\n"
            out += _emit_block(s.body, indent + 1)
            return out

        # ---------- fallback to while loop ----------
        out = ""

        # --- init ---
        if isinstance(s.init, VarDeclIR):
            # emit var declaration/initialization line
            out += _emit_stmt(s.init, indent)
        elif isinstance(s.init, ExprStmtIR):
            # If it's an assignment like i = 0, emit clean assignment
            if isinstance(s.init.expr, AssignIR) and isinstance(s.init.expr.left, IdentIR):
                left_name = s.init.expr.left.name
                right_code = _emit_expr(s.init.expr.right)
                if right_code != "None":
                    out += f"{I}{left_name} = {right_code}\n"
            else:
                init_code = _emit_expr(s.init.expr)
                if init_code != "None":
                    out += f"{I}{init_code}\n"
        elif s.init is not None:
            init_code = _emit_expr(s.init)
            if init_code != "None":
                out += f"{I}{init_code}\n"

        # --- condition ---
        cond_code = _emit_expr(s.cond) if s.cond is not None else "True"
        out += f"{I}while {cond_code}:\n"

        # --- loop body ---
        out += _emit_block(s.body, indent + 1)

        # --- step (append at end of loop body) ---
        step_code = ""
        step_expr = s.step.expr if isinstance(s.step, ExprStmtIR) else s.step

        # Detect patterns like i = i + 1 OR INC/DEC(...) and convert to +=/-=
        if isinstance(step_expr, AssignIR) and isinstance(step_expr.left, IdentIR):
            varname = step_expr.left.name
            r = step_expr.right
            if (isinstance(r, BinaryIR) and isinstance(r.left, IdentIR) 
                and r.left.name == varname and isinstance(r.right, LiteralIR)):
                if r.op == "+" and getattr(r.right, "value", None) == 1:
                    step_code = f"{varname} += 1"
                elif r.op == "-" and getattr(r.right, "value", None) == 1:
                    step_code = f"{varname} -= 1"
                else:
                    step_code = _emit_expr(step_expr)
            else:
                step_code = _emit_expr(step_expr)
        elif isinstance(step_expr, CallIR) and isinstance(step_expr.callee, IdentIR):
            if step_expr.callee.name == "INC" and step_expr.args:
                step_code = f"{_emit_expr(step_expr.args[0])} += 1"
            elif step_expr.callee.name == "DEC" and step_expr.args:
                step_code = f"{_emit_expr(step_expr.args[0])} -= 1"
            else:
                step_code = _emit_expr(step_expr)
        elif step_expr is not None:
            step_code = _emit_expr(step_expr)

        if step_code:
            out += f"{'    ' * (indent + 1)}{step_code}\n"

        return out

    # While loop
    if isinstance(s, WhileIR):
        return f"{I}while {_emit_expr(s.cond)}:\n" + _emit_block(s.body, indent + 1)

    # If
    if isinstance(s, IfIR):
        header = _try_missing_key_header(s.cond)
        if header:
            out = f"{I}{header}\n"
        else:
            cond_code = _emit_expr(s.cond)
            out = f"{I}if {cond_code}:\n"
        out += _emit_block(s.then, indent + 1)
        if s.else_:
            out += f"{I}else:\n"
            out += _emit_block(s.else_, indent + 1)
        return out

    # Break / Continue / Pass
    if isinstance(s, BreakIR):
        return f"{I}break\n"
    if isinstance(s, ContinueIR):
        return f"{I}continue\n"
    if isinstance(s, PassIR):
        return f"{I}pass\n"

    # BlockIR -> inline block
    if isinstance(s, BlockIR):
        return _emit_block(s, indent, declared)

    # DestructuringIR -> tuple unpack
    if isinstance(s, DestructuringIR):
        names = ", ".join(s.names)
        val = _emit_expr(s.value)
        return f"{I}{names} = {val}\n"

    # fallback - try to print expr attribute but skip None
    try:
        if hasattr(s, "expr"):
            code = _emit_expr(s.expr)
            if code == "None":
                return ""
            return f"{I}{code}\n"
    except Exception:
        pass

    return ""


def _emit_block(b: BlockIR, indent: int, declared: set = None) -> str:
    if declared is None:
        declared = set()
    out = ""
    for st in b.stmts:
        out += _emit_stmt(st, indent, declared)
    if not b.stmts:
        out = ("    " * indent) + "pass\n"
    return out


def _emit_func(f: FunctionDeclIR) -> str:
    """
    Emit a Python function. Before emitting, analyze the function body to see
    whether any ADDR(...) uses exist; if so, mark those variables and
    rewrite variable storage to __memory dict within the function.
    """
    global _replace_this_ident, _current_mem_vars

    # collect ADDR targets used inside this function
    mem_targets: Set[str] = set()
    # scan function body
    for st in f.body.stmts:
        _collect_addr_targets_in_stmt(st, mem_targets)

    # prepare params list (with defaults)
    async_prefix = "async " if (f.attrs and f.attrs.get("async")) else ""
    params = []
    for p in f.params:
        if p.default is not None:
            params.append(f"{p.name}={_emit_expr(p.default)}")
        else:
            params.append(p.name)
    head = f"{async_prefix}def {f.name}({', '.join(params)}):\n"

    # emit body, but set _current_mem_vars during emission
    prev_mem_vars = _current_mem_vars
    _current_mem_vars = mem_targets.copy()

    body_lines = ""
    # If there are memory vars, emit an initial memory dict and (optionally) initialize keys to None
    if _current_mem_vars:
        # create a memory dict
        body_lines += "    __memory = {}\n"
        # Note: actual variable initializations will be emitted as
        # VarDeclIR statements transformed into __memory['name'] = init

    # Generate the rest of the function body (the function's BlockIR)
    body_lines += _emit_block(f.body, 1)

    _current_mem_vars = prev_mem_vars

    if not body_lines.strip():
        body_lines = "    pass\n"

    return head + body_lines + "\n"


def _emit_class(c: ClassDeclIR) -> str:
    global _replace_this_ident
    out = f"class {c.name}"
    if getattr(c, "super", None):
        out += f"({c.super})"
    out += ":\n"

    if not c.fields and not c.methods:
        out += "    pass\n\n"
        return out

    for field in c.fields:
        if field.init is not None:
            out += f"    {field.name} = {_emit_expr(field.init)}\n"
        else:
            out += f"    {field.name} = None\n"

    for m in c.methods:
        method_name = "__init__" if m.name in ("__init__", "constructor") else m.name
        params = [p.name for p in m.params]
        if not params or params[0] != "self":
            params = ["self"] + params
        param_list = ", ".join(params)
        out += f"    def {method_name}({param_list}):\n"
        prev = _replace_this_ident
        _replace_this_ident = True
        out += _emit_block(m.body, 2)
        _replace_this_ident = prev
        out += "\n"

    out += "\n"
    return out


def generate_py(module: ModuleIR) -> str:
    """Top-level generator: ModuleIR -> Python source string."""
    parts = []
        # Inject C compatibility stubs at the top of the file
    header = [
        "NULL = None",
        "def malloc(size): return type('CNode', (), {})()",
        "def free(ptr): pass",
    ]
    parts.append("\n".join(header) + "\n\n")

    for d in module.decls:
        if isinstance(d, FunctionDeclIR):
            parts.append(_emit_func(d))
        elif isinstance(d, VarDeclIR):
            parts.append(_emit_stmt(d, 0, declared=set()))
        elif isinstance(d, ClassDeclIR):
            parts.append(_emit_class(d))
        elif isinstance(d, (ExprStmtIR, IfIR, WhileIR, ForCIR, BreakIR, ContinueIR, PassIR, DestructuringIR)):
            parts.append(_emit_stmt(d, 0, declared=set()))
        else:
            try:
                parts.append(_emit_stmt(d, 0, declared=set()))
            except Exception:
                pass
    return "".join(parts)
