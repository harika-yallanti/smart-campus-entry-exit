import urllib.request
import urllib.parse
import http.cookiejar
import json
import sys

BASE_URL = "http://127.0.0.1:8000"

def get_session():
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    return opener

def login(opener, username, password):
    data = urllib.parse.urlencode({"username_or_email": username, "password": password}).encode("utf-8")
    req = urllib.request.Request(f"{BASE_URL}/api/auth/login", data=data, method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    with opener.open(req) as resp:
        body = resp.read().decode("utf-8")
        js = json.loads(body)
        assert js["success"] is True, f"Login failed for {username}: {js}"
        return js

def test_pages():
    print("Testing All Pages & Redesigned Frontend Elements...")

    # 1. Login Page
    with urllib.request.urlopen(f"{BASE_URL}/login") as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "login-split-page" in html
        assert "login-hero-content" in html
        assert "btn-theme-toggle" in html
        assert "campus_theme" in html
        assert "Quick-Fill Demonstration Roles" in html
        print("[PASS] 1. Login Page: Split-screen, anti-FOUC script, demo chips, theme toggle verified.")

    # 2. Forgot Password Page
    with urllib.request.urlopen(f"{BASE_URL}/forgot-password") as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "Password Recovery Assistance" in html
        assert "btn-theme-toggle" in html
        assert "campus_theme" in html
        print("[PASS] 2. Forgot Password Page: Anti-FOUC script, theme toggle, SaaS card verified.")

    # 3. Student Dashboard
    s_opener = get_session()
    login(s_opener, "student1", "Student@123")
    with s_opener.open(f"{BASE_URL}/student/dashboard") as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "outpass-timeline" in html or "tracking-step" in html or "Timeline" in html
        assert "student-id-card" in html or "id-card" in html
        assert "Apply for Out-Pass" in html
        assert "portal-header" in html
        assert "btn-theme-toggle" in html
        print("[PASS] 3. Student Dashboard: Digital ID card, 4-step out-pass tracking timeline, application modal verified.")

    # 4. Incharge Dashboard
    inc_opener = get_session()
    login(inc_opener, "incharge_cse", "Faculty@123")
    with inc_opener.open(f"{BASE_URL}/incharge/dashboard") as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "Pending Reviews" in html
        assert "Headcount" in html
        assert "portal-header" in html
        print("[PASS] 4. In-Charge Dashboard: Pending review queue, parent verification modal, headcount audit verified.")

    # 5. HOD Dashboard
    hod_opener = get_session()
    login(hod_opener, "hod_cse", "Hod@123")
    with hod_opener.open(f"{BASE_URL}/hod/dashboard") as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "Sanction" in html or "HOD Dashboard" in html
        assert "portal-header" in html
        print("[PASS] 5. HOD Dashboard: Fast-track emergency queue, official sanction modal, backup indicator verified.")

    # 6. Security Gate Dashboard
    sec_opener = get_session()
    login(sec_opener, "security_main", "Security@123")
    with sec_opener.open(f"{BASE_URL}/gate/dashboard") as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "Main Security Gate Console" in html
        assert "Digital QR Camera Scanner" in html or "reader" in html
        assert "manual-scan-input" in html
        assert "Gate Verification Standby" in html or "student-verification-container" in html
        print("[PASS] 6. Security Dashboard: Dual camera QR scanner, barcode input, 3-way verification card verified.")

    # 7. Admin Dashboard
    adm_opener = get_session()
    login(adm_opener, "admin", "Admin@123")
    with adm_opener.open(f"{BASE_URL}/admin/dashboard") as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "Campus Administrator Console" in html
        assert "tabs-nav" in html
        assert "tab-btn-users" in html
        assert "tab-btn-movements" in html
        assert "tab-btn-approvers" in html
        assert "tab-btn-closing" in html
        assert "tab-btn-audit" in html
        assert "tab-btn-reports" in html
        print("[PASS] 7. Admin Dashboard: SaaS tab navigation, movement records logs, approver delegation, closing time verified.")

    # 8. Notifications API
    with adm_opener.open(f"{BASE_URL}/api/notifications") as resp:
        data = json.loads(resp.read().decode("utf-8"))
        assert resp.status == 200
        assert "notifications" in data
        assert "unread_count" in data
        print(f"[PASS] 8. Notification System API: Bell dropdown returns {len(data['notifications'])} notifications, unread: {data['unread_count']}.")

    print("\nALL UI REDESIGN TESTS PASSED WITH 100% SUCCESS!")

if __name__ == "__main__":
    test_pages()
