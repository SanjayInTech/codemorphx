# codemorphx/codegen/c_codegen.py
"""
IR -> C code generator for CodeMorphX.

Produces simple, readable C from CodeMorphX IR.
Heuristics & features:
 - Basic type inference (int, double, char*, void*, ptr)
 - Functions with parameter types and inferred return types
 - Local/global variable declarations
 - If/Else, While, For conversion
 - ForCIR -> for(init; cond; step)
 - Member (struct.field) and computed indexing (arr[idx])
 - Pointer helpers: ADDR(x) -> &x, DEREF(p) -> * (p)
 - Malloc/free & printf passthrough
 - Array literals -> static initializer where possible
 - Basic mapping for boolean / None values
Limitations:
 - Type inference is heuristic; complex Python constructs may need manual tuning.
 - Struct vs pointer field access: we parenthesize deref results to keep expressions valid.
"""
from typing import Dict, Optional, Set, List
from codemorphx.ir import (
    ModuleIR, FunctionDeclIR, ClassDeclIR, ParamIR,
    BlockIR, VarDeclIR, ReturnIR, ExprStmtIR, ForCIR,
    IdentIR, LiteralIR, CallIR, MemberIR, AssignIR,
    BinaryIR, TemplateIR, ExprIR, ArrayLitIR, ObjectLitIR,
    IfIR, WhileIR, BreakIR, ContinueIR, PassIR, LambdaIR,
    DestructuringIR, NullCoalesceIR
)

# Collect lambda function definitions produced while emitting expressions.
# These get appended by _emit_expr and inserted into the module output by generate_c.
_LAMBDA_DEFS: list = []
_LAMBDA_COUNTER: int = 0


