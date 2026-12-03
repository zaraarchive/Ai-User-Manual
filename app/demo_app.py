"""Built-in Demo Enterprise Web Application (with real Login Panel, Tabs, Modals, Tables & Forms)
for testing ManualForge Studio end-to-end.
"""

from __future__ import annotations

from fastapi import APIRouter, Cookie, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

demo_router = APIRouter(prefix="/demo-app", tags=["demo-target"])

DEMO_SESSION_TOKEN = "demo_auth_ok_2026"


def _is_auth(session: str | None) -> bool:
    return session == DEMO_SESSION_TOKEN


def _shell(title: str, active: str, content: str) -> str:
    nav_links = [
        ("dashboard", "/demo-app/dashboard", "Dashboard"),
        ("customers", "/demo-app/customers", "Customers"),
        ("invoices", "/demo-app/invoices/new", "Create Invoice"),
        ("inventory", "/demo-app/inventory", "Inventory"),
        ("reports", "/demo-app/reports", "Reports"),
        ("settings", "/demo-app/settings", "Settings"),
    ]
    nav_html = "".join(
        f'<a href="{href}" class="nav-link {"active" if key == active else ""}">{lbl}</a>'
        for key, href, lbl in nav_links
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<title>{title} — NexusERP Demo</title>
<style>
  * {{ box-sizing: border-box; font-family: 'Segoe UI', sans-serif; }}
  body {{ margin: 0; display: flex; min-height: 100vh; background: #f1f5f9; color: #0f172a; }}
  aside {{ width: 230px; background: #0f172a; color: #e2e8f0; padding: 20px 14px; display: flex; flex-direction: column; gap: 6px; }}
  aside .brand {{ font-size: 18px; font-weight: 800; color: #38bdf8; margin-bottom: 18px; padding: 0 8px; }}
  .nav-link {{ color: #cbd5e1; text-decoration: none; padding: 10px 12px; border-radius: 8px; font-weight: 500; }}
  .nav-link.active, .nav-link:hover {{ background: #1e293b; color: #fff; }}
  main {{ flex: 1; padding: 26px 32px; }}
  .topbar {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 22px; }}
  .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 20px; margin-bottom: 18px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin-bottom: 18px; }}
  .kpi {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px; }}
  .kpi .val {{ font-size: 24px; font-weight: 800; color: #1d4ed8; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
  th, td {{ border: 1px solid #e2e8f0; padding: 9px 12px; text-align: left; font-size: 13.5px; }}
  th {{ background: #f8fafc; }}
  .btn {{ padding: 8px 14px; border-radius: 6px; border: 1px solid #cbd5e1; background: #fff; cursor: pointer; font-weight: 600; text-decoration: none; color: #0f172a; display: inline-block; }}
  .btn.primary {{ background: #1d4ed8; color: #fff; border-color: #1d4ed8; }}
  .btn.danger {{ background: #fee2e2; color: #991b1b; border-color: #fecaca; }}
  input, select, textarea {{ width: 100%; padding: 8px 10px; border: 1px solid #cbd5e1; border-radius: 6px; margin-top: 4px; margin-bottom: 12px; }}
  label {{ font-weight: 600; font-size: 13px; display: block; }}
  .tabs {{ display: flex; gap: 8px; margin-bottom: 14px; }}
  .tab-btn {{ padding: 8px 14px; border-radius: 6px; border: 1px solid #cbd5e1; background: #fff; cursor: pointer; font-weight: 600; }}
  .tab-btn.active {{ background: #1d4ed8; color: #fff; border-color: #1d4ed8; }}
  .modal-backdrop {{ display: none; position: fixed; inset: 0; background: rgba(15,23,42,.5); align-items: center; justify-content: center; }}
  .modal-backdrop.show {{ display: flex; }}
  .modal-box {{ background: #fff; border-radius: 10px; padding: 22px; width: 420px; max-width: 92vw; }}
</style>
</head>
<body>
  <aside>
    <div class="brand">NexusERP Demo</div>
    <nav aria-label="Main Navigation">
      {nav_html}
      <button type="button" class="nav-link" aria-expanded="false" style="width:100%;text-align:left;background:transparent;border:none;cursor:pointer;" onclick="const m=document.getElementById('adminSub'); const open=m.style.display==='block'; m.style.display=open?'none':'block'; this.setAttribute('aria-expanded', String(!open));">Admin Panel &#9662;</button>
      <div id="adminSub" style="display:none;padding-left:12px;">
        <a href="/demo-app/admin/users" class="nav-link {"active" if active == "admin_users" else ""}">User &amp; Role Management</a>
      </div>
    </nav>
    <div style="margin-top:auto;">
      <a href="/demo-app/logout" class="nav-link">Logout</a>
    </div>
  </aside>
  <main>
    <div class="topbar">
      <div>
        <div class="breadcrumb" style="font-size:12px;color:#64748b;">Home / {title}</div>
        <h1 style="margin:4px 0 0;">{title}</h1>
      </div>
      <div>
        <span style="font-size:13px;color:#475569;">Signed in as <strong>admin</strong></span>
      </div>
    </div>
    {content}
  </main>
</body>
</html>"""


@demo_router.get("/login", response_class=HTMLResponse)
async def demo_login_page(error: str = ""):
    err_box = f'<div role="alert" style="background:#fee2e2;color:#991b1b;padding:10px;border-radius:6px;margin-bottom:12px;">{error}</div>' if error else ""
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"/><title>Sign In — NexusERP Demo</title>
<style>
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center; background:#0f172a; font-family:'Segoe UI',sans-serif; }}
  .login-card {{ background:#fff; padding:32px; border-radius:12px; width:390px; box-shadow:0 12px 30px rgba(0,0,0,.3); }}
  label {{ display:block; font-weight:600; font-size:13px; margin-bottom:4px; }}
  input {{ width:100%; padding:10px; border:1px solid #cbd5e1; border-radius:6px; margin-bottom:14px; box-sizing:border-box; }}
  button {{ width:100%; padding:11px; border:none; border-radius:6px; background:#1d4ed8; color:#fff; font-weight:700; cursor:pointer; }}
</style></head>
<body>
  <input type="text" placeholder="Search documentation..." style="position:fixed;top:12px;right:12px;width:180px;background:#1e293b;color:#fff;border:1px solid #334155;"/>
  <div class="login-card">
    <h1 style="margin:0 0 6px;">NexusERP Login</h1>
    <p style="margin:0 0 18px;color:#64748b;font-size:13px;">Demo credentials: <code>admin</code> / <code>admin123</code></p>
    {err_box}
    <form method="post" action="/demo-app/login">
      <label for="username">Username</label>
      <input id="username" name="username" type="text" placeholder="Enter username" required/>
      <label for="password">Password</label>
      <input id="password" name="password" type="password" placeholder="Enter password" required/>
      <button type="submit">Sign In</button>
    </form>
  </div>
</body></html>""")


@demo_router.post("/login")
async def demo_login_submit(username: str = Form(...), password: str = Form(...)):
    if username == "admin" and password == "admin123":
        resp = RedirectResponse("/demo-app/dashboard", status_code=303)
        resp.set_cookie("demo_session", DEMO_SESSION_TOKEN, httponly=True)
        return resp
    return RedirectResponse("/demo-app/login?error=Invalid+credentials", status_code=303)


@demo_router.get("/logout")
async def demo_logout():
    resp = RedirectResponse("/demo-app/login", status_code=303)
    resp.delete_cookie("demo_session")
    return resp


@demo_router.get("/", response_class=HTMLResponse)
async def demo_root(demo_session: str | None = Cookie(default=None)):
    if not _is_auth(demo_session):
        return RedirectResponse("/demo-app/login", status_code=303)
    return RedirectResponse("/demo-app/dashboard", status_code=303)


@demo_router.get("/dashboard", response_class=HTMLResponse)
async def demo_dashboard(demo_session: str | None = Cookie(default=None)):
    if not _is_auth(demo_session):
        return RedirectResponse("/demo-app/login", status_code=303)
    body = """
    <div class="kpis">
      <div class="kpi"><div>Total Revenue</div><div class="val">$48,920</div></div>
      <div class="kpi"><div>Active Customers</div><div class="val">1,284</div></div>
      <div class="kpi"><div>Pending Invoices</div><div class="val">19</div></div>
      <div class="kpi"><div>Low Stock Alerts</div><div class="val">4</div></div>
    </div>
    <div class="card">
      <h2>Recent Activity</h2>
      <table>
        <thead><tr><th>Date</th><th>Reference</th><th>Customer</th><th>Amount</th><th>Status</th></tr></thead>
        <tbody>
          <tr><td>2026-12-01</td><td>INV-1042</td><td>Dhaka Logistics Ltd</td><td>$2,400</td><td>Paid</td></tr>
          <tr><td>2026-11-30</td><td>INV-1041</td><td>Bengal Traders</td><td>$1,150</td><td>Pending</td></tr>
        </tbody>
      </table>
      <div style="margin-top:14px;">
        <a href="/demo-app/invoices/new" class="btn primary">Create New Invoice</a>
        <a href="/demo-app/reports" class="btn">View Full Reports</a>
        <a href="/demo-app/blank" style="margin-left:10px;font-size:11px;color:#64748b;">Blank Placeholder</a>
      </div>
    </div>
    """
    return HTMLResponse(_shell("Dashboard Overview", "dashboard", body))


@demo_router.get("/customers", response_class=HTMLResponse)
async def demo_customers(demo_session: str | None = Cookie(default=None)):
    if not _is_auth(demo_session):
        return RedirectResponse("/demo-app/login", status_code=303)
    body = """
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
        <input type="search" placeholder="Search customers by name or email..." style="max-width:340px;margin:0;"/>
        <div>
          <button type="button" class="btn primary" onclick="document.getElementById('addCustModal').classList.add('show')">Add Customer</button>
          <button type="button" class="btn">Export CSV</button>
        </div>
      </div>
      <table>
        <thead><tr><th>ID</th><th>Customer Name</th><th>Email</th><th>Phone</th><th>Tier</th></tr></thead>
        <tbody>
          <tr><td>C-01</td><td>Dhaka Logistics Ltd</td><td>billing@dhakalogistics.bd</td><td>+8801711000001</td><td>Enterprise</td></tr>
          <tr><td>C-02</td><td>Bengal Traders</td><td>accounts@bengaltraders.bd</td><td>+8801811000002</td><td>Standard</td></tr>
        </tbody>
      </table>
      <div class="pagination" style="margin-top:12px;display:flex;gap:8px;">
        <button class="btn">Previous</button><button class="btn">Next</button>
      </div>
    </div>
    <div id="addCustModal" class="modal-backdrop" role="dialog" aria-label="Add Customer Dialog">
      <div class="modal-box">
        <h3>Add New Customer</h3>
        <label for="cName">Company / Customer Name</label>
        <input id="cName" name="customer_name" type="text" placeholder="e.g. Padma Enterprise" required/>
        <label for="cEmail">Contact Email</label>
        <input id="cEmail" name="customer_email" type="email" placeholder="contact@company.com" required/>
        <label for="cTier">Account Tier</label>
        <select id="cTier" name="tier"><option>Standard</option><option>Enterprise</option></select>
        <div style="display:flex;gap:8px;justify-content:flex-end;">
          <button type="button" class="btn" onclick="document.getElementById('addCustModal').classList.remove('show')">Cancel</button>
          <button type="submit" class="btn primary" onclick="document.getElementById('addCustModal').classList.remove('show')">Save Customer</button>
        </div>
      </div>
    </div>
    """
    return HTMLResponse(_shell("Customers Directory", "customers", body))


@demo_router.get("/invoices/new", response_class=HTMLResponse)
async def demo_new_invoice(demo_session: str | None = Cookie(default=None)):
    if not _is_auth(demo_session):
        return RedirectResponse("/demo-app/login", status_code=303)
    body = """
    <div class="card">
      <h2>Create New Sales Invoice</h2>
      <form onsubmit="event.preventDefault();">
        <label for="invCustomer">Customer</label>
        <select id="invCustomer" name="customer" required>
          <option value="">Select customer...</option>
          <option>Dhaka Logistics Ltd</option>
          <option>Bengal Traders</option>
        </select>
        <label for="invDate">Invoice Date</label>
        <input id="invDate" name="invoice_date" type="date" required/>
        <label for="invAmount">Total Amount (USD)</label>
        <input id="invAmount" name="amount" type="number" min="1" placeholder="0.00" required/>
        <label for="invNotes">Billing Notes</label>
        <textarea id="invNotes" name="notes" placeholder="Optional delivery or payment terms"></textarea>
        <button type="submit" class="btn primary">Save Invoice</button>
        <button type="reset" class="btn danger">Reset Form</button>
      </form>
    </div>
    """
    return HTMLResponse(_shell("Create Invoice", "invoices", body))


@demo_router.get("/inventory", response_class=HTMLResponse)
async def demo_inventory(demo_session: str | None = Cookie(default=None)):
    if not _is_auth(demo_session):
        return RedirectResponse("/demo-app/login", status_code=303)
    body = """
    <div class="card">
      <div class="tabs" role="tablist">
        <button class="tab-btn active" role="tab" onclick="showTab('stock')">In Stock Items</button>
        <button class="tab-btn" role="tab" onclick="showTab('low')">Low Stock Alerts</button>
      </div>
      <div id="tab-stock">
        <table>
          <thead><tr><th>SKU</th><th>Product Name</th><th>Warehouse</th><th>Qty</th></tr></thead>
          <tbody>
            <tr><td>SKU-101</td><td>Thermal Receipt Printer</td><td>Dhaka Central</td><td>42</td></tr>
            <tr><td>SKU-102</td><td>Barcode Scanner Pro</td><td>Chattogram Hub</td><td>28</td></tr>
          </tbody>
        </table>
      </div>
      <div id="tab-low" style="display:none;">
        <div role="alert" style="background:#fef3c5;padding:10px;border-radius:6px;margin-bottom:10px;">4 items require immediate restocking!</div>
        <table>
          <thead><tr><th>SKU</th><th>Product Name</th><th>Remaining</th><th>Reorder Level</th></tr></thead>
          <tbody>
            <tr><td>SKU-209</td><td>POS Cash Drawer</td><td>3</td><td>15</td></tr>
          </tbody>
        </table>
      </div>
    </div>
    <script>
      function showTab(id) {
        document.getElementById('tab-stock').style.display = id === 'stock' ? '' : 'none';
        document.getElementById('tab-low').style.display = id === 'low' ? '' : 'none';
      }
    </script>
    """
    return HTMLResponse(_shell("Inventory Management", "inventory", body))


@demo_router.get("/reports", response_class=HTMLResponse)
async def demo_reports(demo_session: str | None = Cookie(default=None)):
    if not _is_auth(demo_session):
        return RedirectResponse("/demo-app/login", status_code=303)
    body = """
    <div class="card">
      <h2>Monthly Sales &amp; Tax Report</h2>
      <label for="repMonth">Select Reporting Period</label>
      <select id="repMonth" name="period"><option>December 2026</option><option>November 2026</option></select>
      <button type="button" class="btn primary">Generate Report</button>
      <button type="button" class="btn">Export PDF</button>
      <table>
        <thead><tr><th>Month</th><th>Gross Sales</th><th>Tax Collected</th><th>Net Revenue</th></tr></thead>
        <tbody><tr><td>November 2026</td><td>$52,400</td><td>$3,480</td><td>$48,920</td></tr></tbody>
      </table>
    </div>
    """
    return HTMLResponse(_shell("Reports & Analytics", "reports", body))


@demo_router.get("/settings", response_class=HTMLResponse)
async def demo_settings(demo_session: str | None = Cookie(default=None)):
    if not _is_auth(demo_session):
        return RedirectResponse("/demo-app/login", status_code=303)
    body = """
    <div class="card">
      <h2>System Configuration</h2>
      <form onsubmit="event.preventDefault();">
        <label for="orgName">Company Name</label>
        <input id="orgName" name="company_name" type="text" value="NexusERP Bangladesh Ltd" required/>
        <label for="currency">Default Currency</label>
        <select id="currency" name="currency"><option>BDT (৳)</option><option>USD ($)</option></select>
        <button type="submit" class="btn primary">Save Settings</button>
      </form>
    </div>
    """
    return HTMLResponse(_shell("System Settings", "settings", body))


@demo_router.get("/admin/users", response_class=HTMLResponse)
async def demo_admin_users(demo_session: str | None = Cookie(default=None)):
    if not _is_auth(demo_session):
        return RedirectResponse("/demo-app/login", status_code=303)
    body = """
    <div class="card">
      <h2>Admin Panel — User &amp; Role Management</h2>
      <table>
        <thead><tr><th>Username</th><th>Full Name</th><th>Role</th><th>Status</th></tr></thead>
        <tbody>
          <tr><td>admin</td><td>System Administrator</td><td>Super Admin</td><td>Active</td></tr>
          <tr><td>accountant</td><td>Rahim Uddin</td><td>Finance Manager</td><td>Active</td></tr>
        </tbody>
      </table>
      <div style="margin-top:14px;">
        <button type="button" class="btn primary">Add Admin User</button>
      </div>
    </div>
    """
    return HTMLResponse(_shell("Admin User Management", "admin_users", body))


@demo_router.get("/blank", response_class=HTMLResponse)
async def demo_blank_page():
    return HTMLResponse("<!DOCTYPE html><html><body style='background:#fff;'></body></html>")


@demo_router.get("/captcha-login", response_class=HTMLResponse)
async def demo_captcha_login():
    return HTMLResponse(
        "<!DOCTYPE html><html><body><form><input name='username' type='text'/>"
        "<input name='password' type='password'/><div class='g-recaptcha' data-sitekey='test'></div>"
        "<button type='submit'>Sign In</button></form></body></html>"
    )
