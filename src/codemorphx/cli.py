# codemorphx/cli.py
"""
CodeMorphX CLI - Cross-Language Snippet Converter

Features:
 - Convert between Python, JavaScript, and C (via IR)
 - Safe handling of missing dependencies (pycparser, Node.js, npm packages)
 - Preprocess C using gcc/clang if available + pycparser fake_libc_include, otherwise regex-strip
 - Pretty error printing for JS parse errors
 - Debug flag shows intermediate IR
"""

import argparse
import sys
import ast
import json
import subprocess
import shutil
import re
import tempfile
import os
import importlib.util
from pathlib import Path
from typing import Optional

from codemorphx.transform import py_to_ir
from codemorphx.codegen import js_codegen, py_codegen, c_codegen
# ---------------------------------------------------------------------
# Dynamic loader for optional transform modules
# ---------------------------------------------------------------------
def _load_transform_module(name: str, rel_path: str):
    """
    Try importing codemorphx.transform.<name>. If that fails, load from
    the local transform/<rel_path> file. Exits with helpful messages on
    missing dependencies.
    """
    try:
        return __import__(f"codemorphx.transform.{name}", fromlist=[name])
    except Exception:
        path = Path(__file__).parent / "transform" / rel_path
        if not path.exists():
            sys.exit(f"❌ Missing {rel_path}; expected at: {path}")
        spec = importlib.util.spec_from_file_location(f"codemorphx.transform.{name}", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[f"codemorphx.transform.{name}"] = module
        try:
            spec.loader.exec_module(module)
            return module
        except ModuleNotFoundError as e:
            msg = str(e)
            if "pycparser" in msg:
                sys.exit("❌ Missing Python dependency 'pycparser'. Install it with:\n    pip install pycparser")
            raise
        except Exception as e:
            sys.exit(f"❌ Failed to load {rel_path}: {e}")


# optional transforms (js_to_ir, c_to_ir)
js_to_ir = _load_transform_module("js_to_ir", "js_to_ir.py")
c_to_ir = _load_transform_module("c_to_ir", "c_to_ir.py")


# ---------------------------------------------------------------------
# Node.js dependency checks for JS parsing
# ---------------------------------------------------------------------
def _check_node_dependencies():
    if not shutil.which("node"):
        sys.exit("❌ Node.js is required. Install Node.js and try again.")

    try:
        subprocess.run(
            ["node", "-e", "require('acorn'); require('acorn-stage3');"],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError:
        sys.exit(
            "❌ Missing Node.js dependencies: acorn and acorn-stage3.\n"
            "   Run in your project folder: npm install acorn acorn-stage3"
        )


def _print_js_error(stderr: str, source_file: Path) -> str:
    match = re.search(r"\((\d+):(\d+)\)", stderr)
    if not match:
        return stderr.strip()

    line_num, col_num = int(match.group(1)), int(match.group(2))
    try:
        lines = source_file.read_text(encoding="utf-8").splitlines()
        error_line = lines[line_num - 1] if 0 <= line_num - 1 < len(lines) else ""
        pointer = " " * max(col_num - 1, 0) + "^"
        return (
            f"{stderr.strip()}\n\n"
            f"  {line_num}: {error_line}\n"
            f"      {pointer}\n"
        )
    except Exception:
        return stderr.strip()


# ---------------------------------------------------------------------
# C preprocessing helpers
# ---------------------------------------------------------------------
def _get_pycparser_fake_libc() -> Optional[str]:
    """
    Return the path to pycparser's fake_libc_include if available,
    otherwise None.
    """
    try:
        import pycparser
        fake = os.path.join(os.path.dirname(pycparser.__file__), "utils", "fake_libc_include")
        if os.path.isdir(fake):
            return fake
    except Exception:
        return None
    return None


def _preprocess_c(code: str, source_path: Optional[Path] = None) -> str:
    """
    Preprocess C source before passing to pycparser.

    Strategy:
      1. If gcc/clang/cc present AND pycparser's fake_libc_include is available,
         run: <cpp> -E -P -I fake_libc_include tmp.c
         This prevents pulling in real system headers (avoids __gnuc_va_list errors).
      2. Otherwise, fall back to regex cleanup:
         - remove /* ... */ block comments
         - remove // line comments
         - drop lines starting with '#'
    Returns cleaned/preprocessed source string.
    """
    fake_libc = _get_pycparser_fake_libc()

    # Try system preprocessor with fake headers ONLY
    if fake_libc:
        for cpp in ("gcc", "clang", "cc"):
            cpp_path = shutil.which(cpp)
            if not cpp_path:
                continue
            tmp = None
            try:
                with tempfile.NamedTemporaryFile("w", suffix=".c", delete=False, encoding="utf-8") as f:
                    f.write(code)
                    tmp = f.name

                cmd = [cpp_path, "-E", "-P", f"-I{fake_libc}", tmp]
                proc = subprocess.run(cmd, capture_output=True, text=True)

                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout
            except Exception:
                pass
            finally:
                if tmp and os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass

    # --- Fallback: strip includes/comments manually ---
    no_block = re.sub(r"/\*.*?\*/", "", code, flags=re.DOTALL)   # block comments
    no_line = re.sub(r"//.*", "", no_block)                      # line comments
    no_directives = re.sub(r"^\s*#.*$", "", no_line, flags=re.MULTILINE)  # preprocessor
    cleaned = "\n".join(
        line.rstrip() for line in no_directives.splitlines() if line.strip()
    )
    return cleaned


# ---------------------------------------------------------------------
# Main CLI
# ---------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="CodeMorphX - Cross-Language Snippet Converter")
    subparsers = parser.add_subparsers(dest="command", required=True)

    conv = subparsers.add_parser("convert", help="Convert code from one language to another")
    conv.add_argument("input_file", help="Path to input source file (.py, .js, .c)")
    conv.add_argument("--to", choices=["js", "py", "c"], required=True, help="Target language")
    conv.add_argument("-o", "--output", required=True, help="Output file")
    conv.add_argument("--debug", action="store_true", help="Print intermediate IR/AST for debugging")

    args = parser.parse_args()

    input_path = Path(args.input_file)
    if not input_path.exists():
        sys.exit(f"❌ Input file not found: {args.input_file}")

    code = input_path.read_text(encoding="utf-8")
    ext = input_path.suffix.lower()

    # === Parse input into IR ===
    if ext == ".py":
        try:
            py_ast = ast.parse(code)
            ir = py_to_ir.transform(py_ast, module_name=input_path.stem)
        except SyntaxError as e:
            sys.exit(f"❌ Python parse error: {e}")

    elif ext == ".js":
        _check_node_dependencies()
        js_parser_path = Path(__file__).parent / "parser" / "js_parser.js"
        if not js_parser_path.exists():
            sys.exit(f"❌ Missing js_parser.js at {js_parser_path}")

        result = subprocess.run(
            ["node", str(js_parser_path), str(input_path)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            pretty = _print_js_error(result.stderr, input_path)
            sys.exit("❌ Error in js_parser.js:\n" + pretty)

        try:
            ast_json = json.loads(result.stdout)
        except json.JSONDecodeError as e:
            sys.exit(f"❌ Failed to decode JS AST JSON: {e}")

        try:
            ir = js_to_ir.parse_program(ast_json, module_name=input_path.stem)
        except Exception as e:
            sys.exit(f"❌ JS -> IR conversion failed: {e}")

    elif ext == ".c":
    # --- Preprocess C (prefer cpp + fake_libc_include; fallback: strip includes/comments) ---
        try:
            cleaned = _preprocess_c(code, source_path=input_path)
        except Exception as e:
            sys.exit(f"❌ C preprocessing failed: {e}")

    # --- Transform into IR ---
        try:
            ir = c_to_ir.transform(cleaned, module_name=input_path.stem)
        except ModuleNotFoundError as e:
            if "pycparser" in str(e):
                sys.exit("❌ Missing Python dependency 'pycparser'. Install it with:\n    pip install pycparser")
            sys.exit(f"❌ C parse error (missing module): {e}")
        except Exception as e:
            msg = str(e)

        # Try to extract line number from pycparser error message
            coord_match = (
                re.search(r"at line (\d+)", msg)
                or re.search(r":(\d+):", msg)   # matches gcc/clang style errors
            )

            if coord_match:
                try:
                    line_no = int(coord_match.group(1))
                    src_lines = cleaned.splitlines()
                    start = max(0, line_no - 3)
                    end = min(len(src_lines), line_no + 2)
                    context = src_lines[start:end]
                    context_text = "\n".join(
                        f"{i + 1 + start}: {ln}" for i, ln in enumerate(context)
                    )
                    sys.exit(f"❌ C parse error: {msg}\n\nSource context:\n{context_text}")
                except Exception:
                    pass

        # Generic error fallback
            sys.exit(f"❌ C parse error: {msg}")


    else:
        sys.exit("❌ Unsupported input file type. Use .py, .js or .c")

    # Debug
    if args.debug:
        from pprint import pprint
        print("\n=== INTERMEDIATE IR ===")
        pprint(ir)

    # === Generate target code ===
    if args.to == "js":
        out_code = js_codegen.generate_js(ir)
    elif args.to == "py":
        out_code = py_codegen.generate_py(ir)
    elif args.to == "c":   # <-- ADD THIS
        out_code = c_codegen.generate_c(ir)
    else:
        sys.exit("❌ Unsupported target language")


    # Write output
    Path(args.output).write_text(out_code, encoding="utf-8")
    print(f"✅ Conversion successful → {args.output}")


if __name__ == "__main__":
    main()
