import React, { useEffect, useState } from "react";
import { fetchSnippets } from "./api";

export default function SnippetList() {
  const [snippets, setSnippets] = useState([]);

  useEffect(() => {
    fetchSnippets().then(setSnippets).catch(console.error);
  }, []);

  return (
    <div>
      <h3>Snippets</h3>
      <ul>
        {snippets.map((s) => (
          <li key={s.id}>
            <b>{s.title}</b> ({s.lang}) – {s.created_at}
          </li>
        ))}
      </ul>
    </div>
  );
}
