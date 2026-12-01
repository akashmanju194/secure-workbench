/**
 * AegisWorkbench - Client Application Controller
 * Manages operator interaction, dynamic model selection, agent execution stream,
 * deliverable downloads, and real-time sovereign air-gap packet telemetry.
 */

let stagedFiles = [];

// DOM Elements
const promptInput = document.getElementById('promptInput');
const btnRunAgent = document.getElementById('btnRunAgent');
const traceTimeline = document.getElementById('traceTimeline');
const traceStatus = document.getElementById('traceStatus');
const deliverablesList = document.getElementById('deliverablesList');
const artifactCount = document.getElementById('artifactCount');
const attachmentsList = document.getElementById('attachmentsList');
const modelOverrideSelect = document.getElementById('modelOverrideSelect');

// Telemetry DOM
const wanEgressStat = document.getElementById('wanEgressStat');
const telWanEgress = document.getElementById('telWanEgress');
const telLoopback = document.getElementById('telLoopback');
const telExtHosts = document.getElementById('telExtHosts');
const socketTableBody = document.querySelector('#socketTable tbody');
const btnDownloadAudit = document.getElementById('btnDownloadAudit');

// Scenario Buttons
const btnScenario1 = document.getElementById('btnScenario1');
const btnScenario2 = document.getElementById('btnScenario2');
const btnScenario3 = document.getElementById('btnScenario3');
const btnAttachNdt = document.getElementById('btnAttachNdt');
const btnAttachPid = document.getElementById('btnAttachPid');

// Modal Elements
const previewModal = document.getElementById('previewModal');
const modalTitle = document.getElementById('modalTitle');
const modalBody = document.getElementById('modalBody');
const btnCloseModal = document.getElementById('btnCloseModal');

// ==============================================================================
// 1. Staged Attachments Management
// ==============================================================================
function renderStagedFiles() {
  attachmentsList.innerHTML = '';
  if (stagedFiles.length === 0) {
    attachmentsList.innerHTML = '<span class="empty-hint">No confidential files attached yet</span>';
    return;
  }

  stagedFiles.forEach((f, idx) => {
    const pill = document.createElement('div');
    pill.className = 'staged-file-pill';
    pill.innerHTML = `
      <span>📎</span>
      <span>${f.filename}</span>
      <span class="staged-file-remove" data-index="${idx}" title="Remove file">✕</span>
    `;
    attachmentsList.appendChild(pill);
  });

  // Attach remove handlers
  document.querySelectorAll('.staged-file-remove').forEach(btn => {
    btn.addEventListener('click', (e) => {
      const idx = parseInt(e.target.dataset.index);
      stagedFiles.splice(idx, 1);
      renderStagedFiles();
    });
  });
}

function attachSampleFile(filename, label) {
  if (!stagedFiles.some(f => f.filename === filename)) {
    stagedFiles.push({ filename, url: `/api/samples/${filename}`, type: 'image' });
    renderStagedFiles();
  }
}

// ==============================================================================
// 2. Scenario Launchers
// ==============================================================================
btnScenario1.addEventListener('click', () => {
  promptInput.value = "Review the attached scanned ultrasonic thickness inspection report for Heat Exchanger 11-E-102B. Extract thickness readings, calculate remaining service life per API 570, verify retirement thresholds against OISD-118, and draft a formal PSU Note for Approval (.docx) with statutory justification and signature blocks.";
  stagedFiles = [{ filename: "ndt_inspection_heat_exchanger.png", url: "/api/samples/ndt_inspection_heat_exchanger.png", type: "image" }];
  renderStagedFiles();
  highlightActiveModel('multimodal');
  promptInput.focus();
});

btnScenario2.addEventListener('click', () => {
  promptInput.value = "Perform ASME B31.3 straight pipe wall thickness calculation for hydrocarbon gas line (NPS 8, Design Pressure 3.5 MPa, Temp 180°C, Material ASTM A106 Gr B, Corrosion Allowance 3.0mm). Execute formulas in sandbox, generate pressure envelope plot, and output verified engineering calculation spreadsheet (.xlsx).";
  stagedFiles = [];
  renderStagedFiles();
  highlightActiveModel('coder');
  promptInput.focus();
});

