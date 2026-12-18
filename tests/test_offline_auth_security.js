/**
 * Safe unit tests for OfflineSyncManager UTC parsing and duplicate offline EXIT prevention.
 */

const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

class MockLocalStorage {
  constructor() {
    this.store = {};
  }
  getItem(key) {
    return Object.prototype.hasOwnProperty.call(this.store, key) ? this.store[key] : null;
  }
  setItem(key, value) {
    this.store[key] = String(value);
  }
  removeItem(key) {
    delete this.store[key];
  }
  clear() {
    this.store = {};
  }
}

class MockElement {
  constructor(id, onHtmlSet = null) {
    this.id = id;
    this.innerText = "";
    this._innerHTML = "";
    this.className = "";
    this.disabled = false;
    this.checked = false;
    this.attributes = {};
    this.style = { display: "" };
    this.listeners = {};
    this._onHtmlSet = onHtmlSet;
  }
  get innerHTML() {
    return this._innerHTML;
  }
  set innerHTML(val) {
    this._innerHTML = String(val);
    if (this._onHtmlSet) this._onHtmlSet(this._innerHTML);
  }
  setAttribute(k, v) {
    this.attributes[k] = String(v);
  }
  getAttribute(k) {
    return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null;
  }
  addEventListener(evt, fn) {
    this.listeners[evt] = fn;
  }
  trigger(evt) {
    if (this.listeners[evt]) this.listeners[evt]({ target: this });
  }
}

