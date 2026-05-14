# codemorphx/codegen/js_codegen.py
from codemorphx.ir import *
import re

# === Helpers ===
def _escape_backticks_and_backslashes(s: str) -> str:
    return s.replace("\\", "\\\\").replace("`", "\\`")

_replace_self_ident = False  # maps 'self' -> 'this' inside methods

def _emit_literal_value(v):
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, str):
        safe = _escape_backticks_and_backslashes(v)
        if "\n" in v:
            return f"`{safe}`"
        return f"\"{safe}\""
    return str(v)

def _emit_key_for_obj(k):
    if isinstance(k, str) and k.isidentifier():
        return k
    return f"\"{_escape_backticks_and_backslashes(str(k))}\""

def _format_percent_string(fmt: str, exprs: list) -> str:
    """Replace %s/%d/%f in fmt with template slots using exprs list."""
    i = 0
    def repl(m):
        nonlocal i
        if i < len(exprs):
            out = "${" + exprs[i] + "}"
        else:
            out = "${''}"
        i += 1
        return out
    js_fmt = re.sub(r"%[sdf]", repl, fmt)
    js_fmt = _escape_backticks_and_backslashes(js_fmt)
    js_fmt = js_fmt.replace("{", "{{").replace("}", "}}")
    return f"`{js_fmt}`"

