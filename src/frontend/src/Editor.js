import React, { useState } from "react";
import { convertCode, saveSnippet } from "./api";

export default function Editor() {
  const [source, setSource] = useState("def add(a,b):\n    return a+b");
  const [fromLang, setFromLang] = useState("py");
  const [toLang, setToLang] = useState("js");
  const [output, setOutput] = useState("");

  const handleConvert = async () => {
    try {
      const res = await convertCode(source, fromLang, toLang);
      setOutput(res.output);
    } catch (err) {
      setOutput("Error: " + err.message);
    }
  };

  const handleSave = async () => {
    try {
      const snip = await saveSnippet("Untitled", toLang, output);
      alert("Saved snippet id " + snip.id);
    } catch (err) {
      alert("Save failed: " + err.message);
    }
  };

  return (
    <div style={{ display: "flex", gap: "1rem" }}>
      <div style={{ flex: 1 }}>
        <h3>Source</h3>
        <textarea
          rows={15}
          style={{ width: "100%" }}
          value={source}
          onChange={(e) => setSource(e.target.value)}
        />
        <div>
          From:{" "}
          <select value={fromLang} onChange={(e) => setFromLang(e.target.value)}>
            <option value="py">Python</option>
            <option value="js">JavaScript</option>
            <option value="c">C</option>
          </select>
          To:{" "}
          <select value={toLang} onChange={(e) => setToLang(e.target.value)}>
            <option value="py">Python</option>
            <option value="js">JavaScript</option>
            <option value="c">C</option>
          </select>
          <button onClick={handleConvert}>Convert</button>
          <button onClick={handleSave} disabled={!output}>
            Save
          </button>
        </div>
      </div>
      <div style={{ flex: 1 }}>
        <h3>Output</h3>
        <pre>{output}</pre>
      </div>
    </div>
  );
}
