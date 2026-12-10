"""Changes(HP) #143: employees work from the Home page, not the Desk (apps) page.

Frappe 16 opens /desk, the apps screen, after a login and from the sidebar's "All apps". Only
administrators (the Administrator user and System Managers) keep it. Everyone else lands on the
Home workspace after logging in; desk_home.js sends them there when they open /desk.
"""

import frappe

HOME_WORKSPACE = "Home"
HOME_ROUTE = "/desk/home"
ADMIN_ROLES = frozenset(("System Manager",))


def is_desk_admin(user=None):
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	return bool(ADMIN_ROLES.intersection(frappe.get_roles(user)))


def on_login(login_manager):
	"""Land a non-administrator on Home. A `redirect-to` in the login link still wins (Frappe's
	login page prefers it), so a link someone was sent keeps working."""
	user = login_manager.user
	if not user or is_desk_admin(user):
		return
	if frappe.get_cached_value("User", user, "user_type") != "System User":
		return
	if not frappe.db.exists("Workspace", HOME_WORKSPACE):
		return
	frappe.local.flags.home_page = HOME_ROUTE