btnScenario3.addEventListener('click', () => {
  promptInput.value = "Inspect the attached refinery P&ID drawing for Hydrocracker Effluent Pump Manifold (11-P-101A/B). Review safety layout against OISD-118 Section 5.4, identify missing relief bypass valves or hazardous configurations, and generate an executive review slide deck (.pptx).";
  stagedFiles = [{ filename: "refinery_pid_pump_manifold.png", url: "/api/samples/refinery_pid_pump_manifold.png", type: "image" }];
  renderStagedFiles();
  highlightActiveModel('multimodal');
  promptInput.focus();
});

btnAttachNdt.addEventListener('click', () => {
  attachSampleFile("ndt_inspection_heat_exchanger.png", "Sample NDT Scan");
});

btnAttachPid.addEventListener('click', () => {
  attachSampleFile("refinery_pid_pump_manifold.png", "Sample P&ID CAD");
});

function highlightActiveModel(modelKey) {
  document.querySelectorAll('.model-row').forEach(row => {
    if (row.dataset.model === modelKey) {
      row.classList.add('active');
    } else {
      row.classList.remove('active');
    }
  });
}

// ==============================================================================
// 3. Agent Execution Engine
// ==============================================================================
btnRunAgent.addEventListener('click', async () => {
  const prompt = promptInput.value.trim();
  if (!prompt) {
    alert("Please enter an engineering prompt or click one of the demo scenarios.");
    return;
  }

  btnRunAgent.disabled = true;
  btnRunAgent.innerHTML = `<span>⏳</span><span>Processing Air-Gapped...</span>`;
  traceStatus.textContent = "Agent Executing...";
  traceTimeline.innerHTML = '';

  try {
    const payload = {
      prompt: prompt,
      files: stagedFiles,
      manual_override: modelOverrideSelect.value || null
    };

    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      throw new Error(`Server returned error ${res.status}`);
    }

    const data = await res.json();
    renderAgentTrace(data);
    renderArtifacts(data.artifacts);
    fetchNetworkTelemetry(); // Refresh network telemetry
  } catch (err) {
    traceTimeline.innerHTML = `
      <div class="step-card" style="border-left-color: #ef4444;">
        <div class="step-title" style="color: #ef4444;">Execution Error</div>
        <div class="step-details">${err.message}</div>
      </div>
    `;
    traceStatus.textContent = "Execution Failed";
  } finally {
    btnRunAgent.disabled = false;
    btnRunAgent.innerHTML = `<span class="run-icon">▶</span><span>Execute Sovereign Agent</span>`;
  }
});

function renderAgentTrace(data) {
  traceStatus.textContent = `Completed in ${data.execution_duration_seconds}s (100% On-Prem)`;
  traceTimeline.innerHTML = '';

  // Render Steps
  data.steps.forEach(step => {
    const stepEl = document.createElement('div');
    stepEl.className = `step-card step-${step.type}`;

    let extraHtml = '';

    // If sandbox execution
    if (step.sandbox_output) {
      extraHtml += `<div class="sandbox-output-block">${escapeHtml(step.sandbox_output)}</div>`;
    }

    // If citations present
    if (step.citations && step.citations.length > 0) {
      extraHtml += `
        <div class="citation-pills">
          ${step.citations.map(c => `<span class="cit-pill">📌 ${escapeHtml(c)}</span>`).join('')}
        </div>
      `;
    }

    stepEl.innerHTML = `
      <div class="step-header">
        <div class="step-title-group">
          <span class="step-badge">STEP ${step.step_number}</span>
          <span class="step-title">${step.title}</span>
        </div>
        <span class="step-model">${step.model_used}</span>
      </div>
      <div class="step-details">${step.details}</div>
      ${extraHtml}
    `;

    traceTimeline.appendChild(stepEl);
  });

  // Render Synthesized Summary Box
  const summaryBox = document.createElement('div');
  summaryBox.className = 'summary-box';
  summaryBox.innerHTML = `
    <div class="summary-title">
      <span>🛡️</span>
      <span>SOVEREIGN DELIVERABLE MEMORANDUM & COMPLIANCE VERIFICATION</span>
    </div>
    <div class="summary-text">${formatMarkdown(data.summary)}</div>
  `;
  traceTimeline.appendChild(summaryBox);
}

