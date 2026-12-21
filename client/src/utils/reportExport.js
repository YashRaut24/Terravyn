/**
 * Safe client-side report exporters (CSV, formatted HTML, Print/PDF).
 */

export function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function getSafeUrl(rawUrl) {
  if (typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "http:" || parsed.protocol === "https:"
      ? parsed.href
      : null;
  } catch {
    return null;
  }
}

export function escapeCsvCell(value) {
  const raw = String(value ?? "");
  // Neutralize spreadsheet formula injection for untrusted text.
  const neutralized = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
  if (/[",\n\r]/.test(neutralized)) {
    return `"${neutralized.replace(/"/g, '""')}"`;
  }
  return neutralized;
}

export function slugifyFilename(name) {
  return (
    String(name || "terravyn-report")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 48) || "terravyn-report"
  );
}

function collectFindings(analysis) {
  const list = [];
  const states = analysis?.agent_states ?? {};
  for (const state of Object.values(states)) {
    for (const finding of state?.findings ?? []) {
      list.push(finding);
    }
  }
  return list;
}

export function buildReportCsv(analysis) {
  const rows = [
    [
      "Section",
      "Rank",
      "Region",
      "Overall Score",
      "Demand (35%)",
      "Competitors (25%)",
      "Regulations (20%)",
      "Distribution (20%)",
      "Open Gaps",
    ],
  ];

  const compRegions = analysis?.comparison?.regions ?? [];
  if (compRegions.length > 0) {
    for (const row of compRegions) {
      rows.push([
        "Score Table",
        row.rank,
        row.region,
        row.overall_score.toFixed(2),
        row.topic_scores?.demand ?? 0,
        row.topic_scores?.competitors ?? 0,
        row.topic_scores?.regulations ?? 0,
        row.topic_scores?.distribution ?? 0,
        row.open_gap_count ?? 0,
      ]);
    }
  }

  rows.push([]);
  rows.push([
    "Section",
    "Finding ID",
    "Region",
    "Topic",
    "Confidence",
    "Claim",
    "Evidence",
    "Source URL",
  ]);
  for (const finding of collectFindings(analysis)) {
    rows.push([
      "Citation",
      finding.id,
      finding.region,
      finding.topic,
      finding.confidence,
      finding.claim,
      finding.evidence,
      getSafeUrl(finding.source_url) ?? "",
    ]);
  }

  return rows.map((row) => row.map(escapeCsvCell).join(",")).join("\r\n");
}

