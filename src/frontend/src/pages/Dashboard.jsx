// src/pages/Dashboard.jsx
import { useEffect, useState, useRef } from "react";
import {
  getSnippets,
  searchSnippets,
  deleteSnippet,
  createSnippet,
} from "../api/api.js";

export default function Dashboard() {
  const [snippets, setSnippets] = useState([]);
  const [filtered, setFiltered] = useState([]);
  const [activeLang, setActiveLang] = useState("All");
  const [activeTag, setActiveTag] = useState(null);
  const [selected, setSelected] = useState(null);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);

  // Sorting
  const [sortField, setSortField] = useState("created_at");
  const [sortOrder, setSortOrder] = useState("desc");

  // Pagination
  const [page, setPage] = useState(1);
  const rowsPerPage = 10;

  // Delete confirm
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [toDelete, setToDelete] = useState(null);

  // Undo + toast
  const [toast, setToast] = useState({
    message: "",
    actionLabel: "",
    onAction: null,
  });
  const toastTimerRef = useRef(null);
  const recentlyDeletedRef = useRef(null);

  // Load snippets initially
  useEffect(() => {
    getSnippets().then((res) => {
      setSnippets(res.data);
      setFiltered(res.data);
    });
  }, []);

  // Refilter when language/tag changes
  useEffect(() => {
    let data = [...snippets];

    if (activeLang !== "All") {
      data = data.filter(
        (s) => s.lang.toLowerCase() === activeLang.toLowerCase()
      );
    }
    if (activeTag) {
      data = data.filter((s) => s.tags && s.tags.includes(activeTag));
    }

    setFiltered(data);
    setPage(1); // reset page
  }, [activeLang, activeTag, snippets]);

  // Sorting
  const sortedData = [...filtered].sort((a, b) => {
    let valA = a[sortField];
    let valB = b[sortField];

    if (sortField === "created_at") {
      valA = new Date(valA);
      valB = new Date(valB);
    } else {
      valA = valA?.toString().toLowerCase();
      valB = valB?.toString().toLowerCase();
    }

    if (valA < valB) return sortOrder === "asc" ? -1 : 1;
    if (valA > valB) return sortOrder === "asc" ? 1 : -1;
    return 0;
  });

  // Pagination
  const totalPages = Math.ceil(sortedData.length / rowsPerPage);
  const paginatedData = sortedData.slice(
    (page - 1) * rowsPerPage,
    page * rowsPerPage
  );

  // Collect unique languages & tags
  const languages = ["All", ...new Set(snippets.map((s) => s.lang))];
  const tags = Array.from(new Set(snippets.flatMap((s) => s.tags || [])));

  // Handle search
  const handleSearch = async (e) => {
    e.preventDefault();
    if (!query.trim()) {
      setFiltered(snippets);
      setPage(1);
      return;
    }
    setLoading(true);
    try {
      const res = await searchSnippets(query);
      setFiltered(res.data);
      setPage(1);
    } catch (err) {
      console.error("Search failed", err);
      alert("Search failed");
    } finally {
      setLoading(false);
    }
  };

  // Toggle sorting
  const handleSort = (field) => {
    if (sortField === field) {
      setSortOrder(sortOrder === "asc" ? "desc" : "asc");
    } else {
      setSortField(field);
      setSortOrder("asc");
    }
  };

  // Delete logic
  const handleDelete = (snippet) => {
    setToDelete(snippet);
    setConfirmDeleteOpen(true);
  };

  const performDelete = async () => {
    if (!toDelete) return;
    try {
      await deleteSnippet(toDelete.id);

      // store deleted snippet for undo
      recentlyDeletedRef.current = toDelete;

      // update UI
      setSnippets((prev) => prev.filter((s) => s.id !== toDelete.id));
      setFiltered((prev) => prev.filter((s) => s.id !== toDelete.id));
      setToDelete(null);
      setConfirmDeleteOpen(false);

      // show toast with undo option
      setToast({
        message: `Deleted "${toDelete.title}"`,
        actionLabel: "Undo",
        onAction: undoDelete,
      });

      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
      toastTimerRef.current = setTimeout(
        () => setToast({ message: "", actionLabel: "", onAction: null }),
        5000
      );
    } catch (err) {
      console.error("Delete failed:", err);
      alert("Delete failed");
    }
  };

  const undoDelete = async () => {
    const old = recentlyDeletedRef.current;
    if (!old) return;

    try {
      const res = await createSnippet({
        title: old.title,
        lang: old.lang,
        code: old.code,
        tags: old.tags || [],
      });

      // restore snippet
      setSnippets((prev) => [res.data, ...prev]);
      setFiltered((prev) => [res.data, ...prev]);

      setToast({ message: "Restored snippet", actionLabel: "", onAction: null });
    } catch (err) {
      console.error("Undo failed:", err);
      alert("Undo failed");
    } finally {
      recentlyDeletedRef.current = null;
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
      toastTimerRef.current = setTimeout(
        () => setToast({ message: "", actionLabel: "", onAction: null }),
        3000
      );
    }
  };

  return (
    <div className="flex p-6 gap-6">
      {/* Sidebar Filters */}
      <div className="w-1/4 space-y-6">
        <div>
          <h2 className="font-semibold mb-2">Languages</h2>
          <div className="flex flex-col gap-2">
            {languages.map((lang) => (
              <button
                key={lang}
                onClick={() => setActiveLang(lang)}
                className={`px-3 py-1 rounded text-left ${
                  activeLang === lang ? "bg-blue-600 text-white" : "bg-gray-200"
                }`}
              >
                {lang}
              </button>
            ))}
          </div>
        </div>

        <div>
          <h2 className="font-semibold mb-2">Tags</h2>
          <div className="flex flex-wrap gap-2">
            {tags.map((tag) => (
              <button
                key={tag}
                onClick={() => setActiveTag(tag)}
                className={`px-2 py-1 rounded text-sm ${
                  activeTag === tag ? "bg-green-600 text-white" : "bg-gray-200"
                }`}
              >
                {tag}
              </button>
            ))}
            {tags.length === 0 && (
              <p className="text-sm text-gray-500">No tags</p>
            )}
          </div>
        </div>
      </div>

      {/* Snippets Table + Search + Preview */}
      <div className="w-3/4 space-y-6">
        {/* Search bar */}
        <form onSubmit={handleSearch} className="flex gap-2 mb-4">
          <input
            type="text"
            placeholder="Search snippets..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="flex-1 border p-2 rounded"
          />
          <button
            type="submit"
            className="px-4 py-2 bg-blue-600 text-white rounded"
            disabled={loading}
          >
            {loading ? "Searching..." : "Search"}
          </button>
          {query && (
            <button
              type="button"
              onClick={() => {
                setQuery("");
                setFiltered(snippets);
                setPage(1);
              }}
              className="px-3 py-2 bg-gray-400 text-white rounded"
            >
              Reset
            </button>
          )}
        </form>

        {/* Table */}
        <div>
          <h1 className="text-xl font-bold mb-4">Snippets</h1>
          <table className="w-full border">
            <thead>
              <tr className="bg-gray-200">
                <th
                  className="p-2 border cursor-pointer"
                  onClick={() => handleSort("title")}
                >
                  Title {sortField === "title" && (sortOrder === "asc" ? "↑" : "↓")}
                </th>
                <th
                  className="p-2 border cursor-pointer"
                  onClick={() => handleSort("lang")}
                >
                  Lang {sortField === "lang" && (sortOrder === "asc" ? "↑" : "↓")}
                </th>
                <th className="p-2 border">Tags</th>
                <th
                  className="p-2 border cursor-pointer"
                  onClick={() => handleSort("created_at")}
                >
                  Created{" "}
                  {sortField === "created_at" && (sortOrder === "asc" ? "↑" : "↓")}
                </th>
                <th className="p-2 border">Actions</th>
              </tr>
            </thead>
            <tbody>
              {paginatedData.map((s) => (
                <tr
                  key={s.id}
                  className="hover:bg-gray-100 cursor-pointer"
                  onClick={() => setSelected(s)}
                >
                  <td className="border p-2">{s.title}</td>
                  <td className="border p-2">{s.lang}</td>
                  <td className="border p-2">
                    {s.tags?.map((t) => (
                      <span
                        key={t}
                        className="inline-block bg-gray-300 text-xs px-2 py-1 rounded mr-1"
                      >
                        {t}
                      </span>
                    ))}
                  </td>
                  <td className="border p-2">
                    {new Date(s.created_at).toLocaleDateString()}
                  </td>
                  <td className="border p-2">
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDelete(s);
                      }}
                      className="px-2 py-1 bg-red-600 text-white rounded text-sm"
                    >
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
              {paginatedData.length === 0 && (
                <tr>
                  <td colSpan="5" className="text-center text-gray-500 p-4">
                    No snippets found
                  </td>
                </tr>
              )}
            </tbody>
          </table>

          {/* Pagination controls */}
          {totalPages > 1 && (
            <div className="flex justify-center items-center gap-2 mt-4">
              <button
                disabled={page === 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="px-3 py-1 bg-gray-300 rounded disabled:opacity-50"
              >
                Prev
              </button>
              <span>
                Page {page} of {totalPages}
              </span>
              <button
                disabled={page === totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="px-3 py-1 bg-gray-300 rounded disabled:opacity-50"
              >
                Next
              </button>
            </div>
          )}
        </div>

        {/* Preview Section */}
        {selected && (
          <div className="border rounded p-4 bg-white shadow">
            <h2 className="font-semibold mb-2">Preview: {selected.title}</h2>
            <pre className="bg-gray-900 text-green-200 p-4 rounded overflow-x-auto text-sm">
              {selected.code}
            </pre>
          </div>
        )}
      </div>

      {/* Confirm Delete Modal */}
      {confirmDeleteOpen && (
        <div className="fixed inset-0 flex items-center justify-center bg-black bg-opacity-40 z-50">
          <div className="bg-white p-6 rounded shadow-lg w-96">
            <h2 className="text-lg font-semibold mb-2">Confirm Delete</h2>
            <p className="mb-4">
              Are you sure you want to delete{" "}
              <span className="font-semibold">"{toDelete?.title}"</span>?
            </p>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setConfirmDeleteOpen(false)}
                className="px-3 py-1 border rounded"
              >
                Cancel
              </button>
              <button
                onClick={performDelete}
                className="px-3 py-1 bg-red-600 text-white rounded"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Toast (Undo) */}
      {toast.message && (
        <div className="fixed bottom-6 right-6 bg-gray-800 text-white px-4 py-2 rounded shadow flex items-center gap-4">
          <span>{toast.message}</span>
          {toast.actionLabel && (
            <button
              onClick={toast.onAction}
              className="underline text-blue-300"
            >
              {toast.actionLabel}
            </button>
          )}
          <button
            onClick={() =>
              setToast({ message: "", actionLabel: "", onAction: null })
            }
          >
            ✕
          </button>
        </div>
      )}
    </div>
  );
}