# ---------- Utilities ----------
def _c_escape_str(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

def _emit_literal_value(v):
    """Return a C literal for a Python value used in IR."""
    if v is None:
        return "NULL"
    if v is True:
        return "1"
    if v is False:
        return "0"
    if isinstance(v, str):
        # escape double quotes and backslashes
        s = v.replace("\\", "\\\\").replace('"', '\\"')
        return f"\"{s}\""
    # numbers
    return str(v)


# Basic type names used in inference
INT = "int"
DOUBLE = "double"
CHARPTR = "char *"
VOIDPTR = "void *"

# ---------- Type inference ----------


def _infer_type_from_expr(e: ExprIR, local_types: Dict[str, str]) -> str:
    """Heuristic type inference for expressions."""
    if e is None:
        return INT

    if isinstance(e, LiteralIR):
        return _infer_type_from_literal(e)

    if isinstance(e, IdentIR):
        return local_types.get(e.name, INT)

    if isinstance(e, MemberIR):
        return INT

    if isinstance(e, ArrayLitIR):
        if e.elements:
            return _infer_type_from_expr(e.elements[0], local_types)
        return INT

    if isinstance(e, CallIR):
        # special-case known calls
        if isinstance(e.callee, IdentIR):
            name = e.callee.name
            # common allocators -> void*
            if name in ("malloc", "calloc", "realloc"):
                return VOIDPTR
            # input() -> string
            if name in ("input", "cmx_input"):
                return CHARPTR
            # address-of sentinel -> pointer to base
            if name == "ADDR":
                if e.args and isinstance(e.args[0], IdentIR):
                    base = local_types.get(e.args[0].name, INT)
                    # normalize pointer notation
                    return f"{base}*"
                return VOIDPTR
            # deref -> base type if pointer known
            if name == "DEREF":
                if e.args and isinstance(e.args[0], IdentIR):
                    t = local_types.get(e.args[0].name)
                    if t and t.endswith("*"):
                        return t[:-1].strip()
                return INT
            if name == "sizeof":
                return INT
            if name == "printf":
                return INT
        # fallback
        return INT

    if isinstance(e, BinaryIR):
        l = _infer_type_from_expr(e.left, local_types)
        r = _infer_type_from_expr(e.right, local_types)
        if DOUBLE in (l, r):
            return DOUBLE
        if CHARPTR in (l, r):
            return CHARPTR
        return INT

    if isinstance(e, AssignIR):
        return _infer_type_from_expr(e.right, local_types)

    return INT


def _infer_type_from_literal(lit: LiteralIR) -> str:
    v = lit.value
    if v is None:
        return VOIDPTR
    if isinstance(v, bool):
        return INT
    if isinstance(v, int):
        return INT
    if isinstance(v, float):
        return DOUBLE
    if isinstance(v, str):
        return CHARPTR
    return INT

# ---------- Expression emitter ----------
def _emit_expr(e, local_types=None):
    """
    Emit ExprIR -> C expression.

    local_types: optional dict mapping identifier -> inferred C type (string),
                 used to decide between '.' and '->' for member access.
    """
    if local_types is None:
        local_types = {}

    # ---------- helpers ----------
    def _escape_c_string(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    def _emit_lit_value(v):
        # Prefer an upstream helper if present, else fall back to sensible C literals.
        try:
            # If your module defines _emit_literal_value for C, use it.
            return _emit_literal_value(v)
        except Exception:
            if v is None:
                return "NULL"
            if v is True:
                return "1"
            if v is False:
                return "0"
            if isinstance(v, str):
                return f"\"{_escape_c_string(v)}\""
            # numbers and others
            return repr(v)

    def _guess_fmt_for_expr(expr):
        # Heuristic: pick a printf format token for an expression.
        if isinstance(expr, LiteralIR):
            val = expr.value
            if isinstance(val, str):
                return "%s"
            if isinstance(val, float):
                return "%f"
            return "%d"
        # default to integer-like
        return "%d"

    def _is_homogeneous_literals(elems, pytype):
        if not elems:
            return False
        for el in elems:
            if not isinstance(el, LiteralIR):
                return False
            if pytype == int and not isinstance(el.value, int):
                return False
            if pytype == float and not (isinstance(el.value, float) or isinstance(el.value, int)):
                return False
            if pytype == str and not isinstance(el.value, str):
                return False
        return True

    def _format_printf_from_args(args):
        # args: list of ExprIR
        if not args:
            return 'printf("\\n")'

        first = args[0]
        # If first is a literal string, use it as format
        if isinstance(first, LiteralIR) and isinstance(first.value, str):
            fmt = _escape_c_string(first.value)
            if not fmt.endswith("\\n"):
                fmt += "\\n"
            rest = ", ".join(_emit_expr(a, local_types) for a in args[1:]) if len(args) > 1 else ""
            return f'printf("{fmt}"' + (f", {rest}" if rest else "") + ")"

        # Otherwise build a simple format string based on types
        fmt_parts = []
        c_args = []
        for a in args:
            fmt_parts.append(_guess_fmt_for_expr(a))
            c_args.append(_emit_expr(a, local_types))
        fmt = " ".join(fmt_parts) + "\\n"
        return f'printf("{fmt}", {", ".join(c_args)})'

    def _template_to_printf(tmpl: "TemplateIR"):
        # Convert TemplateIR (parts list of strings and ExprIR) => printf(...)
        fmt_parts = []
        args_list = []
        for p in tmpl.parts:
            if isinstance(p, str):
                fmt_parts.append(_escape_c_string(p))
            else:
                # expression placeholder: choose format based on guess
                fmt = _guess_fmt_for_expr(p)
                fmt_parts.append(fmt)
                args_list.append(_emit_expr(p, local_types))
        fmt = "".join(fmt_parts)
        if not fmt.endswith("\\n"):
            fmt += "\\n"
        if args_list:
            return f'printf("{fmt}", {", ".join(args_list)})'
        else:
            return f'printf("{fmt}")'

    # ---------- Base cases ----------
    if e is None:
        return "NULL"
    if isinstance(e, IdentIR):
        # identifiers: possibly replace reserved names in caller if needed
        return e.name
    if isinstance(e, LiteralIR):
        return _emit_lit_value(e.value)

    # ---------- TemplateIR (string interpolation) ----------
    if isinstance(e, TemplateIR):
        # Use printf-style output for template interpolations
        return _template_to_printf(e)

    # ---------- Array literal ----------
    if isinstance(e, ArrayLitIR):
        elems = e.elements or []
        # emit native C compound literal when homogeneous
        if _is_homogeneous_literals(elems, int):
            vals = ", ".join(str(int(el.value)) for el in elems)
            return f"(int[]){{{vals}}}"
        if _is_homogeneous_literals(elems, float):
            vals = ", ".join(str(float(el.value)) for el in elems)
            return f"(double[]){{{vals}}}"
        if _is_homogeneous_literals(elems, str):
            vals = ", ".join(f"\"{_escape_c_string(el.value)}\"" for el in elems)
            return f"(const char*[]){{{vals}}}"
        # fallback: project helper or NULL placeholder
        try:
            vals = ", ".join(_emit_expr(el, local_types) for el in elems)
            # Generic compound literal is risky; prefer to use project helper
            return f"cmx_array_from_values({{{vals}}})"
        except Exception:
            return "NULL"

    # ---------- Object literal (map/struct) ----------
    if isinstance(e, ObjectLitIR):
        # If props are string keys mapping to simple values, prefer cmx_map helper
        try:
            entries = ", ".join(f"\"{k}\", {_emit_expr(v, local_types)}" for k, v in e.props)
            return f"cmx_map_from_pairs({{{entries}}})"
        except Exception:
            return "NULL"

    # ---------- Member (obj.prop or obj[expr]) ----------
    if isinstance(e, MemberIR):
        obj_code = _emit_expr(e.obj, local_types)
        if not e.computed:
            # non-computed property
            prop_code = e.prop if isinstance(e.prop, str) else _emit_expr(e.prop, local_types)
            # decide between . and -> using local_types heuristics
            if isinstance(e.obj, IdentIR):
                base_t = local_types.get(e.obj.name)
                if isinstance(base_t, str) and base_t.endswith("*"):
                    return f"{obj_code}->{prop_code}"
            # if obj_code looks like pointer/expression, favor ->
            if any(tok in obj_code for tok in ("->", "*", "[")) or obj_code.endswith(")"):
                return f"{obj_code}->{prop_code}"
            return f"{obj_code}.{prop_code}"
        # computed property -> array/index access
        idx_code = _emit_expr(e.prop, local_types) if isinstance(e.prop, ExprIR) else str(e.prop)
        return f"{obj_code}[{idx_code}]"

    # ---------- Binary operators ----------
    if isinstance(e, BinaryIR):
        # unary minus encoded as (None - x)
        if e.op == "-" and isinstance(e.left, LiteralIR) and e.left.value is None:
            return f"-{_emit_expr(e.right, local_types)}"

        # logical not
        if e.op == "not":
            operand = getattr(e, "right", None) or getattr(e, "left", None)
            return f"(!{_emit_expr(operand, local_types)})"

        # power operator
        if e.op == "**":
            # if exponent is 0.5 -> sqrt
            if isinstance(e.right, LiteralIR) and float(e.right.value) == 0.5:
                return f"sqrt((double){_emit_expr(e.left, local_types)})"
            return f"pow((double){_emit_expr(e.left, local_types)}, (double){_emit_expr(e.right, local_types)})"

        # "in" / "not in" -> helper functions or fallback
        if e.op == "in":
            if isinstance(e.right, IdentIR):
                return f"cmx_map_has({_emit_expr(e.right, local_types)}, {_emit_expr(e.left, local_types)})"
            if isinstance(e.right, ArrayLitIR):
                return f"cmx_array_includes({_emit_expr(e.right, local_types)}, {_emit_expr(e.left, local_types)})"
            return "0"
        if e.op == "not in":
            if isinstance(e.right, IdentIR):
                return f"!cmx_map_has({_emit_expr(e.right, local_types)}, {_emit_expr(e.left, local_types)})"
            if isinstance(e.right, ArrayLitIR):
                return f"!cmx_array_includes({_emit_expr(e.right, local_types)}, {_emit_expr(e.left, local_types)})"
            return "1"

        # C-style printf formatting via BinaryIR "%" with left-literal format string
        if e.op == "%" and isinstance(e.left, LiteralIR) and isinstance(e.left.value, str):
            fmt = _escape_c_string(e.left.value)
            if not fmt.endswith("\\n"):
                fmt += "\\n"
            if isinstance(e.right, ArrayLitIR):
                args = ", ".join(_emit_expr(arg, local_types) for arg in e.right.elements)
                return f'printf("{fmt}", {args})'
            else:
                right = _emit_expr(e.right, local_types)
                return f'printf("{fmt}", {right})'

        # default op mapping (and/or)
        op_map = {"and": "&&", "or": "||", "&&": "&&", "||": "||"}
        op = op_map.get(e.op, e.op)
        return f"({_emit_expr(e.left, local_types)} {op} {_emit_expr(e.right, local_types)})"

    # ---------- Assignment ----------
    if isinstance(e, AssignIR):
        return f"{_emit_expr(e.left, local_types)} {e.op} {_emit_expr(e.right, local_types)}"

    # ---------- Call expressions ----------
    if isinstance(e, CallIR):
        # TERNARY represented in some frontends as CallIR(IdentIR("TERNARY"), [cond, a, b])
        if isinstance(e.callee, IdentIR) and e.callee.name == "TERNARY":
            if len(e.args) >= 3:
                cond = _emit_expr(e.args[0], local_types)
                a = _emit_expr(e.args[1], local_types)
                b = _emit_expr(e.args[2], local_types)
                return f"(({cond}) ? ({a}) : ({b}))"
            # fallback
        # ADDR/DEREF mapping
        if isinstance(e.callee, IdentIR) and e.callee.name == "ADDR":
            if e.args and isinstance(e.args[0], IdentIR):
                return f"&{e.args[0].name}"
            if e.args:
                return f"&({_emit_expr(e.args[0], local_types)})"
            return "(void*)0"
        if isinstance(e.callee, IdentIR) and e.callee.name == "DEREF":
            return f"*{_emit_expr(e.args[0], local_types)}" if e.args else "0"

        # printf(...) -> format-aware emitter
        if isinstance(e.callee, IdentIR) and e.callee.name == "printf":
            return _format_printf_from_args(e.args or [])

        # console.log -> printf
        if isinstance(e.callee, MemberIR) and isinstance(e.callee.obj, IdentIR) \
           and e.callee.obj.name == "console" and e.callee.prop == "log":
            return _format_printf_from_args(e.args or [])

        # input -> project helper
        if isinstance(e.callee, IdentIR) and e.callee.name == "input":
            arg = _emit_expr(e.args[0], local_types) if e.args else "\"\""
            return f"cmx_input({arg})"

        # Object.keys/values/entries -> project helpers
        if isinstance(e.callee, IdentIR) and e.callee.name in ("Object.keys", "Object.values", "Object.entries"):
            if e.args:
                obj = _emit_expr(e.args[0], local_types)
                return {
                    "Object.keys": f"cmx_map_keys({obj})",
                    "Object.values": f"cmx_map_values({obj})",
                    "Object.entries": f"cmx_map_entries({obj})",
                }[e.callee.name]
            return "NULL"

        # Member method calls (array/dict operations)
        if isinstance(e.callee, MemberIR):
            obj_code = _emit_expr(e.callee.obj, local_types)
            prop = e.callee.prop if not e.callee.computed else None
            args_code = ", ".join(_emit_expr(a, local_types) for a in e.args)
            if prop == "push":
                return f"cmx_array_push({obj_code}, {args_code})"
            if prop == "pop":
                return f"cmx_array_pop({obj_code})"
            if prop == "shift":
                return f"cmx_array_shift({obj_code})"
            if prop == "splice":
                return f"cmx_array_splice({obj_code}, {args_code})"
            if prop == "includes":
                return f"cmx_array_includes({obj_code}, {args_code})"
            if prop == "indexOf":
                return f"cmx_array_indexof({obj_code}, {args_code})"
            callee_code = f"{obj_code}->{prop}" if prop else f"{obj_code}[{_emit_expr(e.callee.prop, local_types)}]"
            return f"{callee_code}({args_code})"

        # Constructor-like calls -> C compound literal for struct
        if isinstance(e.callee, IdentIR) and e.callee.name and e.callee.name[0].isupper():
            args_code = ", ".join(_emit_expr(a, local_types) for a in e.args)
            return f"({e.callee.name}){{{args_code}}}"

        # Generic call fallback
        callee_code = _emit_expr(e.callee, local_types) if not isinstance(e.callee, IdentIR) else e.callee.name
        args_code = ", ".join(_emit_expr(a, local_types) for a in e.args)
        return f"{callee_code}({args_code})"

    # ---------- Null coalesce -> (left != NULL ? left : right) ----------
    try:
        if getattr(e, "__class__", None).__name__ == "NullCoalesceIR":
            left_code = _emit_expr(e.left, local_types)
            right_code = _emit_expr(e.right, local_types)
            return f"(({left_code}) != NULL ? ({left_code}) : ({right_code}))"
    except Exception:
        pass

    # ---------- Lambda ---------- (emit small static function and return name)
    if isinstance(e, LambdaIR):
        global _LAMBDA_DEFS, _LAMBDA_COUNTER
        try:
            _LAMBDA_COUNTER += 1
        except Exception:
            _LAMBDA_COUNTER = 1
        func_name = f"__lambda_{_LAMBDA_COUNTER}"
        param_list = ", ".join(f"int {p}" for p in e.params) or "void"
        body = _emit_expr(e.body_expr, local_types)
        func_def = f"int {func_name}({param_list}) {{ return {body}; }}\n"
        try:
            _LAMBDA_DEFS.append(func_def)
        except Exception:
            _LAMBDA_DEFS = [func_def]
        return func_name

    # ---------- Fallback ----------
    return "/* unhandled expr */ 0"

# ---------- Statement emitter ----------
def _emit_stmt(s, indent: int, local_types=None, declared: set = None) -> str:
    """
    Emit a statement in C code from IR.
    """
    global _LAMBDA_DEFS, _LAMBDA_COUNTER
    if "_LAMBDA_DEFS" not in globals():
        _LAMBDA_DEFS = []
    if "_LAMBDA_COUNTER" not in globals():
        _LAMBDA_COUNTER = 0

    if declared is None:
        declared = set()
    if local_types is None:
        local_types = {}

    I = "    " * indent
    out = ""

    # VarDeclIR
    if isinstance(s, VarDeclIR):
        # Lambda init -> emit function and pointer
        if isinstance(getattr(s, "init", None), LambdaIR):
            _LAMBDA_COUNTER += 1
            fname = f"__lambda_{_LAMBDA_COUNTER}"
            params = ", ".join(f"int {p}" for p in s.init.params) or "void"
            body = _emit_expr(s.init.body_expr, local_types)
            func_def = f"int {fname}({params}) {{ return {body}; }}\n"
            _LAMBDA_DEFS.append(func_def)
            if s.name not in declared:
                declared.add(s.name)
                local_types[s.name] = f"int(*)({params})"
                return f"{I}int (*{s.name})({params}) = {fname};\n"
            return f"{I}{s.name} = {fname};\n"

        init_node = getattr(s, "init", None)
        try:
            typename = _infer_type_from_expr(init_node, local_types) if init_node is not None else "int"
        except Exception:
            typename = "int"

        # array literal to C array
        if isinstance(init_node, ArrayLitIR):
            elems = init_node.elements or []
            if elems and all(isinstance(el, LiteralIR) and isinstance(el.value, int) for el in elems):
                vals = ", ".join(str(int(el.value)) for el in elems)
                n = len(elems)
                if s.name not in declared:
                    declared.add(s.name)
                    local_types[s.name] = "int[]"
                    return f"{I}int {s.name}[{n}] = {{{vals}}};\n"
                else:
                    return f"{I}/* reassign array */ memcpy({s.name}, (int[]){{{vals}}}, sizeof(int)*{n});\n"

        init_code = _emit_expr(init_node, local_types) if init_node is not None else "0"
        if s.name not in declared:
            declared.add(s.name)
            local_types[s.name] = typename
            return f"{I}{typename} {s.name} = {init_code};\n"
        else:
            return f"{I}{s.name} = {init_code};\n"

    # ExprStmtIR
    if isinstance(s, ExprStmtIR):
        expr_code = _emit_expr(s.expr, local_types)
        # convert INC/DEC sentinel calls if present in IR
        if isinstance(s.expr, CallIR) and isinstance(s.expr.callee, IdentIR):
            if s.expr.callee.name == "INC" and s.expr.args:
                return f"{I}{_emit_expr(s.expr.args[0], local_types)} += 1;\n"
            if s.expr.callee.name == "DEC" and s.expr.args:
                return f"{I}{_emit_expr(s.expr.args[0], local_types)} -= 1;\n"
        if "\n" in expr_code:
            lines = expr_code.rstrip("\n").splitlines()
            out_lines = []
            for i, ln in enumerate(lines):
                ln_str = ln.rstrip()
                if i == len(lines) - 1 and not ln_str.endswith(";") and not ln_str.endswith("}") and not ln_str.endswith("{"):
                    out_lines.append(I + ln_str + ";")
                else:
                    out_lines.append(I + ln_str)
            return "\n".join(out_lines) + "\n"
        if expr_code.strip() == "" or expr_code.strip().startswith("/*"):
            return I + expr_code.strip() + "\n"
        return f"{I}{expr_code};\n"

    # ReturnIR
    if isinstance(s, ReturnIR):
        if s.expr:
            return f"{I}return {_emit_expr(s.expr, local_types)};\n"
        return f"{I}return;\n"

    # ForCIR
    if isinstance(s, ForCIR):
        # init
        if isinstance(s.init, VarDeclIR):
            if s.init.name not in declared:
                try:
                    t = _infer_type_from_expr(s.init.init, local_types) if getattr(s.init, "init", None) is not None else "int"
                except Exception:
                    t = "int"
                init_val = _emit_expr(s.init.init, local_types) if getattr(s.init, "init", None) is not None else "0"
                init_code = f"{t} {s.init.name} = {init_val}"
                declared.add(s.init.name)
                local_types[s.init.name] = t
            else:
                init_code = f"{s.init.name} = {_emit_expr(s.init.init, local_types)}"
        elif isinstance(s.init, ExprStmtIR):
            if isinstance(s.init.expr, AssignIR) and isinstance(s.init.expr.left, IdentIR):
                init_code = f"{_emit_expr(s.init.expr.left, local_types)} = {_emit_expr(s.init.expr.right, local_types)}"
            else:
                init_code = _emit_expr(s.init.expr, local_types)
        elif s.init is None:
            init_code = ""
        else:
            init_code = _emit_expr(s.init, local_types)

        cond_code = _emit_expr(s.cond, local_types) if s.cond is not None else "1"

        step_node = s.step.expr if isinstance(s.step, ExprStmtIR) else s.step
        step_code = ""
        if isinstance(step_node, CallIR) and isinstance(step_node.callee, IdentIR):
            if step_node.callee.name == "INC" and step_node.args:
                step_code = f"{_emit_expr(step_node.args[0], local_types)} += 1"
            elif step_node.callee.name == "DEC" and step_node.args:
                step_code = f"{_emit_expr(step_node.args[0], local_types)} -= 1"
            else:
                step_code = _emit_expr(step_node, local_types)
        elif isinstance(step_node, AssignIR) and isinstance(step_node.left, IdentIR):
            varname = step_node.left.name
            r = step_node.right
            if isinstance(r, BinaryIR) and isinstance(r.left, IdentIR) and r.left.name == varname and isinstance(r.right, LiteralIR):
                if r.op == "+" and getattr(r.right, "value", None) == 1:
                    step_code = f"{varname} += 1"
                elif r.op == "-" and getattr(r.right, "value", None) == 1:
                    step_code = f"{varname} -= 1"
                else:
                    step_code = _emit_expr(step_node, local_types)
            else:
                step_code = _emit_expr(step_node, local_types)
        elif step_node is None:
            step_code = ""
        else:
            step_code = _emit_expr(step_node, local_types)

        if step_code.strip().startswith("/* unhandled expr */"):
            step_code = ""

        out += f"{I}for ({init_code}; {cond_code}; {step_code}) {{\n"
        out += _emit_block(s.body, indent + 1, local_types, declared)
        out += f"{I}}}\n"
        return out

    # WhileIR
    if isinstance(s, WhileIR):
        cond_code = _emit_expr(s.cond, local_types)
        out += f"{I}while ({cond_code}) {{\n"
        out += _emit_block(s.body, indent + 1, local_types, declared)
        out += f"{I}}}\n"
        return out

    # SwitchIR (if present)
    try:
        SwitchIR  # may not be defined in all codebases
    except NameError:
        SwitchIR = None
    if SwitchIR is not None and isinstance(s, SwitchIR):
        cond_code = _emit_expr(s.cond, local_types)
        out += f"{I}switch ({cond_code}) {{\n"
        for kind, val, body in s.cases:
            if kind == "case":
                out += f"{I}  case {_emit_expr(val, local_types)}:\n"
            else:
                out += f"{I}  default:\n"
            out += _emit_block(body, indent + 2, local_types, declared)
            out += f"{I}    break;\n"
        out += f"{I}}}\n"
        return out

    # IfIR
    if isinstance(s, IfIR):
        cond_code = _emit_expr(s.cond, local_types)
        out += f"{I}if ({cond_code}) {{\n"
        out += _emit_block(s.then, indent + 1, local_types, declared)
        out += f"{I}}}"
        if s.else_:
            out += " else {\n"
            out += _emit_block(s.else_, indent + 1, local_types, declared)
            out += f"{I}}}"
        out += "\n"
        return out

    # Break / Continue / Pass
    if isinstance(s, BreakIR):
        return f"{I}break;\n"
    if isinstance(s, ContinueIR):
        return f"{I}continue;\n"
    if isinstance(s, PassIR):
        return f"{I}/* pass */\n"

    # BlockIR
    if isinstance(s, BlockIR):
        return _emit_block(s, indent, local_types, declared)

    # DestructuringIR
    if isinstance(s, DestructuringIR):
        val_code = _emit_expr(s.value, local_types)
        lines = []
        for i, name in enumerate(s.names):
            lines.append(f"{I}int {name} = cmx_array_get({val_code}, {i});")
            declared.add(name)
            local_types[name] = "int"
        return "\n".join(lines) + "\n"

    # AssignIR stand-alone
    if isinstance(s, AssignIR):
        return f"{I}{_emit_expr(s.left, local_types)} {s.op} {_emit_expr(s.right, local_types)};\n"

    # fallback
    try:
        if hasattr(s, "expr"):
            code = _emit_expr(s.expr, local_types)
            return f"{I}{code};\n"
    except Exception:
        pass

    return f"{I}/* unhandled stmt: {type(s).__name__} */\n"
def _emit_block(b: BlockIR, indent: int, local_types=None, declared: set = None) -> str:
    """
    Emit a block of statements in C.
    - b: BlockIR containing a list of statements
    - indent: current indentation level
    - local_types: dict for tracking inferred variable types
    - declared: set of already-declared variable names
    """
    if local_types is None:
        local_types = {}
    if declared is None:
        declared = set()

    I = "    " * indent
    out_lines = []

    for st in b.stmts:
        out_lines.append(_emit_stmt(st, indent, local_types, declared))

    if not b.stmts:
        out_lines.append(f"{I}/* empty block */\n")

    return "".join(out_lines)


# ---------- Function emitter ----------
def _collect_return_types(f: FunctionDeclIR) -> Set[str]:
    """Scan function body to find return types (heuristic)."""
    types = set()
    def walk_stmt(s):
        if s is None:
            return
        if isinstance(s, ReturnIR):
            if s.expr is None:
                types.add("void")
            else:
                t = _infer_type_from_expr(s.expr, {})
                types.add(t)
        if isinstance(s, BlockIR):
            for st in s.stmts:
                walk_stmt(st)
        if isinstance(s, IfIR):
            walk_stmt(s.then)
            if s.else_:
                walk_stmt(s.else_)
        if isinstance(s, ForCIR):
            walk_stmt(s.body)
        if isinstance(s, WhileIR):
            walk_stmt(s.body)
        # expr statements may contain returns via nested calls rarely — skip
    walk_stmt(f.body)
    return types

def _choose_return_type(ret_types: Set[str]) -> str:
    if not ret_types:
        return "void"
    if "void" in ret_types and len(ret_types) == 1:
        return "void"
    if CHARPTR in ret_types:
        return CHARPTR
    if DOUBLE in ret_types:
        return DOUBLE
    normalized = set(rt.replace(" ", "") for rt in ret_types)
    if "cmx_array*" in normalized:
        return "cmx_array*"
    if "cmx_set*" in normalized:
        return "cmx_set*"
    return INT


def _emit_func(f: FunctionDeclIR) -> str:
    # Infer return type from body
    ret_types = _collect_return_types(f)
    rettype = _choose_return_type(ret_types)

    params = []
    for p in f.params:
        if p.type and p.type.startswith("funcptr"):
    # crude encoding: funcptr:return->param1,param2
            sig = p.type.split("funcptr:")[1]
            if "->" in sig:
                rettype, argtypes = sig.split("->")
                rettype = rettype or "int"
                args = [a.strip() for a in argtypes.split(",") if a.strip()]
                if not args:
                    arglist = "void"
                else:
                    arglist = ", ".join(args)
                params.append(f"{rettype} (*{p.name})({arglist})")
            else:
                params.append(f"int (*{p.name})(int)")

        else:
            ptype = p.type if p.type else "int"
            params.append(f"{ptype} {p.name}")


    params_code = ", ".join(params) if params else "void"
    head = f"{rettype} {f.name}({params_code}) {{\n"

    local_types, declared = {}, set()
    body_code = _emit_block(f.body, 1, local_types, declared)

    return head + body_code + "}\n\n"


# ---------- Class (struct) emitter ----------
def _emit_class(c: ClassDeclIR) -> str:
    # Emit as C struct with fields (all typed as int/void* heuristically)
    out = f"typedef struct {c.name} {{\n"
    for fld in c.fields:
        ftype = INT
        if fld.init is not None and isinstance(fld.init, LiteralIR):
            ftype = _infer_type_from_literal(fld.init)
        out += f"    {ftype} {fld.name};\n"
    out += f"}} {c.name};\n\n"
    return out

# ---------- Module emitter ----------
# ---------- Top-level generator ----------
def generate_c(module: ModuleIR) -> str:
    parts: List[str] = []
    headers = [
        "/* Generated by CodeMorphX c_codegen.py */",
        "#include <stdio.h>",
        "#include <stdlib.h>",
        "#include <string.h>",
        "#include <math.h>",
        "",
    ]
    parts.append("\n".join(headers))

    helpers = [
        "/* Basic helpers/emulations */",
        "/* malloc/free provided by stdlib.h */",
        "",
    ]
    parts.append("\n".join(helpers))

    # Ensure lambda defs global exist
    global _LAMBDA_DEFS, _LAMBDA_COUNTER
    if "_LAMBDA_DEFS" not in globals():
        _LAMBDA_DEFS = []
    if "_LAMBDA_COUNTER" not in globals():
        _LAMBDA_COUNTER = 0

    # flush any previously collected lambda defs
    if _LAMBDA_DEFS:
        parts.append("\n".join(_LAMBDA_DEFS) + "\n")
        _LAMBDA_DEFS.clear()
        _LAMBDA_COUNTER = 0

    main_found = False
    top_level_stmts: List = []
    lambda_defs_local: List[str] = []

    for d in module.decls:
        if isinstance(d, FunctionDeclIR):
            if d.name == "main":
                main_found = True
            parts.append(_emit_func(d))
        elif isinstance(d, VarDeclIR):
            if isinstance(d.init, LambdaIR):
                func_name = f"{d.name}_fn"
                params = ", ".join(f"int {p}" for p in d.init.params) or "void"
                body = _emit_expr(d.init.body_expr)
                lambda_defs_local.append(f"int {func_name}({params}) {{ return {body}; }}\n")
                parts.append(f"int (*{d.name})({params}) = {func_name};\n")
            else:
                t = "int"
                init_code = ""
                if d.init is not None:
                    try:
                        t = _infer_type_from_expr(d.init) or "int"
                    except Exception:
                        t = "int"
                    if isinstance(d.init, LiteralIR):
                        init_code = f" = {_emit_literal_value(d.init.value)}"
                    else:
                        init_code = f" = {_emit_expr(d.init)}"
                parts.append(f"{t} {d.name}{init_code};\n")
        elif isinstance(d, ClassDeclIR):
            parts.append(_emit_class(d))
        elif isinstance(d, (ExprStmtIR, IfIR, WhileIR, ForCIR, BreakIR, ContinueIR, PassIR, DestructuringIR)):
            top_level_stmts.append(d)
        else:
            try:
                parts.append(_emit_stmt(d, 0, {}, set()))
            except Exception:
                parts.append(f"/* Unhandled top-level: {type(d)} */\n")

    if lambda_defs_local:
        parts.insert(2, "\n".join(lambda_defs_local))

    if not main_found and top_level_stmts:
        parts.append("int main(void) {\n")
        for st in top_level_stmts:
            parts.append(_emit_stmt(st, 1, {}, set()))
        parts.append("    return 0;\n}\n")

    return "\n".join(parts)