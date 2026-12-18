/**
 * Offline Synchronization & Local Cache Manager for Security Gate Checkpoint
 */

const OfflineSyncManager = {
  isSimulatedOffline: false,

  init() {
    this.updateStatusIndicator();
    this.updateQueueCountBadge();

    // Auto-fetch fresh cache on initial load if online
    if (navigator.onLine && !this.isSimulatedOffline) {
      this.refreshGateCache();
    }

    window.addEventListener("online", () => this.handleNetworkChange());
    window.addEventListener("offline", () => this.handleNetworkChange());
  },

  isOffline() {
    return this.isSimulatedOffline || !navigator.onLine;
  },

  toggleOfflineMode() {
    this.isSimulatedOffline = !this.isSimulatedOffline;
    this.updateStatusIndicator();
    this.updateQueueCountBadge();
    showToast(
      this.isSimulatedOffline ? "Simulated Offline Mode ACTIVATED. Verifying against local store." : "Online Mode RESTORED.",
      this.isSimulatedOffline ? "warning" : "success"
    );
  },

  handleNetworkChange() {
    this.updateStatusIndicator();
    this.updateQueueCountBadge();
    if (!this.isOffline()) {
      showToast("Network restored. Synchronizing pending gate movements...", "info");
      this.syncPendingQueue();
    }
  },

  updateStatusIndicator() {
    const statusPill = document.getElementById("gate-status-pill");
    const toggleBtn = document.getElementById("toggle-offline-btn");
    if (!statusPill) return;

    if (this.isOffline()) {
      statusPill.className = "gate-status-pill gate-status-offline";
      statusPill.innerHTML = "<span>●</span> <span>OFFLINE MODE (Local Cache)</span>";
      if (toggleBtn) toggleBtn.innerText = "Switch to Online";
    } else {
      statusPill.className = "gate-status-pill gate-status-online";
      statusPill.innerHTML = "<span>●</span> <span>ONLINE (Central DB Connected)</span>";
      if (toggleBtn) toggleBtn.innerText = "Simulate Offline";
    }
    this.updateQueueCountBadge();
  },

  async refreshGateCache() {
    try {
      const res = await fetch("/gate/api/sync-cache");
      const data = await res.json();
      if (data.success) {
        localStorage.setItem("gate_authorizations_cache", JSON.stringify(data.active_authorizations || []));
        localStorage.setItem("gate_students_cache", JSON.stringify(data.student_directory || []));
        localStorage.setItem("gate_cache_synced_at", data.synced_at);
        console.log("Gate offline cache updated:", data.active_authorizations.length, "passes");
      }
    } catch (err) {
      console.warn("Could not refresh gate cache:", err);
    }
  },

  getLocalQueue() {
    try {
      return JSON.parse(localStorage.getItem("pending_offline_sync") || "[]");
    } catch {
      return [];
    }
  },

  setLocalQueue(queue) {
    localStorage.setItem("pending_offline_sync", JSON.stringify(queue));
    this.updateQueueCountBadge();
  },

  updateQueueCountBadge() {
    const queue = this.getLocalQueue();
    const badge = document.getElementById("pending-sync-badge");
    const syncBtn = document.getElementById("btn-sync-now");
    if (badge) {
      badge.innerText = `${queue.length} Pending Sync`;
      if (queue.length > 0) {
        badge.className = "badge badge-emergency";
      } else {
        badge.className = "badge badge-used";
      }
      badge.style.display = "inline-flex";
    }
    if (syncBtn) {
      syncBtn.disabled = queue.length === 0 || this.isOffline();
    }
  },

  parseUtcDate(value) {
    if (!value) return new Date(NaN);
    if (value instanceof Date) return value;
    const str = String(value).trim();
    const hasTz = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(str);
    return new Date(hasTz ? str : `${str}Z`);
  },

  getPendingOfflineMovement(studentId, rollNumber) {
    const queue = this.getLocalQueue();
    const normRoll = rollNumber ? String(rollNumber).trim().toUpperCase() : "";
    for (let i = queue.length - 1; i >= 0; i--) {
      const item = queue[i];
      if (!item) continue;
      const matchesId = studentId !== undefined && studentId !== null && item.student_id === studentId;
      const matchesRoll = normRoll && item.roll_number && String(item.roll_number).trim().toUpperCase() === normRoll;
      if (matchesId || matchesRoll) {
        return item.movement_type || null;
      }
    }
    return null;
  },

  isAuthQueuedOffline(authCode) {
    if (!authCode) return false;
    const target = String(authCode).trim().toUpperCase();
    if (!target) return false;
    const queue = this.getLocalQueue();
    return queue.some(item =>
      item &&
      item.movement_type === "EXIT" &&
      !item.is_emergency &&
      item.auth_code &&
      String(item.auth_code).trim().toUpperCase() === target
    );
  },

  queueOfflineMovement(record) {
    if (record && record.movement_type === "EXIT" && !record.is_emergency && record.auth_code) {
      if (this.isAuthQueuedOffline(record.auth_code)) {
        showToast(
          `Duplicate offline EXIT blocked: Authorization ${record.auth_code} is already queued for sync.`,
          "error"
        );
        return false;
      }
    }
    const queue = this.getLocalQueue();
    queue.push(record);
    this.setLocalQueue(queue);
    showToast(`Movement recorded in OFFLINE QUEUE (ID: ${record.local_id}). Will sync when connected.`, "warning");
    return true;
  },

  async syncPendingQueue() {
    const queue = this.getLocalQueue();
    if (queue.length === 0) {
      showToast("Offline queue is empty. No records to synchronize.", "info");
      this.updateQueueCountBadge();
      return;
    }

    if (this.isOffline()) {
      showToast("Cannot sync while in offline mode. Restore connection first.", "warning");
      this.updateQueueCountBadge();
      return;
    }

    const syncBtn = document.getElementById("btn-sync-now");
    if (syncBtn) {
      syncBtn.disabled = true;
      syncBtn.innerText = "🔄 Syncing...";
    }

    const batchId = "BATCH-" + Date.now();
    try {
      const res = await fetch("/gate/api/sync-offline-records", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ batch_id: batchId, records: queue })
      });
      const data = await res.json();
      if (res.ok && data.success) {
        // Collect confirmed synced IDs vs all terminally processed IDs (synced + flagged)
        const syncedIdSet = new Set(data.synced_ids || []);
        const processedSet = new Set([
          ...(data.synced_ids || []),
          ...(data.flagged_ids || [])
        ]);

        // Update confirmed student status in local cache ONLY for synced_ids (never flagged_ids or errors)
        const syncedItems = queue.filter(item => item && syncedIdSet.has(item.local_id));
        if (syncedItems.length > 0) {
          const cachedStudents = JSON.parse(localStorage.getItem("gate_students_cache") || "[]");
          if (cachedStudents.length > 0) {
            for (const item of syncedItems) {
              const normRoll = item.roll_number ? String(item.roll_number).trim().toUpperCase() : "";
              const targetStu = cachedStudents.find(
                s => s.id === item.student_id || (normRoll && s.roll_number && s.roll_number.toUpperCase() === normRoll)
              );
              if (targetStu) {
                targetStu.current_status = (item.movement_type === "EXIT") ? "OUTSIDE" : "INSIDE";
              }
            }
            localStorage.setItem("gate_students_cache", JSON.stringify(cachedStudents));
          }
        }

        // Prune authorization cache entries ONLY for EXIT records in synced_ids
        const syncedAuthCodes = new Set(
          syncedItems
            .filter(item => item.movement_type === "EXIT" && item.auth_code)
            .map(item => String(item.auth_code).trim().toUpperCase())
        );
        if (syncedAuthCodes.size > 0) {
          const cachedAuths = JSON.parse(localStorage.getItem("gate_authorizations_cache") || "[]");
          const remainingAuths = cachedAuths.filter(
            a => !a.auth_code || !syncedAuthCodes.has(String(a.auth_code).trim().toUpperCase())
          );
          localStorage.setItem("gate_authorizations_cache", JSON.stringify(remainingAuths));
        }

        // Remove terminally processed records (synced_ids ∪ flagged_ids); preserve errored records
        if (processedSet.size > 0) {
          const remaining = queue.filter(item => !processedSet.has(item.local_id));
          this.setLocalQueue(remaining);
        } else if ((data.synced_count > 0 || data.duplicate_count > 0) && (!data.errors || data.errors.length === 0)) {
          this.setLocalQueue([]);
        }

        // Display both conflict and error notifications independently when present
        const hasConflicts = Boolean(data.conflicts && data.conflicts.length > 0);
        const hasErrors = Boolean(data.errors && data.errors.length > 0);

        if (hasConflicts) {
          localStorage.setItem("recent_offline_conflicts", JSON.stringify(data.conflicts));
          showToast(`Synced: ${data.synced_count} normal. NOTICE: ${data.conflict_count} movement(s) flagged for review!`, "warning");
          alert(
            "⚠️ ATTENTION - OFFLINE AUTHORIZATION CONFLICTS DETECTED:\n\n" +
            data.conflicts.map(c => `• Roll ${c.roll_number}: ${c.reason}`).join("\n\n") +
            "\n\nThese movements have been recorded on the server but flagged for Administrative / HOD Review."
          );
        }
        if (hasErrors) {
          showToast(`Sync error (${data.errors.length}): ${data.errors[0]}`, "error");
        }
        if (!hasConflicts && !hasErrors) {
          showToast(data.message, "success");
        }

        // Refresh live movement list when at least one record was processed on server
        if (processedSet.size > 0 || (!hasErrors && (data.synced_count > 0 || data.duplicate_count > 0))) {
          setTimeout(() => window.location.reload(), 1500);
        }
      } else {
        showToast(data.message || "Failed to synchronize offline queue.", "error");
        this.updateQueueCountBadge();
      }
    } catch (err) {
      console.error("Sync error:", err);
      showToast("Network error during synchronization. Records preserved in queue.", "error");
      this.updateQueueCountBadge();
    } finally {
      if (syncBtn) {
        syncBtn.innerText = "🔄 Sync Offline Queue";
      }
      this.updateQueueCountBadge();
    }
  },

  // Offline student and authorization lookup
  lookupLocally(query) {
    const students = JSON.parse(localStorage.getItem("gate_students_cache") || "[]");
    const authorizations = JSON.parse(localStorage.getItem("gate_authorizations_cache") || "[]");

    const trimmedQ = query.trim();
    const cleanQ = trimmedQ.toUpperCase();
    const now = new Date();

    let lookupType = "STUDENT";
    let scannedAuthCode = null;
    let student = null;
    let auth = null;

    // 1. Check if the scanned code matches a cached Out-Pass Authorization QR
    const matchedAuth = authorizations.find(
      a => a.auth_code && a.auth_code.toUpperCase() === cleanQ
    );

    if (matchedAuth) {
      student = students.find(
        s => s.id === matchedAuth.student_id ||
          (matchedAuth.roll_number && s.roll_number.toUpperCase() === matchedAuth.roll_number.toUpperCase())
      );
      if (!student) {
        return {
          found: false,
          auth_status: "INVALID",
          message: "Authorization code found in offline cache, but student record is missing."
        };
      }
      lookupType = "AUTHORIZATION";
      scannedAuthCode = matchedAuth.auth_code;
      auth = matchedAuth;
    } else {
      // 2. Fall back to permanent Student QR, roll number, or name
      student = students.find(s =>
        s.roll_number.toUpperCase() === cleanQ ||
        s.qr_token === trimmedQ ||
        (s.name && s.name.toUpperCase().includes(cleanQ))
      );

      if (!student) {
        if (cleanQ.startsWith("AUTH-")) {
          return {
            found: false,
            auth_status: "INVALID",
            message: `Invalid Out-Pass authorization code '${trimmedQ}' in offline local cache.`
          };
        }
        return { found: false, message: "Student not found in offline local directory." };
      }

      const studentAuths = authorizations.filter(
        a => a.student_id === student.id ||
          (a.roll_number && a.roll_number.toUpperCase() === student.roll_number.toUpperCase())
      );
      auth = studentAuths.find(a => {
        const vf = this.parseUtcDate(a.valid_from);
        const vu = this.parseUtcDate(a.valid_until);
        return !this.isAuthQueuedOffline(a.auth_code) && now >= vf && now <= vu;
      }) || studentAuths.find(a => {
        const vf = this.parseUtcDate(a.valid_from);
        const vu = this.parseUtcDate(a.valid_until);
        return now >= vf && now <= vu;
      }) || studentAuths[0] || null;
    }

    let authDetails = null;
    let isPermitted = false;
    let authStatus = "NO_OUTPASS";
    let authMessage = "No active out-pass found in synchronized local cache.";

    if (auth) {
      const validFrom = this.parseUtcDate(auth.valid_from);
      const validUntil = this.parseUtcDate(auth.valid_until);
      const isQueued = this.isAuthQueuedOffline(auth.auth_code);

      authDetails = {
        auth_code: auth.auth_code,
        outpass_number: "CACHED-PASS",
        reason_category: auth.reason,
        reason_details: "Verified against synchronized gate local records.",
        valid_from: validFrom.toLocaleString(),
        valid_until: validUntil.toLocaleString(),
        is_used: isQueued,
        expected_return: "N/A"
      };

      if (isQueued) {
        authStatus = "PENDING_OFFLINE_SYNC";
        authMessage = `Out-Pass authorization ${auth.auth_code} is already queued for offline EXIT sync.`;
      } else if (now > validUntil) {
        authStatus = "EXPIRED";
        authMessage = "Out-pass expired based on local cache timestamp.";
      } else if (now < validFrom) {
        authStatus = "NOT_YET_VALID";
        authMessage = `Out-pass authorization ${auth.auth_code} is not valid until ${validFrom.toLocaleString()}.`;
      } else {
        authStatus = "APPROVED_VALID";
        authMessage = "APPROVED (Offline Local Verification) — Exit Permitted.";
        isPermitted = true;
      }
    }

    return {
      found: true,
      lookup_type: lookupType,
      scanned_auth_code: scannedAuthCode,
      pending_offline_movement: this.getPendingOfflineMovement(student.id, student.roll_number),
      student: {
        id: student.id,
        name: student.name,
        roll_number: student.roll_number,
        department: student.department,
        dept_code: student.department,
        class_name: "Enrolled",
        year: "3rd Year",
        photo_url: `/static/uploads/avatars/${student.roll_number}.png`,
        current_status: student.current_status,
        latest_movement: null
      },
      authorization: authDetails,
      auth_status: authStatus,
      auth_message: authMessage,
      is_exit_permitted: isPermitted
    };
  }
};

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => OfflineSyncManager.init());
  } else {
    OfflineSyncManager.init();
  }
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { OfflineSyncManager };
}