function syncCardElementsFromHtml(html) {
  const cbMatch = html.match(/<input[^>]*id="check-identity-confirmed"[^>]*>/);
  if (cbMatch) {
    const cb = new MockElement("check-identity-confirmed");
    cb.checked = /\bchecked\b/.test(cbMatch[0]);
    elements["check-identity-confirmed"] = cb;
  }
  for (const btnId of ["btn-record-entry", "btn-record-exit", "btn-record-reentry"]) {
    const btnMatch = html.match(new RegExp(`<button[^>]*id="${btnId}"[^>]*>`));
    if (btnMatch) {
      const btn = new MockElement(btnId);
      btn.disabled = /\bdisabled\b/.test(btnMatch[0]);
      const bgMatch = btnMatch[0].match(/background-color:\s*([^;"]+)/);
      if (bgMatch) btn.style.backgroundColor = bgMatch[1].trim();
      const colorMatch = btnMatch[0].match(/(?:^|[;\s"])color:\s*([^;"]+)/);
      if (colorMatch) btn.style.color = colorMatch[1].trim();
      const cursorMatch = btnMatch[0].match(/cursor:\s*([^;"]+)/);
      if (cursorMatch) btn.style.cursor = cursorMatch[1].trim();
      elements[btnId] = btn;
    }
  }
}

const elements = {
  "gate-status-pill": new MockElement("gate-status-pill"),
  "toggle-offline-btn": new MockElement("toggle-offline-btn"),
  "pending-sync-badge": new MockElement("pending-sync-badge"),
  "btn-sync-now": new MockElement("btn-sync-now"),
  "student-verification-container": new MockElement("student-verification-container", syncCardElementsFromHtml),
  "manual-scan-input": new MockElement("manual-scan-input")
};

global.document = {
  readyState: "complete",
  getElementById: (id) => elements[id] || null,
  addEventListener: () => {}
};
global.window = {
  addEventListener: () => {},
  location: { reload: () => {} }
};
global.navigator = { onLine: true };
global.localStorage = new MockLocalStorage();
const toasts = [];
const alerts = [];
global.showToast = (msg, type) => {
  toasts.push({ msg, type });
};
global.alert = (msg) => {
  alerts.push(msg);
};

const { OfflineSyncManager } = require(path.join(__dirname, "../app/static/js/offline_sync.js"));

function loadScannerContext() {
  const scannerCode = fs.readFileSync(path.join(__dirname, "../app/static/js/scanner.js"), "utf8");
  const ctx = {
    console,
    Date,
    Boolean,
    String,
    JSON,
    FormData: class FormData {
      constructor() { this.entries = []; }
      append(k, v) { this.entries.push([k, v]); }
    },
    fetch: (...args) => global.fetch(...args),
    setTimeout: () => {},
    encodeURIComponent,
    document: global.document,
    window: global.window,
    OfflineSyncManager,
    showToast: global.showToast
  };
  vm.createContext(ctx);
  vm.runInContext(scannerCode, ctx);
  return ctx;
}

async function runTests() {
  console.log("Starting Offline Auth Security JS Tests...");

  // 1. UTC datetime parsing consistency (naive UTC strings vs Z vs explicit offset)
  const naiveUtc = OfflineSyncManager.parseUtcDate("2026-12-11T10:00:00");
  const zUtc = OfflineSyncManager.parseUtcDate("2026-12-11T10:00:00Z");
  const offsetUtc = OfflineSyncManager.parseUtcDate("2026-12-11T15:30:00+05:30");
  assert.strictEqual(naiveUtc.toISOString(), "2026-12-11T10:00:00.000Z", "Naive timestamp must be treated as UTC");
  assert.strictEqual(zUtc.toISOString(), "2026-12-11T10:00:00.000Z", "Z timestamp must parse as UTC");
  assert.strictEqual(offsetUtc.toISOString(), "2026-12-11T10:00:00.000Z", "Offset timestamp must normalize to same UTC instant");

  // 2. Lookup with valid, not-yet-valid, and expired UTC windows
  const nowMs = Date.now();
  const validFromZ = new Date(nowMs - 30 * 60 * 1000).toISOString();
  const validUntilZ = new Date(nowMs + 60 * 60 * 1000).toISOString();
  const futureFromNaive = new Date(nowMs + 60 * 60 * 1000).toISOString().replace("Z", "");
  const futureUntilNaive = new Date(nowMs + 120 * 60 * 1000).toISOString().replace("Z", "");
  const expiredFromZ = new Date(nowMs - 120 * 60 * 1000).toISOString();
  const expiredUntilZ = new Date(nowMs - 30 * 60 * 1000).toISOString();

  localStorage.setItem("gate_students_cache", JSON.stringify([
    {
      id: 1,
      roll_number: "22A91A0501",
      name: "Aarav Sharma",
      department: "CSE",
      qr_token: "STU-QR-22A91A0501-TEST",
      current_status: "INSIDE"
    },
    {
      id: 2,
      roll_number: "22A91A0542",
      name: "Ananya Verma",
      department: "CSE",
      qr_token: "STU-QR-22A91A0542-TEST",
      current_status: "INSIDE"
    },
    {
      id: 3,
      roll_number: "22A91A1208",
      name: "Rohan Patel",
      department: "IT",
      qr_token: "STU-QR-22A91A1208-TEST",
      current_status: "OUTSIDE"
    },
    {
      id: 4,
      roll_number: "22A91A9999",
      name: "Unknown Status Student",
      department: "IT",
      qr_token: "STU-QR-22A91A9999-TEST",
      current_status: "UNKNOWN"
    }
  ]));

  localStorage.setItem("gate_authorizations_cache", JSON.stringify([
    {
      auth_code: "AUTH-1-VALID01",
      student_id: 1,
      roll_number: "22A91A0501",
      reason: "Medical",
      valid_from: validFromZ,
      valid_until: validUntilZ
    },
    {
      auth_code: "AUTH-2-FUTURE1",
      student_id: 1,
      roll_number: "22A91A0501",
      reason: "Personal",
      valid_from: futureFromNaive,
      valid_until: futureUntilNaive
    },
    {
      auth_code: "AUTH-3-EXPIRED",
      student_id: 1,
      roll_number: "22A91A0501",
      reason: "Other",
      valid_from: expiredFromZ,
      valid_until: expiredUntilZ
    },
    {
      auth_code: "AUTH-4-FLAGGED",
      student_id: 2,
      roll_number: "22A91A0542",
      reason: "Conflict Test",
      valid_from: validFromZ,
      valid_until: validUntilZ
    }
  ]));

  const futureRes = OfflineSyncManager.lookupLocally("AUTH-2-FUTURE1");
  assert.strictEqual(futureRes.found, true);
  assert.strictEqual(futureRes.auth_status, "NOT_YET_VALID");
  assert.strictEqual(futureRes.is_exit_permitted, false);

  const expiredRes = OfflineSyncManager.lookupLocally("AUTH-3-EXPIRED");
  assert.strictEqual(expiredRes.found, true);
  assert.strictEqual(expiredRes.auth_status, "EXPIRED");
  assert.strictEqual(expiredRes.is_exit_permitted, false);

  const validRes = OfflineSyncManager.lookupLocally("AUTH-1-VALID01");
  assert.strictEqual(validRes.found, true);
  assert.strictEqual(validRes.auth_status, "APPROVED_VALID");
  assert.strictEqual(validRes.is_exit_permitted, true);

  // 3. Identity checkbox defaults unchecked, disabled buttons use neutral styling, and matrix tracks student status
  localStorage.setItem("pending_offline_sync", "[]");
  OfflineSyncManager.isSimulatedOffline = true;
  const scannerCtx = loadScannerContext();

  // INSIDE student without valid auth
  scannerCtx.renderStudentCard(futureRes);
  assert.strictEqual(elements["check-identity-confirmed"].checked, false);
  assert.strictEqual(elements["btn-record-entry"].disabled, true);
  assert.strictEqual(elements["btn-record-exit"].disabled, true);
  assert.strictEqual(elements["btn-record-reentry"].disabled, true);
  assert.strictEqual(elements["btn-record-exit"].style.backgroundColor, "#e2e8f0", "Disabled Exit must use neutral background");
  assert.strictEqual(elements["btn-record-exit"].style.cursor, "not-allowed");

  elements["check-identity-confirmed"].checked = true;
  elements["check-identity-confirmed"].trigger("change");
  assert.strictEqual(elements["btn-record-entry"].disabled, true, "Duplicate ENTRY must stay disabled when INSIDE");
  assert.strictEqual(elements["btn-record-exit"].disabled, true, "Exit must stay disabled when auth is invalid");
  assert.strictEqual(elements["btn-record-reentry"].disabled, true, "RE_ENTRY must stay disabled when INSIDE");

  // INSIDE student with valid auth
  scannerCtx.renderStudentCard(validRes);
  assert.strictEqual(elements["check-identity-confirmed"].checked, false);
  assert.strictEqual(elements["btn-record-entry"].disabled, true);
  assert.strictEqual(elements["btn-record-exit"].disabled, true);
  assert.strictEqual(elements["btn-record-reentry"].disabled, true);

  await scannerCtx.submitGateMovement("EXIT");
  assert.strictEqual(OfflineSyncManager.getLocalQueue().length, 0, "Unchecked identity must block EXIT queueing");

  elements["check-identity-confirmed"].checked = true;
  elements["check-identity-confirmed"].trigger("change");
  assert.strictEqual(elements["btn-record-entry"].disabled, true, "ENTRY stays disabled when INSIDE");
  assert.strictEqual(elements["btn-record-exit"].disabled, false, "EXIT enables when INSIDE + valid auth + identity confirmed");
  assert.strictEqual(elements["btn-record-exit"].style.backgroundColor, "", "Enabled Exit clears neutral disabled background");
  assert.strictEqual(elements["btn-record-reentry"].disabled, true, "RE_ENTRY stays disabled when INSIDE");

  elements["check-identity-confirmed"].checked = false;
  elements["check-identity-confirmed"].trigger("change");
  assert.strictEqual(elements["btn-record-exit"].disabled, true);
  assert.strictEqual(elements["btn-record-exit"].style.backgroundColor, "#e2e8f0");

  // OUTSIDE student: only RE_ENTRY enables after identity check
  const outsideLookup = OfflineSyncManager.lookupLocally("22A91A1208");
  scannerCtx.renderStudentCard(outsideLookup);
  elements["check-identity-confirmed"].checked = true;
  elements["check-identity-confirmed"].trigger("change");
  assert.strictEqual(elements["btn-record-entry"].disabled, true);
  assert.strictEqual(elements["btn-record-exit"].disabled, true);
  assert.strictEqual(elements["btn-record-reentry"].disabled, false);

  // UNKNOWN status student: only ENTRY enables after identity check
  const unknownLookup = OfflineSyncManager.lookupLocally("22A91A9999");
  scannerCtx.renderStudentCard(unknownLookup);
  elements["check-identity-confirmed"].checked = true;
  elements["check-identity-confirmed"].trigger("change");
  assert.strictEqual(elements["btn-record-entry"].disabled, false);
  assert.strictEqual(elements["btn-record-exit"].disabled, true);
  assert.strictEqual(elements["btn-record-reentry"].disabled, true);

  // Confirm identity on valid INSIDE student and queue offline EXIT
  scannerCtx.renderStudentCard(validRes);
  elements["check-identity-confirmed"].checked = true;
  elements["check-identity-confirmed"].trigger("change");
  await scannerCtx.submitGateMovement("EXIT");
  assert.strictEqual(OfflineSyncManager.getLocalQueue()[0].identity_confirmed, true);

  const cardHtml = elements["student-verification-container"].innerHTML;
  assert.ok(cardHtml.includes("Recorded INSIDE Campus"), "Confirmed campus status must remain INSIDE while offline EXIT is pending");
  assert.ok(cardHtml.includes("PENDING OFFLINE EXIT"), "UI must show separate PENDING OFFLINE EXIT indicator");
  assert.strictEqual(
    JSON.parse(localStorage.getItem("gate_students_cache"))[0].current_status,
    "INSIDE",
    "gate_students_cache must remain INSIDE prior to server sync"
  );

  // Duplicate offline EXIT via scanner.js must be blocked
  const queueBeforeDup = OfflineSyncManager.getLocalQueue().length;
  assert.strictEqual(queueBeforeDup, 1);
  const queuedDup = OfflineSyncManager.queueOfflineMovement({
    local_id: "LOC-DUP",
    student_id: 1,
    roll_number: "22A91A0501",
    movement_type: "EXIT",
    auth_code: "auth-1-valid01",
    timestamp: new Date().toISOString(),
    gate_name: "Main Campus Gate",
    is_emergency: false
  });
  assert.strictEqual(queuedDup, false, "Duplicate offline EXIT for same auth_code must be blocked");
  assert.strictEqual(OfflineSyncManager.getLocalQueue().length, 1);

  const lookupAfterQueue = OfflineSyncManager.lookupLocally("AUTH-1-VALID01");
  assert.strictEqual(lookupAfterQueue.auth_status, "PENDING_OFFLINE_SYNC");
  assert.strictEqual(lookupAfterQueue.pending_offline_movement, "EXIT");
  assert.strictEqual(lookupAfterQueue.student.current_status, "INSIDE");
  assert.strictEqual(lookupAfterQueue.is_exit_permitted, false);

  // 4. Failed sync preserves pending record, confirmed INSIDE status, and auth cache
  OfflineSyncManager.isSimulatedOffline = false;
  global.navigator.onLine = true;
  global.fetch = async () => ({
    ok: false,
    json: async () => ({ success: false, message: "Server unavailable" })
  });
  await OfflineSyncManager.syncPendingQueue();
  assert.strictEqual(OfflineSyncManager.getLocalQueue().length, 1, "Failed sync must preserve pending queue");
  assert.strictEqual(JSON.parse(localStorage.getItem("gate_students_cache"))[0].current_status, "INSIDE");
  const lookupAfterFailedSync = OfflineSyncManager.lookupLocally("AUTH-1-VALID01");
  assert.strictEqual(lookupAfterFailedSync.auth_status, "PENDING_OFFLINE_SYNC");
  assert.strictEqual(lookupAfterFailedSync.is_exit_permitted, false);

  // 5. Offline RE_ENTRY without auth_code works on OUTSIDE student and keeps confirmed OUTSIDE until sync
  const stu3Lookup = OfflineSyncManager.lookupLocally("22A91A1208");
  assert.strictEqual(stu3Lookup.found, true);
  assert.strictEqual(stu3Lookup.student.current_status, "OUTSIDE");
  OfflineSyncManager.isSimulatedOffline = true;
  scannerCtx.renderStudentCard(stu3Lookup);
  elements["check-identity-confirmed"].checked = true;
  elements["check-identity-confirmed"].trigger("change");
  await scannerCtx.submitGateMovement("RE_ENTRY");
  assert.ok(elements["student-verification-container"].innerHTML.includes("Recorded OUTSIDE Campus"));
  assert.ok(elements["student-verification-container"].innerHTML.includes("PENDING OFFLINE RE_ENTRY"));
  assert.strictEqual(JSON.parse(localStorage.getItem("gate_students_cache"))[2].current_status, "OUTSIDE");

  // 6. Mixed batch: synced_ids (student 1 EXIT + student 3 ENTRY), flagged_ids (student 2 EXIT), and errors (errored item)
  const existingQueue = OfflineSyncManager.getLocalQueue();
  const syncedExitId = existingQueue[0].local_id;
  const syncedEntryId = existingQueue[1].local_id;
  OfflineSyncManager.queueOfflineMovement({
    local_id: "LOC-FLAGGED-2",
    student_id: 2,
    roll_number: "22A91A0542",
    movement_type: "EXIT",
    auth_code: "AUTH-4-FLAGGED",
    timestamp: new Date().toISOString(),
    gate_name: "Main Campus Gate",
    identity_confirmed: true,
    is_emergency: false
  });
  OfflineSyncManager.queueOfflineMovement({
    local_id: "LOC-ERROR-99",
    student_id: 999,
    roll_number: "UNKNOWN",
    movement_type: "BAD_TYPE",
    auth_code: null,
    timestamp: new Date().toISOString(),
    gate_name: "Main Campus Gate",
    identity_confirmed: true,
    is_emergency: false
  });

  OfflineSyncManager.isSimulatedOffline = false;
  global.navigator.onLine = true;
  toasts.length = 0;
  alerts.length = 0;

  global.fetch = async () => ({
    ok: true,
    json: async () => ({
      success: true,
      message: "Mixed sync result",
      synced_count: 2,
      conflict_count: 1,
      duplicate_count: 0,
      synced_ids: [syncedExitId, syncedEntryId],
      flagged_ids: ["LOC-FLAGGED-2"],
      conflicts: [{ local_id: "LOC-FLAGGED-2", roll_number: "22A91A0542", reason: "Not yet valid" }],
      errors: ["Record 'LOC-ERROR-99' has invalid movement type 'BAD_TYPE'."]
    })
  });

  await OfflineSyncManager.syncPendingQueue();

  // Queue retains ONLY the errored record
  const remainingQueue = OfflineSyncManager.getLocalQueue();
  assert.strictEqual(remainingQueue.length, 1);
  assert.strictEqual(remainingQueue[0].local_id, "LOC-ERROR-99");

  // Confirmed student cache updated ONLY for synced_ids (student 1 -> OUTSIDE, student 3 -> INSIDE), NOT flagged student 2
  const updatedStudents = JSON.parse(localStorage.getItem("gate_students_cache"));
  assert.strictEqual(updatedStudents.find(s => s.id === 1).current_status, "OUTSIDE");
  assert.strictEqual(updatedStudents.find(s => s.id === 2).current_status, "INSIDE", "Flagged conflict must NOT update confirmed status");
  assert.strictEqual(updatedStudents.find(s => s.id === 3).current_status, "INSIDE");

  // Auth cache pruned ONLY for EXIT in synced_ids (AUTH-1-VALID01), NOT flagged AUTH-4-FLAGGED
  const cachedAfterSync = JSON.parse(localStorage.getItem("gate_authorizations_cache"));
  assert.strictEqual(
    cachedAfterSync.some(a => a.auth_code === "AUTH-1-VALID01"),
    false,
    "Synced EXIT authorization must be pruned from local cache"
  );
  assert.strictEqual(
    cachedAfterSync.some(a => a.auth_code === "AUTH-4-FLAGGED"),
    true,
    "Flagged conflict authorization must NOT be pruned from local cache"
  );

  // Both conflict AND error notifications displayed
  assert.strictEqual(alerts.length, 1, "Conflict alert must be displayed");
  assert.ok(toasts.some(t => t.type === "warning"), "Conflict warning toast must be displayed");
  assert.ok(toasts.some(t => t.type === "error" && t.msg.includes("BAD_TYPE")), "Error toast must be displayed alongside conflict");

  console.log("ALL OFFLINE AUTH SECURITY JS TESTS PASSED!");
}

runTests().catch(err => {
  console.error("Test failed:", err);
  process.exit(1);
});