# === Expression emitter ===
def _emit_expr(e: ExprIR, local_types: dict | None = None) -> str:
    """Emit an expression to JavaScript source (C -> JS oriented)."""
    if local_types is None:
        local_types = {}

    if e is None:
        return "null"

    import re

    def _escape_for_template(s: str) -> str:
        return s.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")

    def _printf_to_console(fmt: str, expr_codes: list[str]) -> str:
        fmt = fmt.replace("\\n", "")
        placeholder_token = "\0PCT\0"
        fmt2 = fmt.replace("%%", placeholder_token)

        matches = list(re.finditer(r"%[dfs]", fmt2))
        if matches:
            parts, last = [], 0
            for i, m in enumerate(matches):
                start, end = m.span()
                parts.append(_escape_for_template(fmt2[last:start]))
                if i < len(expr_codes):
                    token, expr_code = m.group(0), expr_codes[i]
                    if token == "%d":
                        parts.append("${Math.floor(" + expr_code + ")}")
                    elif token == "%f":
                        parts.append("${(" + expr_code + ").toFixed(2)}")
                    elif token == "%s":
                        parts.append("${String(" + expr_code + ")}")
                    else:
                        parts.append("${" + expr_code + "}")
                else:
                    s = fmt.replace('"', '\\"').replace("\n", "\\n")
                    if expr_codes:
                        return f'console.log("{s}", {", ".join(expr_codes)})'
                    return f'console.log("{s}")'
                last = end
            parts.append(_escape_for_template(fmt2[last:]))
            template_body = "".join(parts).replace(placeholder_token, "%")
            return f"console.log(`{template_body}`)"
        safe = _escape_for_template(fmt)
        return f'console.log(`{safe}`{", " + ", ".join(expr_codes) if expr_codes else ""})'

    # === Idents ===
    if isinstance(e, IdentIR):
        if globals().get("_replace_self_ident", False) and getattr(e, "name", "") == "self":
            return "this"
        return e.name

    # === Literals ===
    if isinstance(e, LiteralIR):
        try:
            return _emit_literal_value(e.value)
        except Exception:
            if isinstance(e.value, str):
                s = e.value.replace("\\", "\\\\").replace('"', '\\"')
                return f'"{s}"'
            if e.value is None:
                return "null"
            return str(e.value)

    # === Lambdas ===
    if isinstance(e, LambdaIR):
        params = ", ".join(e.params)
        body = _emit_expr(e.body_expr, local_types)
        return f"({params}) => ({body})"

    # === Arrays ===
    if isinstance(e, ArrayLitIR):
        return "[" + ", ".join(_emit_expr(a, local_types) for a in e.elements) + "]"

    # === Objects ===
    if isinstance(e, ObjectLitIR):
        items = [f"{_emit_key_for_obj(k)}: {_emit_expr(v, local_types)}" for k, v in e.props]
        return "{" + ", ".join(items) + "}"

    # === Templates ===
    if isinstance(e, TemplateIR):
        parts = []
        for p in e.parts:
            if isinstance(p, str):
                esc = globals().get("_escape_backticks_and_backslashes")
                parts.append(esc(p) if callable(esc) else _escape_for_template(p))
            else:
                parts.append("${" + _emit_expr(p, local_types) + "}")
        return f"`{''.join(parts)}`"

    # === Member access ===
    if isinstance(e, MemberIR):
        obj_code = _emit_expr(e.obj, local_types)
        if not e.computed:
            prop = e.prop if isinstance(e.prop, str) else _emit_expr(e.prop, local_types)
            return f"{obj_code}.{prop}"
        return f"{obj_code}[{_emit_expr(e.prop, local_types)}]"

    # === Updates (++/--) ===
    if isinstance(e, UpdateIR):
        arg = _emit_expr(e.arg, local_types)
        return f"{e.op}{arg}" if e.prefix else f"{arg}{e.op}"

    # === Binary ===
    if isinstance(e, BinaryIR):
        if e.op == "-" and isinstance(e.left, LiteralIR) and e.left.value is None:
            return f"-{_emit_expr(e.right, local_types)}"
        if e.op == "and":
            return f"({_emit_expr(e.left, local_types)} && {_emit_expr(e.right, local_types)})"
        if e.op == "or":
            return f"({_emit_expr(e.left, local_types)} || {_emit_expr(e.right, local_types)})"
        if e.op == "not":
            operand = getattr(e, "right", None) or getattr(e, "left", None)
            return f"!{_emit_expr(operand, local_types)}"
        if e.op == "in":
            return f"{_emit_expr(e.right, local_types)}.includes({_emit_expr(e.left, local_types)})"
        if e.op == "not in":
            return f"!{_emit_expr(e.right, local_types)}.includes({_emit_expr(e.left, local_types)})"
        if e.op == "%" and isinstance(e.left, LiteralIR) and isinstance(e.left.value, str):
            fmt, expr_codes = e.left.value, (
                [_emit_expr(el, local_types) for el in e.right.elements]
                if isinstance(e.right, ArrayLitIR) else [_emit_expr(e.right, local_types)]
            )
            return _printf_to_console(fmt, expr_codes)
        return f"({_emit_expr(e.left, local_types)} {e.op} {_emit_expr(e.right, local_types)})"

    # === Assign ===
    if isinstance(e, AssignIR):
        return f"{_emit_expr(e.left, local_types)} {e.op} {_emit_expr(e.right, local_types)}"

    # === Calls ===
    if isinstance(e, CallIR):
        callee = e.callee

        if isinstance(callee, IdentIR) and callee.name == "ADDR":
            return e.args[0].name if e.args and isinstance(e.args[0], IdentIR) else _emit_expr(e.args[0], local_types)
        if isinstance(callee, IdentIR) and callee.name == "DEREF":
            return _emit_expr(e.args[0], local_types) if e.args else "null"
        if isinstance(callee, IdentIR) and callee.name == "print":
            return f"console.log({', '.join(_emit_expr(a, local_types) for a in e.args)})" if e.args else "console.log()"
        if isinstance(callee, IdentIR) and callee.name == "printf":
            if not e.args:
                return "console.log()"
            if isinstance(e.args[0], LiteralIR) and isinstance(e.args[0].value, str):
                return _printf_to_console(e.args[0].value, [_emit_expr(a, local_types) for a in e.args[1:]])
            return f"console.log({', '.join(_emit_expr(a, local_types) for a in e.args)})"
        if isinstance(callee, IdentIR) and callee.name == "input":
            return f"prompt({_emit_expr(e.args[0], local_types)})" if e.args else "prompt()"
        if isinstance(callee, IdentIR) and callee.name == "TERNARY":
            if len(e.args) >= 3:
                return f"({_emit_expr(e.args[0], local_types)}) ? ({_emit_expr(e.args[1], local_types)}) : ({_emit_expr(e.args[2], local_types)})"
            return "/* invalid ternary */"
        if isinstance(callee, IdentIR) and callee.name and callee.name[0].isupper():
            return f"new {callee.name}({', '.join(_emit_expr(a, local_types) for a in e.args)})"

        if isinstance(callee, MemberIR):
            obj_code = _emit_expr(callee.obj, local_types)
            args_code = ", ".join(_emit_expr(a, local_types) for a in e.args)
            if not callee.computed:
                if callee.prop == "append":
                    return f"{obj_code}.push({args_code})"
                if callee.prop == "pop":
                    return f"{obj_code}.pop()"
                if callee.prop == "insert" and len(e.args) >= 2:
                    return f"{obj_code}.splice({_emit_expr(e.args[0], local_types)},0,{_emit_expr(e.args[1], local_types)})"
                if callee.prop == "keys":
                    return f"Object.keys({obj_code})"
                if callee.prop == "values":
                    return f"Object.values({obj_code})"
                if callee.prop == "items":
                    return f"Object.entries({obj_code})"
                return f"{obj_code}.{callee.prop}({args_code})"
            return f"{obj_code}[{_emit_expr(callee.prop, local_types)}]({args_code})"

        return f"{_emit_expr(callee, local_types)}({', '.join(_emit_expr(a, local_types) for a in e.args)})"

    # === Null coalesce ===
    if isinstance(e, NullCoalesceIR):
        return f"({_emit_expr(e.left, local_types)} ?? {_emit_expr(e.right, local_types)})"

    # === Fallback ===
    return "null"


