"use client";

import type { ReactNode } from "react";

interface ReportViewProps {
  markdown: string;
  onClose: () => void;
}

function renderMarkdown(md: string): ReactNode[] {
  const lines = md.split("\n");
  const nodes: ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i] ?? "";
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    if (trimmed.startsWith("### ")) {
      nodes.push(<h3 key={i}>{trimmed.slice(4)}</h3>);
      i += 1;
      continue;
    }
    if (trimmed.startsWith("## ")) {
      nodes.push(<h2 key={i}>{trimmed.slice(3)}</h2>);
      i += 1;
      continue;
    }
    if (trimmed.startsWith("# ")) {
      nodes.push(<h1 key={i}>{trimmed.slice(2)}</h1>);
      i += 1;
      continue;
    }

    if (trimmed.startsWith("|")) {
      const tableLines: string[] = [];
      while (i < lines.length && (lines[i] ?? "").trim().startsWith("|")) {
        tableLines.push((lines[i] ?? "").trim());
        i += 1;
      }
      const parseRow = (row: string) =>
        row
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());
      const header = tableLines[0] ? parseRow(tableLines[0]) : [];
      const body = tableLines
        .slice(1)
        .filter((r) => !/^\|?\s*[-:| ]+\s*\|?$/.test(r))
        .map(parseRow);
      nodes.push(
        <table key={`tbl-${i}`} className="report-table">
          <thead>
            <tr>
              {header.map((h, ci) => (
                <th key={ci}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {body.map((r, ri) => (
              <tr key={ri}>
                {r.map((cell, ci) => (
                  <td key={ci}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>,
      );
      continue;
    }

    if (trimmed.startsWith("- ")) {
      const items: string[] = [];
      while (i < lines.length && (lines[i] ?? "").trim().startsWith("- ")) {
        items.push((lines[i] ?? "").trim().slice(2).replace(/\*\*/g, ""));
        i += 1;
      }
      nodes.push(
        <ul key={`ul-${i}`}>
          {items.map((item, idx) => (
            <li key={idx}>{item}</li>
          ))}
        </ul>,
      );
      continue;
    }

    nodes.push(<p key={i}>{trimmed.replace(/^_|_$/g, "")}</p>);
    i += 1;
  }

  return nodes;
}

export default function ReportView({ markdown, onClose }: ReportViewProps) {
  return (
    <div className="report-overlay" role="dialog" aria-label="Printable Calculation Report">
      <div className="report-toolbar no-print">
        <span>Calculation Report Preview</span>
        <div className="report-actions">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => window.print()}
          >
            Print
          </button>
          <button type="button" className="btn" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
      <article className="report-document">{renderMarkdown(markdown)}</article>
    </div>
  );
}
