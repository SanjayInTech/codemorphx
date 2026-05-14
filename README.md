# CodeMorphX

A cross-language code converter that translates between **Python**, **JavaScript**, and **C** using a custom Intermediate Representation (IR) pipeline. Features a dual-editor web UI and a CLI tool.

## Tech Stack

- **Backend:** FastAPI, SQLAlchemy, SQLite
- **Frontend:** React 18, Vite, Tailwind CSS, Monaco Editor
- **Parsing:** Python `ast` module (Python), Node.js + Acorn (JavaScript), pycparser (C)
- **IR:** Custom dataclass-based intermediate representation
- **CLI:** Python `argparse`, dynamic module loading

## Features

- **Cross-language conversion** — Python ↔ JavaScript ↔ C via IR
- **Dual Monaco editors** — source panel (left) and output panel (right) with syntax highlighting
- **Snippet management** — save, search, update, delete code snippets from the web UI
- **CLI tool** — convert code directly from the terminal (`codemorphx --help`)
- **Debug mode** — inspect the intermediate IR during conversion
- **Export logging** — track snippet exports

## Project Structure

```
codemorphx/
├── pyproject.toml              # Project metadata + CLI entry point
├── run.bat                     # One-click launcher (Windows)
├── src/
│   ├── backend/
│   │   ├── main.py             # FastAPI app — conversion + snippet CRUD endpoints
│   │   ├── db.py               # SQLite database helpers
│   │   └── schema.sql          # DB schema
│   ├── codemorphx/             # Core conversion library
│   │   ├── ir.py               # IR node definitions (dataclasses)
│   │   ├── cli.py              # CLI entry point
│   │   ├── parser/
│   │   │   ├── python_parser.py
│   │   │   └── js_parser.js    # Node.js-based JS parser (Acorn)
│   │   ├── transform/
│   │   │   ├── py_to_ir.py     # Python AST → IR
│   │   │   ├── js_to_ir.py     # JS AST JSON → IR
│   │   │   └── c_to_ir.py      # C AST → IR
│   │   ├── codegen/
│   │   │   ├── py_codegen.py   # IR → Python
│   │   │   ├── js_codegen.py   # IR → JavaScript
│   │   │   └── c_codegen.py    # IR → C
│   │   └── utils/
│   └── frontend/               # React + Vite frontend
│       ├── src/
│       │   ├── App.jsx         # Main app component
│       │   ├── Editor.js       # Monaco editor wrapper
│       │   ├── api.js          # API client
│       │   ├── SnippetList.jsx # Snippet browser
│       │   └── pages/          # Route pages
│       └── vite.config.js
├── tests/                      # Test suite
└── build/                      # Build artifacts
```

## Installation & Setup

### Prerequisites

- Python ≥ 3.10
- Node.js ≥ 18 (required for JavaScript parsing)

### Backend

```bash
python -m venv venv
venv\Scripts\activate        # Windows
pip install -e .             # Editable install of codemorphx
```

### Frontend

```bash
cd src/frontend
npm install
```

## Usage

### Development (both servers)

```bash
cd src/frontend
npm run dev
```

This starts both servers concurrently:
- **FastAPI backend** — http://localhost:8000
- **Vite frontend** — http://localhost:5173

### Or run separately

```bash
# Terminal 1 — Backend
cd src
uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — Frontend
cd src/frontend
npm run dev
```

### CLI

```bash
codemorphx --help
codemorphx --from py --to js < input.py
```

### API Endpoints

| Method | Endpoint                  | Description              |
| ------ | ------------------------- | ------------------------ |
| GET    | `/api/health`             | Health check             |
| POST   | `/api/convert`            | Convert code             |
| POST   | `/api/convert_and_save`   | Convert + save snippet   |
| GET    | `/api/snippets`           | List saved snippets      |
| POST   | `/api/snippets`           | Create snippet           |
| GET    | `/api/snippets/{id}`      | Get snippet              |
| PUT    | `/api/snippets/{id}`      | Update snippet           |
| DELETE | `/api/snippets/{id}`      | Delete snippet           |
| GET    | `/api/search?q=...`       | Search snippets          |
| POST   | `/api/export`             | Log snippet export       |