# === Statement emitter ===
def _emit_stmt(s: StmtIR, indent: int, local_types: dict = None, declared: set = None) -> str:
    """
    Emit a single statement to JavaScript.

    - local_types: optional dict used for hints (struct pointer vs value).
    - declared: set of already-declared variable names in the current scope.
    This function is defensive about the exact signatures of _emit_expr/_emit_block
    in your file: it will call safe wrappers that try common signatures first.
    """
    # Safe wrappers so we work whether _emit_expr/_emit_block accept local_types or not
    def _emit_expr_safe(node):
        try:
            return _emit_expr(node, local_types)
        except TypeError:
            return _emit_expr(node)

    def _emit_block_safe(block_node, depth, ltypes, decls):
        # try a few plausible signatures for _emit_block
        try:
            return _emit_block(block_node, depth, ltypes, decls)
        except TypeError:
            try:
                return _emit_block(block_node, depth, decls)
            except TypeError:
                return _emit_block(block_node, depth)

    if declared is None:
        declared = set()
    if local_types is None:
        local_types = {}

    I = "  " * indent
    out = ""

    
    if isinstance(s, SwitchIR):
        cond_code = _emit_expr_safe(s.cond)
        out += f"{I}switch ({cond_code}) {{\n"
        for kind, expr, body in s.cases:
            if kind == "case":
                out += f"{I}  case {_emit_expr_safe(expr)}:\n"
                out += _emit_block_safe(body, indent + 2, local_types, declared)
                out += f"{I}    break;\n"
            elif kind == "default":
                out += f"{I}  default:\n"
                out += _emit_block_safe(body, indent + 2, local_types, declared)
        out += f"{I}}}\n"
        return out

    # ---------- VarDeclIR ----------
    if isinstance(s, VarDeclIR):
        init_code = None
        if s.init is not None:
            # arrays should become JS arrays: use safe emitter
            if isinstance(s.init, ArrayLitIR):
                init_code = _emit_expr_safe(s.init)
            else:
                init_code = _emit_expr_safe(s.init)

        kw = "let" if s.mutable else "const"

        # If already declared -> emit assignment only
        if s.name in declared:
            if init_code is not None:
                out += f"{I}{s.name} = {init_code};\n"
            # nothing otherwise
        else:
            declared.add(s.name)
            # record type hint placeholder (optional)
            local_types.setdefault(s.name, None)
            if init_code is not None:
                out += f"{I}{kw} {s.name} = {init_code};\n"
            else:
                out += f"{I}{kw} {s.name};\n"
        return out
    
    # ---------- ExprStmtIR ----------
    if isinstance(s, ExprStmtIR):
        expr = s.expr

        if isinstance(expr, CallIR) and isinstance(expr.callee, IdentIR):
            if expr.callee.name == "INC" and expr.args:
                return f"{I}{_emit_expr_safe(expr.args[0])}++;\n"
            if expr.callee.name == "DEC" and expr.args:
                return f"{I}{_emit_expr_safe(expr.args[0])}--;\n"
        # Assignment special-cases (lambda -> arrow)
        if isinstance(expr, AssignIR):
            left = expr.left
            right = expr.right

            # assign lambda to identifier -> arrow function
            if isinstance(right, LambdaIR) and isinstance(left, IdentIR) and expr.op == "=":
                params = ", ".join(right.params)
                body = _emit_expr_safe(right.body_expr)
                if left.name not in declared:
                    declared.add(left.name)
                    local_types[left.name] = f"funcptr({len(right.params)})"
                    return f"{I}let {left.name} = ({params}) => ({body});\n"
                return f"{I}{left.name} = ({params}) => ({body});\n"

            # fallback: normal assignment/augassign
            left_code = _emit_expr_safe(left)
            right_code = _emit_expr_safe(right)
            return f"{I}{left_code} {expr.op} {right_code};\n"

        # Generic expression: emit, preserve multi-line if returned
        expr_code = _emit_expr_safe(expr)
        if "\n" in expr_code:
            # indent multi-line expression properly
            lines = expr_code.rstrip("\n").splitlines()
            for ln in lines:
                out += I + ln + "\n"
            # if last line does not end with semicolon, add one to be safe
            if not expr_code.rstrip().endswith(";"):
                out += I + ";\n"
        else:
            out += f"{I}{expr_code};\n"
        return out

    # ---------- ReturnIR ----------
    if isinstance(s, ReturnIR):
        if s.expr is not None:
            return f"{I}return {_emit_expr_safe(s.expr)};\n"
        return f"{I}return;\n"

    # ---------- ForCIR (C-style for) ----------
    if isinstance(s, ForCIR):
        # init (could be VarDeclIR, ExprStmtIR, AssignIR, or None)
        init_code = ""
        if isinstance(s.init, VarDeclIR):
            name = s.init.name
            init_val = getattr(s.init, "init", None)
            if isinstance(init_val, ArrayLitIR):
                code_val = _emit_expr_safe(init_val)
                init_code = f"let {name} = {code_val}"
            elif init_val is not None:
                code_val = _emit_expr_safe(init_val)
                init_code = f"let {name} = {code_val}"
            else:
                init_code = f"let {name} = 0"
            declared.add(name)
            local_types.setdefault(name, None)
        elif isinstance(s.init, ExprStmtIR):
            # If init is an assignment like "i = 0", prefer to emit "let i = 0" on first declaration
            expr = s.init.expr
            # Check for simple assignment to an identifier (e.g. i = 0)
            if isinstance(expr, AssignIR) and isinstance(expr.left, IdentIR) and expr.op == "=":
                left_name = expr.left.name
                right_code = _emit_expr_safe(expr.right)
                init_code = f"let {left_name} = {right_code}"
                # mark declared so subsequent VarDeclIR won't repeat it
                declared.add(left_name)
                local_types.setdefault(left_name, None)
            else:
                init_code = _emit_expr_safe(expr)

        elif s.init is None:
            init_code = ""
        else:
            init_code = _emit_expr_safe(s.init)

        # condition
        cond_code = _emit_expr_safe(s.cond) if s.cond is not None else ""

        # step handling: try to detect i = i + 1 or INC/DEC
        step_candidate = s.step.expr if isinstance(s.step, ExprStmtIR) else s.step
        step_code = ""
        if isinstance(step_candidate, AssignIR) and isinstance(step_candidate.left, IdentIR):
            r = step_candidate.right
            if (isinstance(r, BinaryIR) and r.op == "+" and
                isinstance(r.left, IdentIR) and r.left.name == step_candidate.left.name and
                isinstance(r.right, LiteralIR) and r.right.value == 1):
                step_code = f"{step_candidate.left.name}++"
            elif (isinstance(r, BinaryIR) and r.op == "-" and
                  isinstance(r.left, IdentIR) and r.left.name == step_candidate.left.name and
                  isinstance(r.right, LiteralIR) and r.right.value == 1):
                step_code = f"{step_candidate.left.name}--"
            else:
                step_code = _emit_expr_safe(step_candidate)
        elif isinstance(step_candidate, CallIR) and isinstance(step_candidate.callee, IdentIR):
            # support IR that uses INC(x) / DEC(x) sentinel
            if step_candidate.callee.name == "INC" and step_candidate.args:
                step_code = f"{_emit_expr_safe(step_candidate.args[0])}++"
            elif step_candidate.callee.name == "DEC" and step_candidate.args:
                step_code = f"{_emit_expr_safe(step_candidate.args[0])}--"
            else:
                step_code = _emit_expr_safe(step_candidate)
        else:
            step_code = _emit_expr_safe(step_candidate) if step_candidate is not None else ""

        header_init = init_code.rstrip(";") if init_code else ""
        header_cond = cond_code or ""
        header_step = step_code.rstrip(";") if step_code else ""

        out += f"{I}for ({header_init}; {header_cond}; {header_step}) {{\n"
        out += _emit_block_safe(s.body, indent + 1, local_types, declared)
        out += f"{I}}}\n"
        return out

    # ---------- WhileIR ----------
    if isinstance(s, WhileIR):
        cond_code = _emit_expr_safe(s.cond)
        out += f"{I}while ({cond_code}) {{\n"
        out += _emit_block_safe(s.body, indent + 1, local_types, declared)
        out += f"{I}}}\n"
        return out

    # ---------- IfIR ----------
    if isinstance(s, IfIR):
        cond_code = _emit_expr_safe(s.cond)
        out += f"{I}if ({cond_code}) {{\n"
        out += _emit_block_safe(s.then, indent + 1, local_types, declared)
        out += f"{I}}}"
        if s.else_:
            out += " else {\n"
            out += _emit_block_safe(s.else_, indent + 1, local_types, declared)
            out += f"{I}}}"
        out += "\n"
        return out

    # ---------- Break / Continue / Pass ----------
    if isinstance(s, BreakIR):
        return f"{I}break;\n"
    if isinstance(s, ContinueIR):
        return f"{I}continue;\n"
    if isinstance(s, PassIR):
        return f"{I}// pass\n"

    # ---------- Block ----------
    if isinstance(s, BlockIR):
        return _emit_block_safe(s, indent, local_types, declared)

    # ---------- Destructuring ----------
    if isinstance(s, DestructuringIR):
        names = ", ".join(s.names)
        return f"{I}let [{names}] = {_emit_expr_safe(s.value)};\n"
    
    

    # ---------- Fallback ----------
    return f"{I}// unhandled stmt: {type(s).__name__}\n"

