import shutil
import subprocess
import tempfile

def maybe_format_js(code: str) -> str:
    """
    If 'prettier' exists in PATH, run it; otherwise return code unchanged.
    """
    prettier = shutil.which("prettier")
    if not prettier:
        return code
    with tempfile.NamedTemporaryFile("w+", suffix=".js", delete=False) as f:
        f.write(code)
        f.flush()
        subprocess.run([prettier, "--write", f.name], check=False, capture_output=True)
        f.seek(0)
        return f.read()
