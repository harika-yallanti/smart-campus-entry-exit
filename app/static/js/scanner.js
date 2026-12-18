/**
 * Security Gate Scanner Controller
 * Camera QR Scanner + Manual Hardware/Barcode Keystroke Scanner
 * 3-Way Identity Verification & Movement Recording
 */

let currentScanResult = null;
let html5QrCode = null;

function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

async function performStudentLookup(query) {
  if (!query || !query.trim()) {
    showToast("Please enter or scan a Student ID or QR code.", "warning");
    return;
  }

  const cleanQuery = query.trim();

  // Check if running in offline mode
  if (OfflineSyncManager && OfflineSyncManager.isOffline()) {
    const offlineRes = OfflineSyncManager.lookupLocally(cleanQuery);
    if (!offlineRes.found) {
      showToast(offlineRes.message, "error");
      renderStudentNotFound(cleanQuery, offlineRes.message, offlineRes.auth_status || null);
      return;
    }
    renderStudentCard(offlineRes);
    return;
  }

  // Online API lookup
  try {
    const res = await fetch(`/gate/api/lookup?query=${encodeURIComponent(cleanQuery)}`);
    const data = await res.json();

    if (res.ok && data.success) {
      renderStudentCard(data);
    } else {
      showToast(data.message || "Student not found.", "error");
      renderStudentNotFound(cleanQuery, data.message || null, data.auth_status || null);
    }
  } catch (err) {
    console.error("Lookup error:", err);
    // If online request failed, attempt offline lookup fallback
    if (OfflineSyncManager) {
      showToast("Server connection error. Falling back to local offline store...", "warning");
      const offlineRes = OfflineSyncManager.lookupLocally(cleanQuery);
      if (offlineRes.found) {
        renderStudentCard(offlineRes);
        return;
      }
    }
    showToast("Lookup failed. Check network or server connection.", "error");
  }
}

function renderStudentNotFound(query, serverMessage = null, authStatus = null) {
  const container = document.getElementById("student-verification-container");
  if (!container) return;

  container.innerHTML = "";
  const emptyState = document.createElement("div");
  emptyState.className = "empty-state";

  const icon = document.createElement("div");
  icon.className = "empty-state-icon";
  icon.textContent = "❌";

  const heading = document.createElement("h3");
  heading.textContent = authStatus === "INVALID"
    ? "Invalid Out-Pass Authorization"
    : "Student Record Not Found";

  const desc = document.createElement("p");
  if (serverMessage) {
    desc.textContent = serverMessage;
  } else {
    desc.appendChild(document.createTextNode("Identifier "));
    const strong = document.createElement("strong");
    strong.textContent = query;
    desc.appendChild(strong);
    desc.appendChild(
      document.createTextNode(" is not recognized. Please inspect student's physical card or contact College Admin.")
    );
  }

  emptyState.appendChild(icon);
  emptyState.appendChild(heading);
  emptyState.appendChild(desc);
  container.appendChild(emptyState);
  currentScanResult = null;
}

function setButtonDisabledState(btn, isDisabled) {
  if (!btn) return;
  btn.disabled = isDisabled;
  btn.setAttribute("aria-disabled", String(isDisabled));
  btn.style.cursor = isDisabled ? "not-allowed" : "";
  btn.style.opacity = isDisabled ? "0.65" : "";
  btn.style.backgroundColor = isDisabled ? "#e2e8f0" : "";
  btn.style.color = isDisabled ? "#64748b" : "";
  btn.style.borderColor = isDisabled ? "#cbd5e1" : "";
}

function updateMovementButtonsState() {
  const identityConfirmed = Boolean(document.getElementById("check-identity-confirmed")?.checked);
  const stuStatus = currentScanResult && currentScanResult.student ? currentScanResult.student.current_status : null;
  const isPermitted = Boolean(currentScanResult && currentScanResult.is_exit_permitted);

  const canEntry = identityConfirmed && (stuStatus === "UNKNOWN" || stuStatus === "VERIFICATION_REQUIRED");
  const canExit = identityConfirmed && stuStatus === "INSIDE" && isPermitted;
  const canReentry = identityConfirmed && stuStatus === "OUTSIDE";

  setButtonDisabledState(document.getElementById("btn-record-entry"), !canEntry);
  setButtonDisabledState(document.getElementById("btn-record-exit"), !canExit);
  setButtonDisabledState(document.getElementById("btn-record-reentry"), !canReentry);
}