def _emit_block(block: BlockIR, indent: int, declared: set = None, local_types: dict = None) -> str:
    out = ""

    # Detect the correct field
    stmts = getattr(block, "statements", None)
    if stmts is None:
        stmts = getattr(block, "body", None)
    if stmts is None:
        stmts = getattr(block, "stmts", None)

    if stmts is None:
        return ""  # empty block fallback

    for st in stmts:
        out += _emit_stmt(st, indent, declared, local_types)
    return out


# === Function & Class emitters ===
def _emit_func(f: FunctionDeclIR) -> str:
    params = []
    for p in f.params:
        if getattr(p, "default", None) is not None:
            params.append(f"{p.name} = {_emit_expr(p.default)}")
        else:
            params.append(p.name)
    body_code = _emit_block(f.body, 1)
    # Add per-function memory only when referenced
    if "ADDR(" in body_code or "DEREF(" in body_code or "__memory[" in body_code:
        body_code = "  let __memory = {};\n" + body_code
    return f"function {f.name}({', '.join(params)}) {{\n{body_code}}}\n"

def _emit_class(c: ClassDeclIR) -> str:
    global _replace_self_ident
    out = f"class {c.name} {{\n"

    fields = getattr(c, "fields", []) or []

    # If no explicit constructor is defined, auto-generate one
    if not c.methods and fields:
        params = [f.name for f in fields]
        out += f"  constructor({', '.join(params)}) {{\n"
        for f in fields:
            out += f"    this.{f.name} = {f.name};\n"
        out += f"  }}\n"
    else:
        # Emit fields separately if constructor already exists
        for field in fields:
            if getattr(field, "init", None):
                out += f"  {field.name} = {_emit_expr(field.init)};\n"
            else:
                out += f"  {field.name};\n"

    # Emit methods (if any)
    for m in c.methods:
        method_name = "constructor" if m.name in ("__init__", "constructor") else m.name
        params = [p.name for p in m.params if getattr(p, "name", None) != "self"]
        prev = _replace_self_ident
        _replace_self_ident = True
        body_code = _emit_block(m.body, 2)
        _replace_self_ident = prev
        out += f"  {method_name}({', '.join(params)}) {{\n{body_code}  }}\n"

    out += "}\n"
    return out


