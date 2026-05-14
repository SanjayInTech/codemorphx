-- ================================
-- USERS TABLE
-- ================================
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    email TEXT UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT DEFAULT 'user',                -- admin | user
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_login TIMESTAMP
);

-- ================================
-- SNIPPETS TABLE
-- ================================
CREATE TABLE snippets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT,                        -- short explanation of snippet
    source_code TEXT,                        -- original source code
    code TEXT NOT NULL,                      -- converted/current code
    language TEXT NOT NULL,                  -- language name (C, Python, JS, etc.)
    parent_id INTEGER,                       -- reference to original snippet
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (parent_id) REFERENCES snippets(id)
);

-- ================================
-- TAGS TABLE
-- ================================
CREATE TABLE tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL
);

-- ================================
-- SNIPPET_TAGS (Many-to-Many between Snippets and Tags)
-- ================================
CREATE TABLE snippet_tags (
    snippet_id INTEGER,
    tag_id INTEGER,
    PRIMARY KEY (snippet_id, tag_id),
    FOREIGN KEY (snippet_id) REFERENCES snippets(id),
    FOREIGN KEY (tag_id) REFERENCES tags(id)
);

-- ================================
-- CONVERSIONS TABLE
-- ================================
CREATE TABLE conversions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_snippet_id INTEGER NOT NULL,      -- original snippet
    target_snippet_id INTEGER NOT NULL,      -- converted snippet
    from_lang TEXT NOT NULL,
    to_lang TEXT NOT NULL,
    status TEXT DEFAULT 'success',           -- success | failed
    error_message TEXT,                      -- error details if failed
    converted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (source_snippet_id) REFERENCES snippets(id),
    FOREIGN KEY (target_snippet_id) REFERENCES snippets(id)
);

-- ================================
-- SEARCH HISTORY
-- ================================
CREATE TABLE search_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query TEXT NOT NULL,
    searched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ================================
-- EXPORT LOG
-- ================================
CREATE TABLE export_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snippet_id INTEGER NOT NULL,
    format TEXT NOT NULL,                    -- e.g. .c, .py, .js
    exported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (snippet_id) REFERENCES snippets(id)
);

-- ================================
-- INDEXES FOR PERFORMANCE
-- ================================
CREATE INDEX idx_snippets_language ON snippets(language);
CREATE INDEX idx_conversions_from_to ON conversions(from_lang, to_lang);
CREATE INDEX idx_search_query ON search_history(query);
