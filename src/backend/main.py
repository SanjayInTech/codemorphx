# src/backend/main.py
import ast
import json
import shutil
import subprocess
import tempfile
import os
import inspect
from pathlib import Path
from typing import Optional, List, Any, Dict
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from datetime import datetime
import logging

# ---------------- DB imports (try relative then absolute) ----------------


try:
    from .dp import (
        init_db,
        save_snippet,
        list_snippets,
        get_snippet,
        delete_snippet,
        search_snippets,
        log_conversion,
        log_export,
        update_snippet,
    )
# Fallback to absolute import (when running from project root)
except ImportError:
    from backend.db import (
       init_db,
        save_snippet,
        list_snippets,
        get_snippet,
        delete_snippet,
        search_snippets,
        log_conversion,
        log_export,
        update_snippet,
    )

# ---------------- Codemorphx imports (transform / codegen) ----------------
try:
    import codemorphx
    from codemorphx import cli as cmx_cli
    from codemorphx.transform import py_to_ir, js_to_ir, c_to_ir
    from codemorphx.codegen import py_codegen, js_codegen, c_codegen
except Exception as e:
    raise RuntimeError(
        "Failed to import codemorphx modules. Make sure `src/` is on PYTHONPATH or codemorphx is installed and that "
        "the package exposes transform and codegen modules. Original error:\n" + str(e)
    )

# ---------------- Logging / App init ----------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("codemorphx-backend")

# Ensure DB exists
init_db()

app = FastAPI(title="CodeMorphX Backend API", version="0.2")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------- Pydantic models ----------------
class ConvertRequest(BaseModel):
    source: str
    from_lang: str  # "py", "js", "c"
    to_lang: str    # "py", "js", "c"
    debug: Optional[bool] = False


class ConvertResponse(BaseModel):
    success: bool
    output: Optional[str] = None
    ir: Optional[Any] = None
    error: Optional[str] = None


class SnippetCreate(BaseModel):
    title: str
    lang: str
    code: str
    tags: Optional[List[str]] = None
    # optional new fields (DB may or may not store these; kept optional)
    source_code: Optional[str] = None
    from_lang: Optional[str] = None


class SnippetOut(BaseModel):
    id: int
    title: str
    lang: str
    code: str
    tags: Optional[List[str]] = None
    created_at: str
    source_code: Optional[str] = None
    from_lang: Optional[str] = None


class SnippetUpdate(BaseModel):
    title: Optional[str] = None
    lang: Optional[str] = None
    code: Optional[str] = None
    tags: Optional[List[str]] = None
    source_code: Optional[str] = None
    from_lang: Optional[str] = None


class ExportRequest(BaseModel):
    snippet_id: int
    format: str  # e.g., "txt", "json", "pdf"


class ConvertAndSaveRequest(BaseModel):
    source: str
    from_lang: str
    to_lang: str
    debug: Optional[bool] = False
    save: Optional[bool] = False  # whether to save converted snippet
    target_title: Optional[str] = None
    source_snippet_id: Optional[int] = None  # if conversion originates from a saved snippet
    target_tags: Optional[List[str]] = None  # tags for the saved converted snippet


# ---------------- Compatibility helpers for DB function signatures ----------------
def _save_snippet_compat(
    title: str,
    lang: str,
    code: str,
    tags: Optional[List[str]] = None,
    source_code: Optional[str] = None,
    from_lang: Optional[str] = None,
) -> int:
    """
    Call save_snippet in a backwards-compatible way.
    If save_snippet supports 'language' instead of 'lang' or extra fields (source_code/from_lang),
    pass them; otherwise fall back to the older signature.
    """
    sig = inspect.signature(save_snippet)
    params = sig.parameters

    call_kwargs: Dict[str, Any] = {}
    if "title" in params:
        call_kwargs["title"] = title
    # accept either 'lang' or 'language'
    if "lang" in params:
        call_kwargs["lang"] = lang
    elif "language" in params:
        call_kwargs["language"] = lang
    # code/tags
    if "code" in params:
        call_kwargs["code"] = code
    if "tags" in params:
        call_kwargs["tags"] = tags
    # optional new fields
    if "source_code" in params:
        call_kwargs["source_code"] = source_code
    if "from_lang" in params:
        call_kwargs["from_lang"] = from_lang

    try:
        return save_snippet(**call_kwargs)
    except TypeError:
        # fallback to positional older signature (title, lang, code, tags)
        return save_snippet(title, lang, code, tags)