// ==============================================================================
// 4. Deliverables Studio Rendering
// ==============================================================================
function renderArtifacts(artifacts) {
  deliverablesList.innerHTML = '';
  artifactCount.textContent = `${artifacts.length} Artifacts`;

  if (!artifacts || artifacts.length === 0) {
    deliverablesList.innerHTML = `<div class="no-artifacts">No deliverable files created.</div>`;
    return;
  }

  artifacts.forEach(art => {
    const card = document.createElement('div');
    card.className = 'artifact-card';

    let icon = '📄';
    let typeName = 'Document';
    if (art.filename.endsWith('.docx')) {
      icon = '📝';
      typeName = 'Official PSU Note Sheet (.docx)';
    } else if (art.filename.endsWith('.xlsx')) {
      icon = '📊';
      typeName = 'Engineering Calculation Workbook (.xlsx)';
    } else if (art.filename.endsWith('.pptx')) {
      icon = '📽️';
      typeName = 'Executive Review Deck (.pptx)';
    } else if (art.filename.endsWith('.png')) {
      icon = '📈';
      typeName = 'Degradation / Pressure Curve (.png)';
    }

    card.innerHTML = `
      <div class="art-left">
        <span class="art-icon">${icon}</span>
        <div class="art-info">
          <span class="art-name">${art.filename}</span>
          <span class="art-type">${typeName}</span>
        </div>
      </div>
      <div class="art-actions">
        ${art.filename.endsWith('.png') ? `<button class="btn-download-art btn-preview-img" data-url="${art.url}" data-name="${art.filename}">👁️ Preview</button>` : ''}
        <a href="${art.url}" download="${art.filename}" class="btn-download-art">⬇ Download</a>
      </div>
    `;

    deliverablesList.appendChild(card);
  });

  // Preview button triggers
  document.querySelectorAll('.btn-preview-img').forEach(btn => {
    btn.addEventListener('click', (e) => {
      openImagePreview(e.target.dataset.url, e.target.dataset.name);
    });
  });
}

function openImagePreview(url, title) {
  modalTitle.textContent = title;
  modalBody.innerHTML = `<img src="${url}" alt="${title}">`;
  previewModal.classList.add('open');
}

btnCloseModal.addEventListener('click', () => {
  previewModal.classList.remove('open');
});

// ==============================================================================
// 5. Live Sovereign Air-Gap Network Telemetry
// ==============================================================================
async function fetchNetworkTelemetry() {
  try {
    const res = await fetch('/api/network-status');
    if (!res.ok) return;
    const data = await res.json();

    // Update Top Badge
    wanEgressStat.textContent = `${data.wan_egress_bytes} BYTES WAN`;

    // Update Telemetry Panel
    telWanEgress.textContent = `${(data.wan_egress_bytes / 1024).toFixed(2)} KB`;
    telLoopback.textContent = `${(data.loopback_bytes / 1024).toFixed(2)} KB`;
    telExtHosts.textContent = `${data.external_connections_detected} (BLOCKED)`;

    // Update Socket Table
    socketTableBody.innerHTML = '';
    if (data.sockets && data.sockets.length > 0) {
      data.sockets.slice(0, 5).forEach(s => {
        const row = document.createElement('tr');
        row.innerHTML = `
          <td>${s.local_address}</td>
          <td>${s.remote_address}</td>
          <td><span class="tag-loopback">Loopback (Sovereign)</span></td>
        `;
        socketTableBody.appendChild(row);
      });
    }
  } catch (e) {
    // Silent fail on local polling
  }
}

// Download Plain Text Audit Certificate
btnDownloadAudit.addEventListener('click', () => {
  window.location.href = '/api/network-audit';
});

// ==============================================================================
// Helper Utilities
// ==============================================================================
function escapeHtml(str) {
  return (str || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function formatMarkdown(text) {
  if (!text) return '';
  return text
    .replace(/^### (.*$)/gim, '<strong style="color: #6ee7b7; font-size: 13px;">$1</strong><br>')
    .replace(/\*\*(.*?)\*\*/gim, '<strong>$1</strong>')
    .replace(/\*(.*?)\*/gim, '<em>$1</em>')
    .replace(/`(.*?)`/gim, '<code style="background: rgba(255,255,255,0.08); padding: 1px 5px; border-radius: 3px; font-family: monospace;">$1</code>')
    .replace(/\[(.*?)\]\((.*?)\)/gim, '<a href="$2" download style="color: #38bdf8; text-decoration: underline;">$1</a>')
    .replace(/\n/gim, '<br>');
}

// Initialize on page load
document.addEventListener('DOMContentLoaded', () => {
  renderStagedFiles();
  fetchNetworkTelemetry();
  setInterval(fetchNetworkTelemetry, 3000); // Poll live packet monitor every 3s
});
