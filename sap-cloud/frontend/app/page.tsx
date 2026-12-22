"use client";

import dynamic from "next/dynamic";
import { useState } from "react";

const StructuralViewport = dynamic(() => import("./StructuralViewport"), { ssr: false });

export default function HomePage() {
  const [selected, setSelected] = useState("F1");
  const [chat, setChat] = useState("");
  const [chatHistory, setChatHistory] = useState<string[]>([
    "Structural context ready. Select a member or ask to modify the model.",
  ]);
  const members = ["F1", "F2", "F3", "F4"] as const;

  function sendMessage() {
    if (!chat.trim()) return;
    setChatHistory((history) => [
      ...history,
      `You: ${chat}`,
      `Assistant: ${selected} is selected. Model changes require verified solver tool calls.`,
    ]);
    setChat("");
  }

  function exportReport() {
    const report = JSON.stringify({
      selectedMember: selected,
      status: "No unverified result generated",
      format: "engineering-report-placeholder",
    }, null, 2);
    const url = URL.createObjectURL(new Blob([report], { type: "application/json" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "sap-cloud-calculation-report.json";
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <main style={{ display: "grid", gridTemplateColumns: "1fr 320px", height: "100vh", color: "#e5e7eb", background: "#0f172a" }}>
      <section style={{ position: "relative" }}>
        <div style={{ position: "absolute", zIndex: 2, left: 16, top: 16 }}>
          <h1 style={{ margin: 0 }}>SAP Cloud</h1>
          <span>Structural Analysis &amp; AI Design Studio</span>
        </div>
        <StructuralViewport selected={selected} onSelect={setSelected} />
      </section>
      <aside style={{ borderLeft: "1px solid #334155", display: "grid", gridTemplateRows: "auto 1fr auto", padding: 12 }}>
        <div>
          <b>Selected: {selected}</b>
          <table style={{ width: "100%", marginTop: 12, fontSize: 12 }}>
            <thead>
              <tr><th>ID</th><th>Section</th><th>D/C</th></tr>
            </thead>
            <tbody>
              {members.map((id) => (
                <tr key={id} onClick={() => setSelected(id)} style={{ cursor: "pointer" }}>
                  <td>{id}</td><td>W12X40</td><td>--</td>
                </tr>
              ))}
            </tbody>
          </table>
          <button onClick={exportReport} style={{ marginTop: 12 }}>Export JSON report</button>
        </div>
        <div style={{ overflowY: "auto", paddingTop: 12 }}>
          {chatHistory.map((line, index) => <p key={index} style={{ fontSize: 13 }}>{line}</p>)}
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <input
            aria-label="Engineering chat"
            value={chat}
            onChange={(event) => setChat(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && sendMessage()}
            style={{ flex: 1 }}
          />
          <button onClick={sendMessage}>Send</button>
        </div>
      </aside>
    </main>
  );
}