# === Module emitter ===
def generate_js(module: ModuleIR, minimal: bool = True) -> str:
    """
    Emit JavaScript for a ModuleIR.
    minimal=True -> don't add the global runtime scaffolding header.
    minimal=False -> include legacy helpers (NULL, __memory, malloc, Node).
    """
    parts = []
    if not minimal:
        header = [
            "let NULL = null;",
            "let __memory = {};",
            "function malloc(size) { return { data: null, next: NULL }; }",
            "function free(ptr) { /* no-op */ }",
            "",
            "// Stack Node helper",
            "class Node {",
            "  constructor(data, next = NULL) {",
            "    this.data = data;",
            "    this.next = next;",
            "  }",
            "}",
            ""
        ]
        parts.append("\n".join(header))

    for d in module.decls:
        if isinstance(d, FunctionDeclIR):
            parts.append(_emit_func(d))
        elif isinstance(d, VarDeclIR):
            parts.append(_emit_stmt(d, 0, declared=set()))
        elif isinstance(d, ClassDeclIR):
            parts.append(_emit_class(d))
        elif isinstance(d, (ExprStmtIR, IfIR, WhileIR, ForCIR, BreakIR, ContinueIR, PassIR, DestructuringIR)):
            parts.append(_emit_stmt(d, 0, declared=set()))
    return "".join(parts)
