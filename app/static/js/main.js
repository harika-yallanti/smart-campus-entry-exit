/**
 * Smart College Entry & Exit Management System - Master JS
 * Theme Management, Sidebar, Notifications Dropdown, Modals, & Toasts
 */

function getStoredTheme() {
  return localStorage.getItem("campus_theme");
}

function getSystemTheme() {
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("campus_theme", theme);
}

function toggleTheme() {
  const current = document.documentElement.getAttribute("data-theme") || getSystemTheme();
  const next = current === "dark" ? "light" : "dark";
  applyTheme(next);
  showToast(`Switched to ${next === "dark" ? "Dark" : "Light"} theme`, "info");
}

// Listen for OS theme changes if user has no stored preference
if (window.matchMedia) {
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", e => {
    if (!getStoredTheme()) {
      applyTheme(e.matches ? "dark" : "light");
    }
  });
}

function toggleSidebar() {
  const sidebar = document.getElementById("portal-sidebar");
  if (!sidebar) return;

  if (window.innerWidth <= 900) {
    sidebar.classList.toggle("show-mobile");
  } else {
    sidebar.classList.toggle("collapsed");
    localStorage.setItem("sidebar_collapsed", sidebar.classList.contains("collapsed") ? "true" : "false");
  }
}

// Restore sidebar collapsed preference on desktop
document.addEventListener("DOMContentLoaded", () => {
  const sidebar = document.getElementById("portal-sidebar");
  if (sidebar && window.innerWidth > 900) {
    if (localStorage.getItem("sidebar_collapsed") === "true") {
      sidebar.classList.add("collapsed");
    }
  }
});

function toggleNotificationsDropdown(event) {
  if (event) event.stopPropagation();
  const dropdown = document.getElementById("notif-dropdown");
  const userDropdown = document.getElementById("user-menu-dropdown");

  if (userDropdown) userDropdown.classList.remove("show");

  if (dropdown) {
    const isShowing = dropdown.classList.toggle("show");
    if (isShowing) {
      loadNotifications();
    }
  }
}

async function loadNotifications() {
  const listEl = document.getElementById("notif-list-container");
  const badgeEl = document.getElementById("notif-badge-count");
  if (!listEl) return;

  try {
    const res = await fetch("/api/notifications");
    if (!res.ok) return;
    const data = await res.json();

    if (badgeEl) {
      badgeEl.innerText = data.unread_count;
      badgeEl.style.display = data.unread_count > 0 ? "flex" : "none";
    }

    if (!data.notifications || data.notifications.length === 0) {
      listEl.innerHTML = `
        <div style="padding: 1.5rem; text-align: center; color: var(--text-muted); font-size: 0.8rem;">
          <div>🔔</div>
          <div style="margin-top: 0.35rem;">No new notifications</div>
        </div>
      `;
      return;
    }

    listEl.innerHTML = data.notifications.map(n => `
      <div class="notif-item ${!n.is_read ? 'unread' : ''}">
        <div class="notif-item-title">${escapeHtml(n.title)}</div>
        <div class="notif-item-msg">${escapeHtml(n.message)}</div>
        <div class="notif-item-time">${n.created_at}</div>
      </div>
    `).join("");
  } catch (err) {
    console.warn("Failed to load notifications:", err);
  }
}

async function markAllNotificationsRead(event) {
  if (event) event.stopPropagation();
  try {
    await fetch("/api/notifications/mark-read", { method: "POST" });
    const badgeEl = document.getElementById("notif-badge-count");
    if (badgeEl) badgeEl.style.display = "none";
    loadNotifications();
    showToast("Notifications marked as read", "info");
  } catch (err) {
    console.error(err);
  }
}

function toggleUserMenu(event) {
  if (event) event.stopPropagation();
  const dropdown = document.getElementById("user-menu-dropdown");
  const notifDropdown = document.getElementById("notif-dropdown");

  if (notifDropdown) notifDropdown.classList.remove("show");

  if (dropdown) {
    dropdown.classList.toggle("show");
  }
}

// Close dropdowns on outside click
document.addEventListener("click", (event) => {
  const notifDropdown = document.getElementById("notif-dropdown");
  const userDropdown = document.getElementById("user-menu-dropdown");
  const sidebar = document.getElementById("portal-sidebar");

  if (notifDropdown && !event.target.closest(".notif-bell-wrapper")) {
    notifDropdown.classList.remove("show");
  }

  if (userDropdown && !event.target.closest(".user-menu-wrapper")) {
    userDropdown.classList.remove("show");
  }

  if (sidebar && window.innerWidth <= 900 && !event.target.closest(".sidebar") && !event.target.closest(".btn-sidebar-toggle")) {
    sidebar.classList.remove("show-mobile");
  }
});

function showToast(message, type = "info") {
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    document.body.appendChild(container);
  }

  const toast = document.createElement("div");
  toast.className = `toast ${type}`;

  const icon = type === "success" ? "✓" : type === "error" ? "⚠" : "ℹ";
  toast.innerHTML = `<span>${icon}</span> <span>${escapeHtml(message)}</span>`;

  container.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateY(20px)";
    toast.style.transition = "all 0.25s ease";
    setTimeout(() => toast.remove(), 250);
  }, 4000);
}

function openModal(modalId) {
  const modal = document.getElementById(modalId);
  if (modal) {
    modal.classList.add("active");
    // Auto focus first input if present
    const firstInput = modal.querySelector("input, select, textarea");
    if (firstInput) setTimeout(() => firstInput.focus(), 150);
  }
}

function closeModal(modalId) {
  const modal = document.getElementById(modalId);
  if (modal) {
    modal.classList.remove("active");
  }
}

document.addEventListener("click", function(event) {
  if (event.target.classList.contains("modal-overlay")) {
    event.target.classList.remove("active");
  }
});

// Dismiss reminder banner
function dismissReminder() {
  const banner = document.getElementById("closing-reminder-banner");
  if (banner) {
    banner.style.display = "none";
  }
}

// Live Portal Clock
function updateLiveClock() {
  const clockEl = document.getElementById("live-portal-clock");
  if (clockEl) {
    const now = new Date();
    clockEl.innerText = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }
}
setInterval(updateLiveClock, 1000);
document.addEventListener("DOMContentLoaded", updateLiveClock);

// Helper for escaping strings
function escapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}