function renderStudentCard(data) {
  currentScanResult = data;
  const container = document.getElementById("student-verification-container");
  if (!container) return;

  const stu = data.student;
  const auth = data.authorization;
  const authStatus = data.auth_status;
  const authMsg = data.auth_message;
  const isPermitted = Boolean(data.is_exit_permitted);
  const isAuthScan = data.lookup_type === "AUTHORIZATION" && data.scanned_auth_code;

  let badgeClass = "badge-used";
  if (authStatus === "APPROVED_VALID") {
    badgeClass = "badge-approved";
  } else if (authStatus === "NOT_YET_VALID" || authStatus === "PENDING_OFFLINE_SYNC") {
    badgeClass = "badge-pending";
  } else if (["EXPIRED", "ALREADY_USED", "CANCELLED", "REJECTED", "INVALID"].includes(authStatus)) {
    badgeClass = "badge-rejected";
  }

  const statusBadge = stu.current_status === "INSIDE" ?
    '<span class="badge badge-inside">● Recorded INSIDE Campus</span>' :
    '<span class="badge badge-outside">● Recorded OUTSIDE Campus</span>';

  const pendingOfflineMovement = data.pending_offline_movement ||
    (typeof OfflineSyncManager !== "undefined" &&
      OfflineSyncManager &&
      typeof OfflineSyncManager.getPendingOfflineMovement === "function"
      ? OfflineSyncManager.getPendingOfflineMovement(stu.id, stu.roll_number)
      : null);

  const pendingBadge = pendingOfflineMovement
    ? `<span class="badge badge-pending" style="margin-left: 0.35rem;">⏳ PENDING OFFLINE ${escapeHtml(pendingOfflineMovement)} (Awaiting Sync)</span>`
    : "";

  const scanSourceNotice = isAuthScan
    ? `<div style="margin-bottom: 0.75rem; font-size: 0.78rem; color: #0f766e; background: #f0fdfa; border: 1px solid #99f6e4; padding: 0.35rem 0.65rem; border-radius: 6px;">
         <strong>Scanned QR:</strong> Out-Pass Authorization Token (<code>${escapeHtml(data.scanned_auth_code)}</code>)
       </div>`
    : "";

  container.innerHTML = `
    <div class="card" style="border-left: 4px solid ${isPermitted ? '#10b981' : '#f59e0b'};">
      ${scanSourceNotice}
      <div style="display: flex; gap: 1.25rem; flex-wrap: wrap;">
        <!-- Student Photo -->
        <div style="width: 110px; height: 130px; border-radius: 8px; overflow: hidden; background: #e2e8f0; border: 2px solid #cbd5e1; flex-shrink: 0;">
          <img src="${escapeHtml(stu.photo_url)}" alt="Student Photo" style="width: 100%; height: 100%; object-fit: cover;" onerror="this.src='/static/uploads/avatars/default.png';">
        </div>

        <!-- Student Info -->
        <div style="flex: 1; min-width: 200px;">
          <div style="display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 0.5rem;">
            <div>
              <h2 style="font-size: 1.3rem; font-weight: 700; color: #0f172a; margin-bottom: 0.2rem;">${escapeHtml(stu.name)}</h2>
              <div style="font-family: monospace; font-size: 0.95rem; font-weight: 600; color: #2563eb;">${escapeHtml(stu.roll_number)}</div>
              <div style="font-size: 0.85rem; color: #64748b; margin-top: 0.2rem;">${escapeHtml(stu.department)} • ${escapeHtml(stu.year)} (${escapeHtml(stu.class_name)})</div>
            </div>
            <div>${statusBadge}${pendingBadge}</div>
          </div>

          <!-- Latest Movement -->
          <div style="margin-top: 0.75rem; font-size: 0.8rem; color: #475569; background: #f8fafc; padding: 0.4rem 0.75rem; border-radius: 6px; border: 1px solid #e2e8f0;">
            <strong>Latest Recorded Movement:</strong> ${stu.latest_movement ? `${escapeHtml(stu.latest_movement.type)} at ${escapeHtml(stu.latest_movement.time)} (${escapeHtml(stu.latest_movement.gate)})` : 'No prior movements today'}
          </div>
        </div>
      </div>

      <!-- Out-pass authorization section -->
      <div style="margin-top: 1.25rem; padding-top: 1rem; border-top: 1px solid #e2e8f0;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; gap: 0.5rem; flex-wrap: wrap;">
          <h4 style="font-size: 0.95rem; font-weight: 600; color: #0f172a;">Out-Pass Authorization Status</h4>
          <span class="badge ${badgeClass}">${escapeHtml(authMsg)}</span>
        </div>

        ${auth ? `
          <div style="background: #f1f5f9; padding: 0.75rem; border-radius: 6px; font-size: 0.82rem; color: #334155;">
            <div><strong>Pass Number:</strong> ${escapeHtml(auth.outpass_number)} | <strong>Auth Token:</strong> <code>${escapeHtml(auth.auth_code)}</code></div>
            <div><strong>Reason:</strong> ${escapeHtml(auth.reason_category)} - ${escapeHtml(auth.reason_details)}</div>
            <div><strong>Permitted Window:</strong> ${escapeHtml(auth.valid_from)} to ${escapeHtml(auth.valid_until)}</div>
            <div><strong>Expected Return:</strong> ${escapeHtml(auth.expected_return)}</div>
          </div>
        ` : `
          <div style="font-size: 0.82rem; color: #64748b; font-style: italic;">
            No out-pass authorization requested for this student. Normal campus exit requires approved permission during college hours.
          </div>
        `}
      </div>

      <!-- 3-Way Identity Verification Checklist -->
      <div class="three-way-check-card">
        <div class="three-way-check-title">
          <span>🔍</span> <span>3-Way Identity Verification (Mandatory Security Check)</span>
        </div>
        <p style="font-size: 0.78rem; color: #64748b; margin-bottom: 0.5rem;">
          Compare the physical student card, the portal photograph above, and the actual student standing at the gate.
        </p>
        <label style="display: flex; align-items: center; gap: 0.5rem; font-size: 0.82rem; cursor: pointer;">
          <input type="checkbox" id="check-identity-confirmed">
          <span>I confirm that the student's physical identity matches the card and photo.</span>
        </label>
      </div>

      <div style="display: flex; gap: 0.75rem; margin-top: 1.25rem; flex-wrap: wrap;">
        <button type="button" class="btn btn-primary" id="btn-record-entry" onclick="submitGateMovement('ENTRY')"
          disabled aria-disabled="true" style="flex: 1; opacity: 0.65; cursor: not-allowed; background-color: #e2e8f0; color: #64748b; border-color: #cbd5e1;">
          ⬇ Record Student Entry
        </button>

        <button type="button" class="btn btn-success" id="btn-record-exit" onclick="submitGateMovement('EXIT')"
          disabled aria-disabled="true" style="flex: 1; opacity: 0.65; cursor: not-allowed; background-color: #e2e8f0; color: #64748b; border-color: #cbd5e1;">
          ⬆ Record Approved Exit
        </button>

        <button type="button" class="btn btn-secondary" id="btn-record-reentry" onclick="submitGateMovement('RE_ENTRY')"
          disabled aria-disabled="true" style="flex: 1; opacity: 0.65; cursor: not-allowed; background-color: #e2e8f0; color: #64748b; border-color: #cbd5e1;">
          🔄 Record Re-Entry
        </button>
      </div>
    </div>
  `;

  const identityCheckbox = document.getElementById("check-identity-confirmed");
  if (identityCheckbox) {
    identityCheckbox.addEventListener("change", updateMovementButtonsState);
  }
  updateMovementButtonsState();
}

