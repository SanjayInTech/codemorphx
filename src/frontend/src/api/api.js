// frontend/src/api/api.js
import axios from "axios";

// Base Axios instance
const API = axios.create({
  baseURL: "http://127.0.0.1:8000/api", // adjust if backend runs on a different host/port
  headers: {
    "Content-Type": "application/json",
  },
});

// ---------------- Health ----------------
export const checkHealth = () => API.get("/health");

// ---------------- Snippets ----------------
export const getSnippets = () => API.get("/snippets");

export const getSnippet = (id) => API.get(`/snippets/${id}`);

export const createSnippet = (data) => API.post("/snippets", data);
/*
  data = {
    title: "Example",
    lang: "py" | "js" | "c",
    code: "print('Hello')",
    tags: ["demo", "test"]
  }
*/

export const deleteSnippet = (id) => API.delete(`/snippets/${id}`);

// ---------------- Conversion ----------------
export const convertCode = (data) => API.post("/convert", data);
/*
  data = {
    source: "...",
    from_lang: "py" | "js" | "c",
    to_lang: "py" | "js" | "c",
    debug: false
  }
*/

export const convertAndSave = (data) => API.post("/convert_and_save", data);
/*
  data = {
    source: "...",
    from_lang: "py",
    to_lang: "js",
    debug: false,
    save: true,
    target_title: "ConvertedSnippet",
    source_snippet_id: 1,
    target_tags: ["converted", "auto"]
  }
*/

// ---------------- Search ----------------
export const searchSnippets = (query) => API.get(`/search?q=${encodeURIComponent(query)}`);

// ---------------- Export ----------------
export const exportSnippet = (data) => API.post("/export", data);
/*
  data = {
    snippet_id: 1,
    format: "txt" | "json" | "pdf"
  }
*/

export default API;