def _update_snippet_compat(
    snippet_id: int,
    title: Optional[str] = None,
    lang: Optional[str] = None,
    code: Optional[str] = None,
    tags: Optional[List[str]] = None,
    source_code: Optional[str] = None,
    from_lang: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Call update_snippet in a backwards-compatible way.
    """
    sig = inspect.signature(update_snippet)
    params = sig.parameters

    call_kwargs: Dict[str, Any] = {"snippet_id": snippet_id}
    if "title" in params:
        call_kwargs["title"] = title
    # accept either 'lang' or 'language'
    if "lang" in params:
        call_kwargs["lang"] = lang
    elif "language" in params:
        call_kwargs["language"] = lang
    if "code" in params:
        call_kwargs["code"] = code
    if "tags" in params:
        call_kwargs["tags"] = tags
    if "source_code" in params:
        call_kwargs["source_code"] = source_code
    if "from_lang" in params:
        call_kwargs["from_lang"] = from_lang

    try:
        return update_snippet(**call_kwargs)
    except TypeError:
        # fallback to original signature style if something unexpected
        return update_snippet(snippet_id, title=title, lang=lang, code=code, tags=tags)


# ---------------- JS parsing helper ----------------
def _node_parse_js_to_astjson(js_source: str) -> dict:
    """
    Calls the JS parser bundled in the codemorphx package (js_parser.js)
    to produce a JSON AST representation used by js_to_ir.
    Node.js must be available in PATH.
    """
    parser_path = Path(codemorphx.__file__).parent / "parser" / "js_parser.js"
    if not parser_path.exists():
        raise FileNotFoundError(f"js_parser.js not found at {parser_path}")

    if not shutil.which("node"):
        raise EnvironmentError("Node.js is required to parse JavaScript source. Install Node.js to enable JS parsing.")

    tmp_file = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
            f.write(js_source)
            tmp_file = f.name

        proc = subprocess.run(["node", str(parser_path), str(tmp_file)], capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"JS parser failed: {proc.stderr.strip()}")
        return json.loads(proc.stdout)
    finally:
        if tmp_file and os.path.exists(tmp_file):
            try:
                os.remove(tmp_file)
            except Exception:
                pass


# ---------------- Conversion core ----------------
def convert_code(source: str, from_lang: str, to_lang: str, debug: bool = False) -> ConvertResponse:
    """
    Convert source from 'from_lang' to 'to_lang' using codemorphx transform/codegen pipeline.
    Supported languages: 'py', 'js', 'c'
    Returns ConvertResponse (success + output or error). When debug=True, includes IR repr.
    """
    try:
        # Parse -> IR
        if from_lang == "py":
            py_ast = ast.parse(source)
            ir = py_to_ir.transform(py_ast, module_name="snippet")
        elif from_lang == "js":
            ast_json = _node_parse_js_to_astjson(source)
            ir = js_to_ir.parse_program(ast_json, module_name="snippet")
        elif from_lang == "c":
            # use codemorphx CLI helper for preprocessing if available
            try:
                cleaned = cmx_cli._preprocess_c(source)
            except Exception:
                cleaned = source
            ir = c_to_ir.transform(cleaned, module_name="snippet")
        else:
            return ConvertResponse(success=False, error=f"Unsupported from_lang: {from_lang}")

        ir_debug = None
        if debug:
            try:
                ir_debug = repr(ir)
            except Exception:
                ir_debug = str(ir)

        # IR -> target codegen
        if to_lang == "py":
            out_code = py_codegen.generate_py(ir)
        elif to_lang == "js":
            out_code = js_codegen.generate_js(ir)
        elif to_lang == "c":
            out_code = c_codegen.generate_c(ir)
        else:
            return ConvertResponse(success=False, error=f"Unsupported to_lang: {to_lang}")

        return ConvertResponse(success=True, output=out_code, ir=ir_debug)
    except Exception as e:
        logger.exception("Conversion failed")
        return ConvertResponse(success=False, error=str(e))


# ---------------- API endpoints ----------------
@app.get("/api/health")
def health():
    return {"status": "ok", "time": datetime.utcnow().isoformat()}


@app.post("/api/convert", response_model=ConvertResponse)
def api_convert(req: ConvertRequest):
    if req.from_lang not in ("py", "js", "c"):
        raise HTTPException(status_code=400, detail="from_lang must be one of 'py','js','c'")
    if req.to_lang not in ("py", "js", "c"):
        raise HTTPException(status_code=400, detail="to_lang must be one of 'py','js','c'")

    res = convert_code(req.source, req.from_lang, req.to_lang, debug=req.debug or False)
    if not res.success:
        raise HTTPException(status_code=400, detail=res.error or "conversion failed")
    return res


@app.post("/api/convert_and_save", response_model=ConvertResponse)
def api_convert_and_save(req: ConvertAndSaveRequest):
    # Validate languages
    if req.from_lang not in ("py", "js", "c") or req.to_lang not in ("py", "js", "c"):
        raise HTTPException(status_code=400, detail="from_lang/to_lang must be one of 'py','js','c'")

    # Run conversion
    res = convert_code(req.source, req.from_lang, req.to_lang, debug=req.debug or False)
    if not res.success:
        raise HTTPException(status_code=400, detail=res.error or "conversion failed")

    # Optionally save converted snippet
    if req.save:
        # determine title for target snippet
        target_title = req.target_title or f"converted_{req.to_lang}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
        # use provided tags or fall back to tags from source snippet if source_snippet_id set
        tags = req.target_tags or []
        if req.source_snippet_id:
            src = get_snippet(req.source_snippet_id)
            if src and not tags:
                tags = src.get("tags", [])

        try:
            # Use compatibility wrapper to call save_snippet; this allows older/newer DB signatures
            target_id = _save_snippet_compat(
                title=target_title,
                lang=req.to_lang,
                code=res.output or "",
                tags=tags,
                source_code=req.source,   # store original source
                from_lang=req.from_lang,  # store original language
            )

            # if we have a source_snippet_id, log conversion relationship
            if req.source_snippet_id:
                try:
                    log_conversion(req.source_snippet_id, target_id, req.from_lang, req.to_lang)
                except Exception:
                    logger.exception("Failed to log conversion")

            return ConvertResponse(success=True, output=res.output, ir=res.ir)
        except Exception as e:
            logger.exception("Failed to save converted snippet")
            raise HTTPException(status_code=500, detail="Conversion succeeded but saving converted snippet failed: " + str(e))
    else:
        return res


@app.get("/api/snippets", response_model=List[SnippetOut])
def api_list_snippets():
    try:
        rows = list_snippets()
        return [SnippetOut(**r) for r in rows]
    except Exception as e:
        logger.exception("Failed to list snippets")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/snippets", response_model=SnippetOut)
def api_create_snippet(payload: SnippetCreate):
    try:
        # use compatibility wrapper for save
        new_id = _save_snippet_compat(
            title=payload.title,
            lang=payload.lang,
            code=payload.code,
            tags=payload.tags,
            source_code=payload.source_code,
            from_lang=payload.from_lang,
        )
        row = get_snippet(new_id)
        if not row:
            raise HTTPException(status_code=500, detail="Failed to retrieve created snippet")
        return SnippetOut(**row)
    except Exception as e:
        logger.exception("Failed to create snippet")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/snippets/{snippet_id}", response_model=SnippetOut)
def api_get_snippet(snippet_id: int):
    row = get_snippet(snippet_id)
    if not row:
        raise HTTPException(status_code=404, detail="Snippet not found")
    return SnippetOut(**row)


@app.delete("/api/snippets/{snippet_id}")
def api_delete_snippet(snippet_id: int):
    try:
        ok = delete_snippet(snippet_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Snippet not found")
        return {"success": True}
    except Exception as e:
        logger.exception("Failed to delete snippet")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/search", response_model=List[SnippetOut])
def api_search(q: str):
    try:
        rows = search_snippets(q)
        return [SnippetOut(**r) for r in rows]
    except Exception as e:
        logger.exception("Search failed")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/export")
def api_export(req: ExportRequest):
    # For now we simply log the export action (actual file generation handled by frontend or another service)
    try:
        # ensure snippet exists
        s = get_snippet(req.snippet_id)
        if not s:
            raise HTTPException(status_code=404, detail="Snippet not found")
        log_export(req.snippet_id, req.format)
        return {"success": True, "format": req.format}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Export failed")
        raise HTTPException(status_code=500, detail=str(e))


@app.put("/api/snippets/{snippet_id}", response_model=SnippetOut)
def api_update_snippet(snippet_id: int, payload: SnippetUpdate):
    try:
        updated = _update_snippet_compat(
            snippet_id=snippet_id,
            title=payload.title,
            lang=payload.lang,
            code=payload.code,
            tags=payload.tags,
            source_code=payload.source_code,
            from_lang=payload.from_lang,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Snippet not found")
        return SnippetOut(**updated)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to update snippet")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------- Run helper (if run as script) ----------------
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000, reload=True)
