/**
 * Automated tests for OfflineSyncManager button states and queue lifecycle
 * Tests:
 * 1. Button disabled while offline
 * 2. Button enabled while online with pending movements
 * 3. Successful sync updates the pending count (and disables button when queue empty)
 * 4. Failed sync preserves the queue
 */

const assert = require("assert");
const path = require("path");

// Mock LocalStorage
class MockLocalStorage {
  constructor() {
    this.store = {};
  }
  getItem(key) {
    return this.store[key] || null;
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

// Mock DOM Element
class MockElement {
  constructor(id) {
    this.id = id;
    this.innerText = "";
    this.innerHTML = "";
    this.className = "";
    this.disabled = false;
    this.style = { display: "" };
  }
}

// Setup Global Environment
const elements = {
  "gate-status-pill": new MockElement("gate-status-pill"),
  "toggle-offline-btn": new MockElement("toggle-offline-btn"),
  "pending-sync-badge": new MockElement("pending-sync-badge"),
  "btn-sync-now": new MockElement("btn-sync-now")
};

global.document = {
  readyState: "complete",
  getElementById: (id) => elements[id] || null,
  addEventListener: () => { }
};

global.window = {
  addEventListener: () => { },
  location: { reload: () => { } }
};

global.navigator = {
  onLine: true
};

global.localStorage = new MockLocalStorage();
global.showToast = (msg, type) => { };
global.alert = (msg) => { };

// Load OfflineSyncManager
const { OfflineSyncManager } = require(path.join(__dirname, "../app/static/js/offline_sync.js"));

async function runTests() {
  console.log("Starting OfflineSyncManager Unit Tests...");

  // Test 1: Button disabled while offline
  console.log("Test 1: Button disabled while offline...");
  global.navigator.onLine = true;
  OfflineSyncManager.isSimulatedOffline = false;
  localStorage.setItem("pending_offline_sync", JSON.stringify([
    { local_id: "LOC-TEST-1", student_id: 1, roll_number: "22A91A0501", movement_type: "EXIT" }
  ]));

  // Switch to offline mode
  OfflineSyncManager.toggleOfflineMode();
  assert.strictEqual(OfflineSyncManager.isOffline(), true, "Should be offline after toggle");
  assert.strictEqual(elements["btn-sync-now"].disabled, true, "Sync button MUST be disabled while offline");
  assert.strictEqual(elements["pending-sync-badge"].innerText, "1 Pending Sync", "Badge must show 1 Pending Sync");
  console.log("  [PASS] Button is disabled while offline with pending movement.");

  // Test 2: Button enabled while online with pending movements
  console.log("Test 2: Button enabled while online with pending movements...");
  // Switch back to online mode
  OfflineSyncManager.toggleOfflineMode();
  assert.strictEqual(OfflineSyncManager.isOffline(), false, "Should be online after toggle");
  assert.strictEqual(elements["btn-sync-now"].disabled, false, "Sync button MUST be enabled while online with pending movements");
  assert.strictEqual(elements["pending-sync-badge"].innerText, "1 Pending Sync", "Badge must show 1 Pending Sync");
  console.log("  [PASS] Button is enabled while online with pending movements.");

  // Test 3: Successful sync updates the pending count & disables button
  console.log("Test 3: Successful sync updates pending count...");
  global.fetch = async (url, options) => {
    return {
      ok: true,
      json: async () => ({
        success: true,
        message: "Successfully synchronized 1 gate movements.",
        synced_count: 1,
        duplicate_count: 0,
        conflict_count: 0,
        synced_ids: ["LOC-TEST-1"],
        flagged_ids: [],
        errors: []
      })
    };
  };

  await OfflineSyncManager.syncPendingQueue();
  const queueAfterSuccess = JSON.parse(localStorage.getItem("pending_offline_sync") || "[]");
  assert.strictEqual(queueAfterSuccess.length, 0, "Queue should be empty after successful sync");
  assert.strictEqual(elements["pending-sync-badge"].innerText, "0 Pending Sync", "Badge must accurately show 0 Pending Sync");
  assert.strictEqual(elements["btn-sync-now"].disabled, true, "Button MUST be disabled when queue is empty");
  console.log("  [PASS] Successful sync updates pending count to 0 and disables button.");

  // Test 4: Failed sync preserves the queue
  console.log("Test 4: Failed sync preserves the queue...");
  // Add a record to queue
  localStorage.setItem("pending_offline_sync", JSON.stringify([
    { local_id: "LOC-TEST-2", student_id: 2, roll_number: "22A91A0502", movement_type: "EXIT" }
  ]));
  OfflineSyncManager.updateQueueCountBadge();
  assert.strictEqual(elements["btn-sync-now"].disabled, false, "Button should be enabled online with record");

  // Simulate network/server failure during sync
  global.fetch = async () => {
    throw new Error("Simulated network timeout/failure");
  };

  await OfflineSyncManager.syncPendingQueue();
  const queueAfterFailure = JSON.parse(localStorage.getItem("pending_offline_sync") || "[]");
  assert.strictEqual(queueAfterFailure.length, 1, "Queue MUST preserve records on sync failure");
  assert.strictEqual(queueAfterFailure[0].local_id, "LOC-TEST-2", "Original record must remain intact");
  assert.strictEqual(elements["pending-sync-badge"].innerText, "1 Pending Sync", "Badge must retain pending count");
  assert.strictEqual(elements["btn-sync-now"].disabled, false, "Button remains enabled online so user can retry");
  console.log("  [PASS] Failed sync preserves queue and pending count without data loss.");

  // Test 5: Server rejection response preserves failed records
  console.log("Test 5: Server rejection response preserves failed records...");
  global.fetch = async () => {
    return {
      ok: false,
      json: async () => ({
        success: false,
        message: "Internal server error"
      })
    };
  };

  await OfflineSyncManager.syncPendingQueue();
  const queueAfterServerRejection = JSON.parse(localStorage.getItem("pending_offline_sync") || "[]");
  assert.strictEqual(queueAfterServerRejection.length, 1, "Queue must be preserved on server rejection");
  console.log("  [PASS] Server rejection response preserves records in queue.");

  console.log("\nALL OFFLINESYNCMANAGER TESTS PASSED SUCCESSFULLY!");
}

runTests().catch(err => {
  console.error("Test failed:", err);
  process.exit(1);
});
