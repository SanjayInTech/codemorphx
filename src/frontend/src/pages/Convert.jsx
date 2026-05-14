// frontend/src/pages/Convert.jsx
import React, { useEffect, useState, useRef } from "react";
import Editor from "@monaco-editor/react";
import {
  convertCode,
  convertAndSave, // optional - not used by default for saving; kept for future
  createSnippet,
  getSnippets,
} from "../api/api.js";

/**
 * Convert.jsx
 *
 * UI for converting code between languages using /api/convert.
 * - Source editor
 * - From / To language selectors
 * - Option to load source from an existing snippet
 * - Convert -> show output editor
 * - Debug toggle (show IR returned by backend)
 * - Save output as snippet (createSnippet)
 * - Copy / Download output
 */

const LANG_OPTIONS = [
  { value: "py", label: "Python (py)" },
  { value: "js", label: "JavaScript (js)" },
  { value: "c", label: "C (c)" },
];

function monacoLangFor(short) {
  if (!short) return "plaintext";
  const s = short.toLowerCase();
  if (s === "py" || s === "python") return "python";
  if (s === "js" || s === "javascript") return "javascript";
  if (s === "c" || s === "cpp" || s === "c++") return "c";
  return "plaintext";
}

function smallToastSet(setter, message, timeout = 3000) {
  setter({ message });
  setTimeout(() => setter({ message: "" }), timeout);
}

