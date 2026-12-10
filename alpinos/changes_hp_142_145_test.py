"""Changes(HP) #142-#145 (Sales Order + Accounts + Buyer master list, 10 Dec 2026).

#142 a Raven shortcut above the avatar in the far-left bar, for Raven users only;
#143 a non-administrator lands on Home after login, and /desk opens Home for them;
#144 the Sales Order view shows the order's Quotation ID as a link (new tab);
#145 Create Sales Order on a Quotation that already has its order names that order, as a link.
The browser side (#142, the /desk redirect, #144's row) is checked with a real browser.
TEST sites only; everything is rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.changes_hp_142_145_test.run
"""

import os

import frappe

from alpinos import desk_home as D
from alpinos.offline_sales import so_handoff as H
from alpinos.offline_sales import so_handoff_test as T

R = []
APP = os.path.dirname(os.path.abspath(__file__))


def check(label, fn):
	try:
		fn()
		R.append(("PASS", label, ""))
	except AssertionError as e:
		R.append(("FAIL", label, str(e)))
	except Exception as e:
		import traceback

		R.append(("ERR ", label, f"{type(e).__name__}: {e} @ {traceback.format_exc().splitlines()[-3].strip()}"))
	finally:
		frappe.set_user("Administrator")
		frappe.local.flags.home_page = None


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	try:
		_run()
	finally:
		frappe.db.commit = real_commit
		frappe.db.rollback()
		frappe.clear_cache()
		frappe.local.flags.home_page = None
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)} {detail}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")


def _read(rel):
	with open(os.path.join(APP, rel)) as f:
		return f.read()


def _login(user):
	frappe.local.flags.home_page = None
	D.on_login(frappe._dict(user=user))
	return frappe.local.flags.home_page


