// frontend/src/api/api.js
import axios from "axios";

/**
 * Axios instance for backend API
 * Adjust baseURL if backend runs on a different host/port.
 */
const API = axios.create({
  baseURL: "http://127.0.0.1:8000/api",
});


//
// ---------------- Health ----------------
//
export const checkHealth = () => API.get("/health");

//
// ---------------- Snippets ----------------
//
export const getSnippets = () => API.get("/snippets");
export const getSnippet = (id) => API.get(`/snippets/${id}`);
export const createSnippet = (data) => API.post("/snippets", data);
export const updateSnippet = (id, data) => API.put(`/snippets/${id}`, data);
export const deleteSnippet = (id) => API.delete(`/snippets/${id}`);

/**
 * Bulk delete snippets by IDs (client-side loop)
 * @param {number[]} ids
 */
export const bulkDeleteSnippets = (ids = []) =>
  Promise.all(ids.map((id) => API.delete(`/snippets/${id}`)));

//
// ---------------- Search ----------------
//
export const searchSnippets = (query) =>
  API.get(`/search?q=${encodeURIComponent(query)}`);

//
// ---------------- Conversion ----------------
//
export const convertCode = (data) => API.post("/convert", data);
export const convertAndSave = (data) => API.post("/convert_and_save", data);

//
// ---------------- Export ----------------
//
export const exportSnippet = (data) => API.post("/export", data);

//
// ---------------- Default Export ----------------
//
export default API;