async function submitGateMovement(movementType) {
  if (!currentScanResult || !currentScanResult.student) {
    showToast("Please scan or look up a student first.", "warning");
    return;
  }

  const identityConfirmed = document.getElementById("check-identity-confirmed")?.checked;
  if (!identityConfirmed) {
    showToast("Verification failed: You must confirm student identity before recording movement.", "error");
    return;
  }

  const stu = currentScanResult.student;
  const isPermitted = Boolean(currentScanResult.is_exit_permitted);
  const authCode = currentScanResult.scanned_auth_code ||
    (currentScanResult.authorization ? currentScanResult.authorization.auth_code : null);

  if (movementType === "ENTRY" && stu.current_status !== "UNKNOWN" && stu.current_status !== "VERIFICATION_REQUIRED") {
    showToast(`ENTRY DENIED: Student status is '${stu.current_status}'.`, "error");
    return;
  }

  if (movementType === "RE_ENTRY" && stu.current_status !== "OUTSIDE") {
    showToast(`RE_ENTRY DENIED: Student status is '${stu.current_status}'; RE_ENTRY requires OUTSIDE status.`, "error");
    return;
  }

  if (movementType === "EXIT") {
    if (stu.current_status !== "INSIDE") {
      showToast(`EXIT DENIED: Student status is '${stu.current_status}'; EXIT requires INSIDE status.`, "error");
      return;
    }
    if (!isPermitted) {
      showToast(
        currentScanResult.auth_message || "EXIT DENIED: Student does not have a valid approved out-pass authorization.",
        "error"
      );
      return;
    }
    if (!authCode) {
      showToast("EXIT DENIED: Missing Out-Pass authorization code.", "error");
      return;
    }
  }

  // Handle Offline Recording
  if (OfflineSyncManager && OfflineSyncManager.isOffline()) {
    const offlineRecord = {
      local_id: "LOC-" + Date.now(),
      student_id: stu.id,
      roll_number: stu.roll_number,
      movement_type: movementType,
      auth_code: movementType === "EXIT" ? authCode : (currentScanResult.authorization ? currentScanResult.authorization.auth_code : null),
      timestamp: new Date().toISOString(),
      gate_name: "Main Campus Gate",
      identity_confirmed: Boolean(identityConfirmed),
      is_emergency: false,
      emergency_reason: null
    };
    const queued = OfflineSyncManager.queueOfflineMovement(offlineRecord);
    if (!queued) {
      return;
    }
    // Preserve confirmed stu.current_status; display separate pending offline movement state
    currentScanResult.pending_offline_movement = movementType;
    if (movementType === "EXIT" && authCode) {
      currentScanResult.is_exit_permitted = false;
      currentScanResult.auth_status = "PENDING_OFFLINE_SYNC";
      currentScanResult.auth_message = `Out-Pass authorization ${authCode} is already queued for offline EXIT sync.`;
    }
    renderStudentCard(currentScanResult);
    return;
  }

  // Online Recording
  const formData = new FormData();
  formData.append("student_id", stu.id);
  formData.append("movement_type", movementType);
  formData.append("gate_name", "Main Campus Gate");
  formData.append("identity_confirmed", identityConfirmed ? "true" : "false");
  if (movementType === "EXIT") {
    formData.append("auth_code", authCode);
  }

  try {
    const res = await fetch("/gate/api/record-movement", {
      method: "POST",
      body: formData
    });
    const data = await res.json();

    if (res.ok && data.success) {
      showToast(data.message, "success");
      // Update local object and rerender
      stu.current_status = data.new_status;
      renderStudentCard(currentScanResult);
      // Auto-refresh movement table after 1s
      setTimeout(() => window.location.reload(), 1500);
    } else {
      showToast(data.message || "Failed to record movement.", "error");
    }
  } catch (err) {
    console.error("Record movement error:", err);
    showToast("Network failure. Consider switching to offline mode.", "error");
  }
}

