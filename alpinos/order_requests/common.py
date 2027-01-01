"""Statuses, roles and the permission matrix of spec Section 2."""

import frappe
from frappe import _

REQUEST = "Order Change and Cancellation Request"
ACTIVITY = "Order Request Activity"
CHANGE_LOG = "Order Change Log"

CHANGE = "Change"
CANCELLATION = "Cancellation"

SO, PL, DN = "Sales Order", "Pick List", "Delivery Note"
SOURCES = (SO, PL, DN)

# Request Status (spec 3.11), kept apart from the documents' own workflow status
PENDING = "Pending Accounts Approval"
REJECTED = "Rejected"
APPROVED = "Approved"
APPLIED = "Changes Applied"
PENDING_WAREHOUSE = "Pending Warehouse Cancellation"
PENDING_SO = "Pending Sales Order Cancellation"
COMPLETED = "Cancellation Completed"
FAILED = "Execution Failed"

#: a request in one of these still holds a restriction (spec 9.2, 17.14)
UNRESOLVED = (PENDING, APPROVED, PENDING_WAREHOUSE, PENDING_SO, FAILED)
AWAITING_EXECUTION = (PENDING_WAREHOUSE, PENDING_SO)

# Accounts Decision (spec 13.4.6)
DECISION_PENDING, DECISION_APPROVED, DECISION_REJECTED = "Pending", "Approved", "Rejected"

PARTIAL, FORCE_CLOSE = "Partial", "Force Close"

# Product categories (spec 5.7.4) and the Pick List / Sales Order tables behind them
ORDER_ITEMS = "Order Items"
FREEBIES = "Marketing Freebies"
SCHEME = "Scheme Products"
DAMAGE = "Additional Units – Damage"
CATEGORY_OF_SOURCE = {
	"": ORDER_ITEMS, "Items": ORDER_ITEMS,
	"Marketing Freebies": FREEBIES,
	"Scheme Table": SCHEME, "Scheme Products": SCHEME,
	"Additional Units": DAMAGE, "Additional Units - Damage": DAMAGE, DAMAGE: DAMAGE,
}

# Roles (spec 2.2)
SALES_ROLES = ("Sales Admin", "Sales Manager")
ECOM_ROLES = ("E-Commerce Admin", "E-Commerce Manager")
WAREHOUSE_ROLES = ("Warehouse Admin", "Warehouse Manager")
ACCOUNTS_ROLES = ("Accounts User", "Accounts Manager")

LOCK_MESSAGE = _(
	"This order is locked because the Accounts Format Report has been downloaded. "
	"Kindly raise a Change or Cancellation Request."
)
NO_PERMISSION = _("You do not have permission to perform this action.")


def category_of(source_table):
	return CATEGORY_OF_SOURCE.get((source_table or "").strip(), ORDER_ITEMS)


def roles(user=None):
	user = user or frappe.session.user
	if user == "Administrator":
		return set(SALES_ROLES + ECOM_ROLES + WAREHOUSE_ROLES + ACCOUNTS_ROLES)
	return set(frappe.get_roles(user))


def is_ecom(channel):
	return (channel or "").strip().lower().replace("-", "") in ("ecom", "ecommerce")


def channel_label(channel):
	"""Offline / E-Com, as the request and the Accounts View show it."""
	return "E-Com" if is_ecom(channel) else "Offline"


def order_channel(sales_order):
	return frappe.db.get_value(SO, sales_order, "custom_channel") or ""


def is_accounts(user=None):
	return bool(roles(user) & set(ACCOUNTS_ROLES))


def can_raise(doctype, sales_order, user=None):
	"""Permission Matrix (spec 2.3, 2.4): who may raise a request from which document."""
	r = roles(user)
	if doctype == SO:
		allowed = ECOM_ROLES if is_ecom(order_channel(sales_order)) else SALES_ROLES
		return bool(r & set(allowed))
	if doctype in (PL, DN):
		return bool(r & set(WAREHOUSE_ROLES))
	return False


def can_execute_cancellation(doctype, sales_order, user=None):
	"""Execute Approved ... Cancellation (spec 2.3): Sales / E-Commerce for the order,
	Warehouse for Pick Lists and Delivery Notes."""
	return can_raise(doctype, sales_order, user)


def can_decide(user=None):
	"""Approve / Reject / Bulk (spec 2.3, 2.5): Accounts User and Accounts Manager alike."""
	return is_accounts(user)


def assert_can_decide():
	if not can_decide():
		frappe.throw(NO_PERMISSION, frappe.PermissionError)


def sales_side_roles(sales_order):
	"""The Sales / E-Commerce Admin and Manager roles that look after this order's channel."""
	return list(ECOM_ROLES if is_ecom(order_channel(sales_order)) else SALES_ROLES)


def can_open_request(user=None):
	"""Only the Admin / BA team (System Manager) gets links to the request document itself;
	everyone else reads its ID and works from Open Requests and the Accounts View."""
	user = user or frappe.session.user
	return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def request_link(name):
	if not can_open_request():
		return frappe.utils.escape_html(name)
	return f'<a href="/app/order-change-and-cancellation-request/{frappe.utils.quote(name)}" target="_blank">{frappe.utils.escape_html(name)}</a>'


def doc_route(doctype, name):
	"""The page each document opens on (the entry pages, not the desk forms)."""
	route = {SO: "sales-order-entry-view", PL: "pick_list_entry", DN: "delivery_note_entry"}.get(doctype)
	if route:
		return f"/app/{route}/{frappe.utils.quote(name)}"
	return f"/app/{frappe.scrub(doctype).replace('_', '-')}/{frappe.utils.quote(name)}"


def doc_link(doctype, name):
	return f'<a href="{doc_route(doctype, name)}" target="_blank">{frappe.utils.escape_html(name)}</a>'