export function buildReportHtml(analysis) {
  const report = analysis?.report;
  const findings = collectFindings(analysis);
  const findingsById = new Map(findings.map((f) => [f.id, f]));
  const compRegions = analysis?.comparison?.regions ?? [];
  const title = escapeHtml(analysis?.product || "Terravyn Market-Entry Report");
  const subtitle = escapeHtml(
    `${analysis?.price_band ?? ""} · ${analysis?.target_customer ?? ""}`
  );
  const recommended = report?.recommended_region
    ? `<p><strong>Recommended Region:</strong> ${escapeHtml(report.recommended_region)}</p>`
    : "";

  const scoreRowsHtml = compRegions
    .map(
      (row) => `
      <tr>
        <td>#${escapeHtml(row.rank)}</td>
        <td><strong>${escapeHtml(row.region)}</strong></td>
        <td>${escapeHtml(row.overall_score.toFixed(2))} / 100</td>
        <td>${escapeHtml(row.topic_scores?.demand ?? 0)}</td>
        <td>${escapeHtml(row.topic_scores?.competitors ?? 0)}</td>
        <td>${escapeHtml(row.topic_scores?.regulations ?? 0)}</td>
        <td>${escapeHtml(row.topic_scores?.distribution ?? 0)}</td>
        <td>${escapeHtml(row.open_gap_count ?? 0)}</td>
      </tr>`
    )
    .join("");

  const keyClaimsHtml = (report?.key_claims ?? [])
    .map((claim) => {
      const finding = findingsById.get(claim.finding_id);
      const url = finding ? getSafeUrl(finding.source_url) : null;
      const sourceHtml = url
        ? `<a href="${escapeHtml(url)}" target="_blank" rel="noreferrer noopener">${escapeHtml(url)}</a>`
        : escapeHtml(claim.finding_id);
      return `<li><strong>${escapeHtml(claim.statement)}</strong> <em>(${escapeHtml(claim.confidence)} confidence)</em><br/><span class="muted">Source: ${sourceHtml}</span></li>`;
    })
    .join("");

  const regionPlansHtml = (report?.region_plans ?? [])
    .map(
      (plan) => `
      <section class="region-card">
        <h3>#${escapeHtml(plan.rank)} ${escapeHtml(plan.region)} — ${escapeHtml(plan.overall_score.toFixed(2))} / 100</h3>
        <p>${escapeHtml(plan.recommendation)}</p>
        ${
          plan.next_steps?.length
            ? `<h4>Next Steps</h4><ul>${plan.next_steps.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ul>`
            : ""
        }
        ${
          plan.open_gaps?.length
            ? `<h4>Open Gaps</h4><ul>${plan.open_gaps.map((g) => `<li>${escapeHtml(g)}</li>`).join("")}</ul>`
            : ""
        }
      </section>`
    )
    .join("");

  const citationsHtml = findings
    .map((f) => {
      const url = getSafeUrl(f.source_url);
      const linkHtml = url
        ? `<a href="${escapeHtml(url)}" target="_blank" rel="noreferrer noopener">${escapeHtml(url)}</a>`
        : "Tool evidence (no external URL)";
      return `<li><strong>[${escapeHtml(f.region)} · ${escapeHtml(f.topic)} · ${escapeHtml(f.confidence)}]</strong> ${escapeHtml(f.claim)}<br/><span class="muted">${escapeHtml(f.evidence)} — ${linkHtml}</span></li>`;
    })
    .join("");

  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>${title} — Terravyn Report</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; color: #0f172a; max-width: 900px; margin: 2rem auto; padding: 0 1.25rem; line-height: 1.5; }
    h1 { margin-bottom: 0.25rem; }
    h2 { margin-top: 1.75rem; border-bottom: 1px solid #cbd5e1; padding-bottom: 0.3rem; }
    .muted { color: #475569; font-size: 0.9rem; }
    .summary { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 1rem; }
    table { width: 100%; border-collapse: collapse; margin-top: 0.75rem; font-size: 0.9rem; }
    th, td { border: 1px solid #cbd5e1; padding: 0.5rem 0.65rem; text-align: left; }
    th { background: #f1f5f9; }
    .region-card { border: 1px solid #e2e8f0; border-radius: 8px; padding: 0.9rem 1rem; margin-top: 0.75rem; background: #ffffff; }
    ul, ol { padding-left: 1.25rem; }
    li { margin-bottom: 0.45rem; }
    @media print { body { margin: 0.5in auto; } }
  </style>
</head>
<body>
  <header>
    <h1>${title}</h1>
    <p class="muted">${subtitle} · Generated by Terravyn</p>
    ${recommended}
  </header>
  <section class="summary">
    <h2>Executive Summary</h2>
    <p>${escapeHtml(report?.executive_summary ?? "")}</p>
  </section>
  ${
    scoreRowsHtml
      ? `<h2>Region Comparison</h2>
  <table>
    <thead><tr><th>Rank</th><th>Region</th><th>Overall</th><th>Demand</th><th>Competitors</th><th>Regulations</th><th>Distribution</th><th>Gaps</th></tr></thead>
    <tbody>${scoreRowsHtml}</tbody>
  </table>`
      : ""
  }
  ${keyClaimsHtml ? `<h2>Key Evidence-Backed Claims</h2><ul>${keyClaimsHtml}</ul>` : ""}
  ${regionPlansHtml ? `<h2>Regional Entry Plans</h2>${regionPlansHtml}` : ""}
  ${citationsHtml ? `<h2>Cited Sources &amp; Findings</h2><ol>${citationsHtml}</ol>` : ""}
</body>
</html>`;
}

export function triggerDownload(content, filename, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function downloadReportCsv(analysis) {
  const csv = buildReportCsv(analysis);
  const name = `${slugifyFilename(analysis?.product)}-report.csv`;
  triggerDownload(csv, name, "text/csv;charset=utf-8");
}

export function downloadReportHtml(analysis) {
  const html = buildReportHtml(analysis);
  const name = `${slugifyFilename(analysis?.product)}-report.html`;
  triggerDownload(html, name, "text/html;charset=utf-8");
}

export function printReportAsPdf(analysis) {
  const html = buildReportHtml(analysis);
  const popup = window.open("", "_blank", "noopener,noreferrer");
  if (popup && popup.document) {
    popup.document.open();
    popup.document.write(html);
    popup.document.close();
    popup.focus?.();
    popup.print?.();
    return true;
  }
  return false;
}