// Camera Scanner Initialization
function initCameraScanner() {
  const readerEl = document.getElementById("reader");
  if (!readerEl) return;

  if (typeof Html5Qrcode !== "undefined") {
    html5QrCode = new Html5Qrcode("reader");
    const config = { fps: 10, qrbox: { width: 220, height: 220 } };

    html5QrCode.start(
      { facingMode: "environment" },
      config,
      (decodedText) => {
        console.log("QR Decoded text:", decodedText);
        showToast("QR Code Scanned successfully!", "info");
        performStudentLookup(decodedText);
      },
      (errorMessage) => {
        // Scanning frame without QR, normal behavior
      }
    ).catch(err => {
      console.warn("Camera start warning:", err);
      readerEl.innerHTML = `
        <div style="color: #94a3b8; text-align: center; padding: 2rem;">
          <div style="font-size: 2rem; margin-bottom: 0.5rem;">📷</div>
          <p>Camera permission or hardware not detected.</p>
          <p style="font-size: 0.8rem; margin-top: 0.5rem;">Use the manual scanner input box or test roll numbers below.</p>
        </div>
      `;
    });
  }
}

document.addEventListener("DOMContentLoaded", function() {
  // Listen for Enter on manual scanner input
  const manualInput = document.getElementById("manual-scan-input");
  if (manualInput) {
    manualInput.addEventListener("keypress", function(e) {
      if (e.key === "Enter") {
        e.preventDefault();
        performStudentLookup(this.value);
      }
    });
  }

  initCameraScanner();
});