def _run():
	F = T.F
	F.src = T._source()
	employee = T._person("emp", "Employee")
	manager = T._person("sm", "Sales Manager", "Employee")
	admin = T._person("sysm", "System Manager", "Employee")
	website = T._person("web", "Customer")
	frappe.db.set_value("User", website, "user_type", "Website User", update_modified=False)
	frappe.clear_cache()

	# ---------------------------------------------------------------- #143
	def _landing():
		_assert(_login(employee) == D.HOME_ROUTE, f"employee lands on {_login(employee)!r}")
		_assert(_login(manager) == D.HOME_ROUTE, "a Sales Manager is not an administrator")

	check("#143 an employee (no System Manager) lands on Home after login", _landing)

	def _admins_keep_desk():
		_assert(_login(admin) is None, "a System Manager was sent to Home")
		_assert(_login("Administrator") is None, "Administrator was sent to Home")
		_assert(_login(website) is None, "a website user was given the desk Home")

	check("#143 Administrator, System Managers and website users keep their landing page", _admins_keep_desk)

	def _home_page_used():
		from frappe.website.utils import get_home_page

		frappe.set_user(employee)
		_login(employee)
		_assert(get_home_page() == "/desk/home", get_home_page())

	check("#143 the login response's home_page is /desk/home for that employee", _home_page_used)

	def _desk_redirect_script():
		js = _read("public/js/desk_home.js")
		hooks = _read("hooks.py")
		_assert('_asset("js/desk_home.js")' in hooks, "desk_home.js is not included on the desk")
		_assert('on_login = ["alpinos.desk_home.on_login"]' in hooks, "the login hook is not registered")
		_assert('route[0] === "desktop"' in js and "System Manager" in js and "replace_route" in js, "redirect rule changed")

	check("#143 /desk and /desk/desktop open Home for non-administrators (desk script wired)", _desk_redirect_script)

	# ---------------------------------------------------------------- #142
	def _raven_shortcut():
		from raven.permissions import check_app_permission

		hooks = _read("hooks.py")
		_assert('_asset("js/raven_dock.js")' in hooks, "raven_dock.js is not included on the desk")
		js = _read("public/js/raven_dock.js")
		_assert('app.app_name === "raven"' in js and 'target="_blank"' in js and ".dock-user" in js, "shortcut rule changed")
		frappe.set_user(employee)
		_assert(not check_app_permission(), "a user who is not a Raven User would see the shortcut")

	check("#142 the Raven shortcut sits above the avatar, opens a new tab, only for Raven users", _raven_shortcut)

	# ---------------------------------------------------------------- #145
	q = T._quotation("Q145")

	def _before():
		r = H.can_create_sales_order(q)
		_assert(r["allowed"], r)

	check("#145 a Finalized Quotation with no order still offers Create Sales Order", _before)

	F.so = None

	def _message():
		so = T._new_order(q)
		F.so = so.name
		_assert(frappe.db.get_value("Quotation", q, "custom_quotation_status") == "Sales Order Created", "status not moved")
		r = H.can_create_sales_order(q)
		_assert(not r["allowed"], r)
		want = H.MSG_ALREADY_CREATED.format(H.sales_order_link(so.name), q)
		_assert(r["reason"] == want, r["reason"])
		_assert("can be created only from a Finalized Quotation" not in r["reason"], "old message still shown")

	check("#145 'A Sales Order <SO> has already been created from Finalized Quotation <QTN>.'", _message)

	def _link():
		r = H.can_create_sales_order(q)["reason"]
		_assert(f'href="/desk/sales-order-entry-view/{F.so}"' in r, r)
		_assert('target="_blank"' in r and 'rel="noopener noreferrer"' in r, r)
		_assert(f">{F.so}</a>" in r, r)

	check("#145 the Sales Order ID is a link to its order view, opening in a new tab", _link)

	def _other_status():
		frappe.db.set_value("Quotation", q, "custom_quotation_status", "Negotiation", update_modified=False)
		try:
			r = H.can_create_sales_order(q)
			_assert(r["reason"] == H.MSG_NOT_FINALIZED.format(q, "Negotiation"), r["reason"])
		finally:
			frappe.db.set_value("Quotation", q, "custom_quotation_status", "Sales Order Created", update_modified=False)

	check("#145 a Quotation not yet Finalized keeps the 'only from a Finalized Quotation' message", _other_status)

	def _released():
		frappe.db.set_value("Sales Order", F.so, "custom_workflow_status", "Cancelled")
		H.release_quotation(F.so, "test: cancelled")
		r = H.can_create_sales_order(q)
		_assert(r["allowed"], r)

	check("#145 once that order is cancelled the Quotation offers Create Sales Order again", _released)

	def _officer():
		officer = T._person("off", "Sales Officer", "Employee")
		frappe.set_user(officer)
		r = H.creation_problem(q)
		_assert(r == H.MSG_SO_CANNOT_CREATE, r)

	check("#145 a Sales Officer still gets the not-authorized message", _officer)

	# ---------------------------------------------------------------- #144
	def _view_payload():
		from alpinos.sales_order_api import get_sales_order_entry_view_payload

		q2 = T._quotation("Q144")
		so = T._new_order(q2)
		p = get_sales_order_entry_view_payload(so.name)
		parent = p.get("parent") or {}
		_assert(parent.get("custom_quotation") == q2, f"view payload has {parent.get('custom_quotation')!r}")

	check("#144 the Sales Order view receives the order's Quotation ID", _view_payload)

	def _view_row():
		html = _read("alpinos_development/page/sales_order_entry_view/sales_order_entry_view.html")
		js = _read("alpinos_development/page/sales_order_entry_view/sales_order_entry_view.js")
		_assert("Quotation ID" in html and "v-quotation-row" in html, "no Quotation ID row in Customer Details")
		_assert("/desk/quotation-entry/" in js and 'target="_blank"' in js, "the Quotation ID is not a new-tab link")

	check("#144 Customer Details shows 'Quotation ID' as a link to the Quotation page (new tab)", _view_row)