export default function ConvertPage() {
  // editors
  const [source, setSource] = useState("// paste source code here");
  const [output, setOutput] = useState("");
  const [ir, setIr] = useState(null);

  // language selection
  const [fromLang, setFromLang] = useState("py");
  const [toLang, setToLang] = useState("js");
  const [debug, setDebug] = useState(false);

  // loading / status
  const [converting, setConverting] = useState(false);
  const [saving, setSaving] = useState(false);

  // snippets list to optionally load a source snippet
  const [snippets, setSnippets] = useState([]);
  const [selectedSnippetId, setSelectedSnippetId] = useState("");

  // save form
  const [saveTitle, setSaveTitle] = useState("");
  const [saveTagsRaw, setSaveTagsRaw] = useState(""); // comma-separated
  const [toast, setToast] = useState({ message: "" });

  const outputRef = useRef(null);

  // fetch snippets for the "Load from snippet" dropdown
  useEffect(() => {
    let mounted = true;
    getSnippets()
      .then((res) => {
        if (!mounted) return;
        setSnippets(res.data || []);
      })
      .catch((err) => {
        console.error("Failed to load snippets list:", err);
      });
    return () => {
      mounted = false;
    };
  }, []);

  // when user selects a snippet from dropdown, load its code into source
  useEffect(() => {
    if (!selectedSnippetId) return;
    const s = snippets.find((x) => String(x.id) === String(selectedSnippetId));
    if (s) {
      setSource(s.code || "");
      smallToastSet(setToast, `Loaded snippet "${s.title}"`);
    }
  }, [selectedSnippetId, snippets]);

  // Main convert action
  const handleConvert = async () => {
    if (!source || !source.trim()) {
      smallToastSet(setToast, "Please provide source code to convert.", 3000);
      return;
    }
    if (fromLang === toLang) {
      smallToastSet(setToast, "Source and target language are the same.", 3000);
      return;
    }

    setConverting(true);
    setOutput("");
    setIr(null);

    try {
      const payload = {
        source,
        from_lang: fromLang,
        to_lang: toLang,
        debug,
      };
      const res = await convertCode(payload);
      // expecting { success: boolean, output, ir, error }
      if (res?.data?.success) {
        setOutput(res.data.output || "");
        setIr(res.data.ir ?? null);
        smallToastSet(setToast, "Conversion successful", 1500);
      } else {
        const err = res?.data?.error || "Conversion failed";
        console.error("convertCode error:", res?.data);
        smallToastSet(setToast, err, 5000);
      }
    } catch (err) {
      console.error("Conversion request failed:", err);
      smallToastSet(setToast, "Conversion request failed. Check backend.", 5000);
    } finally {
      setConverting(false);
    }
  };

  // Save converted output as snippet (uses createSnippet to get created snippet back)
  const handleSaveAsSnippet = async () => {
    if (!output || !output.trim()) {
      smallToastSet(setToast, "Nothing to save. Convert code first.", 3000);
      return;
    }
    const title = saveTitle?.trim() || `converted_${toLang}_${new Date().toISOString().replace(/[:.]/g, "-")}`;
    const tags = (saveTagsRaw || "")
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);

    setSaving(true);
    try {
      const payload = { title, lang: toLang, code: output, tags };
      const res = await createSnippet(payload);
      // createSnippet returns the created SnippetOut as data
      if (res?.data?.id) {
        smallToastSet(setToast, `Saved snippet "${res.data.title}"`, 3000);
        // optionally add to snippets list
        setSnippets((prev) => [res.data, ...prev]);
        // reset save fields
        setSaveTitle("");
        setSaveTagsRaw("");
      } else {
        // fallback: if backend returns ConvertResponse (from convert_and_save), we treat as success
        smallToastSet(setToast, "Saved (response did not include id).", 3000);
      }
    } catch (err) {
      console.error("Save snippet failed:", err);
      smallToastSet(setToast, "Failed to save snippet", 4000);
    } finally {
      setSaving(false);
    }
  };

  // Copy output to clipboard
  const handleCopyOutput = async () => {
    try {
      await navigator.clipboard.writeText(output || "");
      smallToastSet(setToast, "Copied output to clipboard", 1500);
    } catch (err) {
      console.error("Copy failed:", err);
      smallToastSet(setToast, "Copy failed", 2000);
    }
  };

  // Download output as file
  const handleDownload = () => {
    if (!output) {
      smallToastSet(setToast, "No output to download", 2000);
      return;
    }
    const ext = toLang === "py" ? "py" : toLang === "js" ? "js" : "c";
    const blob = new Blob([output], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `converted.${ext}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  // Clear output
  const handleClearOutput = () => {
    setOutput("");
    setIr(null);
    smallToastSet(setToast, "Cleared output", 1000);
  };

  return (
    <div className="p-6 space-y-6">
      <h1 className="text-2xl font-bold">Code Converter</h1>

      {/* Controls row */}
      <div className="flex gap-4 items-center">
        <div className="flex items-center gap-2">
          <label className="text-sm">From</label>
          <select
            value={fromLang}
            onChange={(e) => setFromLang(e.target.value)}
            className="border p-1 rounded"
          >
            {LANG_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          <label className="text-sm">To</label>
          <select
            value={toLang}
            onChange={(e) => setToLang(e.target.value)}
            className="border p-1 rounded"
          >
            {LANG_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>

        <label className="flex items-center gap-2">
          <input type="checkbox" checked={debug} onChange={(e) => setDebug(e.target.checked)} />
          <span className="text-sm">Debug (IR)</span>
        </label>

        <div className="flex items-center gap-2 ml-auto">
          <select
            value={selectedSnippetId}
            onChange={(e) => setSelectedSnippetId(e.target.value)}
            className="border p-1 rounded"
          >
            <option value="">Load from snippet (optional)</option>
            {snippets.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title} — {s.lang}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Editors: Source and Output */}
      <div className="grid grid-cols-2 gap-4">
        <div className="flex flex-col">
          <div className="flex items-center justify-between mb-2">
            <div className="font-medium">Source</div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => {
                  setSource("");
                  smallToastSet(setToast, "Source cleared", 1000);
                }}
                className="px-2 py-1 text-sm border rounded"
              >
                Clear
              </button>
            </div>
          </div>
          <div className="border rounded overflow-hidden h-96">
            <Editor
              height="100%"
              defaultLanguage={monacoLangFor(fromLang)}
              language={monacoLangFor(fromLang)}
              value={source}
              onChange={(v) => setSource(v || "")}
              options={{ minimap: { enabled: false }, fontSize: 13 }}
            />
          </div>
        </div>

        <div className="flex flex-col">
          <div className="flex items-center justify-between mb-2">
            <div className="font-medium">Output</div>
            <div className="flex items-center gap-2">
              <button
                onClick={handleCopyOutput}
                className="px-2 py-1 text-sm border rounded"
                disabled={!output}
              >
                Copy
              </button>
              <button
                onClick={handleDownload}
                className="px-2 py-1 text-sm border rounded"
                disabled={!output}
              >
                Download
              </button>
              <button
                onClick={handleClearOutput}
                className="px-2 py-1 text-sm border rounded"
                disabled={!output}
              >
                Clear
              </button>
            </div>
          </div>

          <div className="border rounded overflow-hidden h-96">
            <Editor
              height="100%"
              defaultLanguage={monacoLangFor(toLang)}
              language={monacoLangFor(toLang)}
              value={output}
              onChange={(v) => setOutput(v || "")}
              options={{ readOnly: false, minimap: { enabled: false }, fontSize: 13 }}
            />
          </div>
        </div>
      </div>

      {/* Actions */}
      <div className="flex items-center gap-3">
        <button
          onClick={handleConvert}
          disabled={converting}
          className="px-4 py-2 bg-blue-600 text-white rounded disabled:opacity-60"
        >
          {converting ? "Converting..." : "Convert"}
        </button>

        <button
          onClick={async () => {
            // quick convert + save flow: convert first if output empty
            if (!output) {
              await handleConvert();
            }
            // then open save area below by focusing title input (we just set a toast and let user fill)
            smallToastSet(setToast, "Fill title and tags below to save", 2500);
          }}
          className="px-3 py-2 bg-green-600 text-white rounded"
        >
          Convert & Save
        </button>

        <div className="text-sm text-gray-500 ml-auto">
          Note: conversion requires backend codemorphx components (server-side).
        </div>
      </div>

      {/* Save form */}
      <div className="border rounded p-4 mt-2">
        <div className="font-medium mb-2">Save converted snippet</div>
        <div className="grid grid-cols-3 gap-3 items-center">
          <input
            placeholder="Title (optional)"
            value={saveTitle}
            onChange={(e) => setSaveTitle(e.target.value)}
            className="col-span-1 border p-2 rounded"
          />
          <input
            placeholder="tags (comma-separated)"
            value={saveTagsRaw}
            onChange={(e) => setSaveTagsRaw(e.target.value)}
            className="col-span-1 border p-2 rounded"
          />
          <div className="col-span-1 flex gap-2">
            <button
              onClick={handleSaveAsSnippet}
              className="px-3 py-2 bg-blue-700 text-white rounded"
              disabled={saving || !output}
            >
              {saving ? "Saving..." : "Save converted snippet"}
            </button>

            <button
              onClick={() => {
                setSaveTitle("");
                setSaveTagsRaw("");
                smallToastSet(setToast, "Save fields cleared", 1000);
              }}
              className="px-3 py-2 border rounded"
            >
              Clear
            </button>
          </div>
        </div>
        <div className="text-xs text-gray-500 mt-2">
          If you converted from a saved snippet, you can load it from the dropdown above before converting.
        </div>
      </div>

      {/* Debug / IR */}
      {debug && (
        <div className="border rounded p-3 bg-gray-50">
          <div className="font-medium mb-2">IR (debug)</div>
          <pre className="text-xs max-h-48 overflow-auto whitespace-pre-wrap">
            {ir ? (typeof ir === "string" ? ir : JSON.stringify(ir, null, 2)) : "No IR available"}
          </pre>
        </div>
      )}

      {/* Toast */}
      {toast.message && (
        <div className="fixed bottom-6 right-6 bg-gray-800 text-white px-4 py-2 rounded shadow flex items-center gap-3 z-50">
          <span>{toast.message}</span>
          <button
            onClick={() => setToast({ message: "" })}
            className="text-sm opacity-80"
          >
            ✕
          </button>
        </div>
      )}
    </div>
  );
}
