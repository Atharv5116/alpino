"""Restriction stages and the action matrix (spec Sections 9, 16.6, 17.14).

Every operational action on a Sales Order, Pick List or Delivery Note asks `check(action, ...)`.
The stage of a record is worked out from ALL its unresolved requests, never only the latest one,
and the strictest stage wins (spec 9.2):

    Cancellation Awaiting Execution > Execution Failed > Request Pending >
    Invoice Linking Pending > Locked Order > Existing Workflow

A fulfilment-level request (raised from a Pick List or Delivery Note) restricts its own Pick List
and every other active Pick List of the same order on the same dispatch date (spec 16.6). An
order-level request (raised from the Sales Order) restricts the whole order. Restricting a record
never authorises a change to it: what is changed or cancelled is only the approved request's own
scope (spec 16.6.3).
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, getdate

from alpinos.order_requests import records as R
from alpinos.order_requests.common import (
	APPROVED, CANCELLATION, CHANGE, DN, FAILED, LOCK_MESSAGE, PENDING, PENDING_SO,
	PENDING_WAREHOUSE, PL, REQUEST, SO, UNRESOLVED, is_accounts, request_link,
)

EXISTING = "Existing Workflow"
LOCKED = "Locked Order"
REQUEST_PENDING = "Request Pending"
CANCEL_AWAITING = "Cancellation Awaiting Execution"
INVOICE_PENDING = "Invoice Linking Pending"
EXEC_FAILED = "Execution Failed"

_PRIORITY = {EXISTING: 0, LOCKED: 1, INVOICE_PENDING: 2, REQUEST_PENDING: 3, EXEC_FAILED: 4, CANCEL_AWAITING: 5}

# Section 9.3 matrix: action -> stages in which it is blocked
_BLOCKED = {
	"modify": {LOCKED, REQUEST_PENDING, CANCEL_AWAITING, INVOICE_PENDING, EXEC_FAILED},
	"cancel": {LOCKED, REQUEST_PENDING, CANCEL_AWAITING, INVOICE_PENDING, EXEC_FAILED},
	"batch": {CANCEL_AWAITING},
	"lr": {CANCEL_AWAITING},
	"create_pl": {REQUEST_PENDING, CANCEL_AWAITING, EXEC_FAILED},
	"create_dn": {REQUEST_PENDING, CANCEL_AWAITING, EXEC_FAILED},
	"submit_dn": {REQUEST_PENDING, CANCEL_AWAITING, INVOICE_PENDING, EXEC_FAILED},
	"download": {REQUEST_PENDING, CANCEL_AWAITING, EXEC_FAILED},
	"invoice_pdf": {REQUEST_PENDING, CANCEL_AWAITING, INVOICE_PENDING, EXEC_FAILED},
	"afr_export": {REQUEST_PENDING, CANCEL_AWAITING, EXEC_FAILED},
}

DOWNLOAD_MESSAGE = _(
	"Document downloads are temporarily restricted because a Change or Cancellation Request is "
	"pending or awaiting execution against this order."
)
DN_PENDING_MESSAGE = _(
	"Delivery Note submission is restricted because a Change or Cancellation Request is pending against this order."
)
DN_INVOICE_MESSAGE = _(
	"Delivery Note submission is restricted because the invoice has not been linked after the approved "
	"changes. Kindly coordinate with the Accounts Team."
)
DN_EXEC_MESSAGE = _(
	"Delivery Note submission is restricted because an approved request has not been successfully executed."
)
CANCEL_AWAITING_MESSAGE = _("An approved Cancellation Request is awaiting execution against this document.")
EXEC_FAILED_MESSAGE = _("The approved action could not be successfully executed. Kindly review the failure details.")
INVOICE_PENDING_MESSAGE = _(
	"The required invoice has not been linked after the approved changes. Kindly coordinate with the Accounts Team."
)
PENDING_MESSAGE = _("A Change or Cancellation Request is pending Accounts approval against this order.")


# ── download flags ──────────────────────────────────────────────────────────
def downloaded(doctype, name):
	"""Has the Accounts Format Report been downloaded for this document's record? (spec 1.2, 16.7)

	A Sales Order: its own flag (set once any of its records was in a download). A Pick List: its
	own flag. A Delivery Note: its Pick List's flag (an order without a Pick List: the order's)."""
	if doctype == SO:
		return cint(_flag(SO, name))
	if doctype == PL:
		return cint(_flag(PL, name))
	if doctype == DN:
		so, pl = R.record_of(DN, name)
		if pl:
			return cint(_flag(PL, pl))
		return cint(_flag(SO, so)) if so else 0
	return 0


def _flag(doctype, name):
	if not name or not frappe.db.has_column(doctype, "custom_afr_downloaded"):
		return 0
	return frappe.db.get_value(doctype, name, "custom_afr_downloaded") or 0


def controlled(doctype, name):
	"""Is the controlled workflow on for this document? Downloaded and not an RL No Invoice order
	(spec 16.3: those never enter it)."""
	so = R.sales_order_of(doctype, name)
	if so and cint(frappe.db.get_value(SO, so, "custom_rl_no_invoice") if frappe.db.has_column(SO, "custom_rl_no_invoice") else 0):
		return False
	return bool(downloaded(doctype, name))


# ── unresolved requests and their reach ─────────────────────────────────────
def unresolved(sales_orders):
	"""{sales order: [request, ...]} of every unresolved request on these orders."""
	names = [s for s in {*(sales_orders or [])} if s]
	if not names or not frappe.db.table_exists(REQUEST):
		return {}
	rows = frappe.get_all(
		REQUEST,
		filters={"sales_order": ("in", names), "request_status": ("in", UNRESOLVED)},
		fields=[
			"name", "request_type", "requested_from", "request_status", "sales_order", "pick_list",
			"delivery_note", "scope_type", "accounts_decision", "execution_failure_reason", "requested_at",
		],
		order_by="requested_at asc, name asc",
	)
	out = {}
	for r in rows:
		out.setdefault(r.sales_order, []).append(r)
	return out


def _cancel_scope(request_name):
	return frappe.get_all(
		"Order Request Cancellation Detail",
		filters={"parent": request_name, "parenttype": REQUEST},
		fields=["document_type", "document_id", "execution_status", "execution_sequence", "failure_reason"],
		order_by="execution_sequence asc, idx asc",
	)


def reach(req, active_pls=None):
	"""(order_level, set of Pick Lists) a request restricts. Order-level: the whole order."""
	if (req.scope_type or "") == "Order" or req.requested_from == SO:
		return True, set(p.name for p in (active_pls if active_pls is not None else R.pick_lists(req.sales_order)))
	pls = set()
	if req.pick_list:
		pls.update(R.same_date_pick_lists(req.sales_order, req.pick_list))
	return False, pls


def _stage_of_request(req):
	if req.request_status in (PENDING_WAREHOUSE, PENDING_SO):
		return CANCEL_AWAITING
	if req.request_status == FAILED:
		return CANCEL_AWAITING if req.request_type == CANCELLATION else EXEC_FAILED
	if req.request_status == APPROVED:
		return CANCEL_AWAITING if req.request_type == CANCELLATION else EXEC_FAILED
	if req.request_status == PENDING:
		return REQUEST_PENDING
	return EXISTING


def _invoice_pending(doctype, name):
	if not name or not frappe.db.has_column(doctype, "custom_invoice_relink_pending"):
		return False
	if not cint(frappe.db.get_value(doctype, name, "custom_invoice_relink_pending")):
		return False
	from alpinos.order_requests import invoices

	so = name if doctype == SO else R.sales_order_of(doctype, name)
	pl = name if doctype == PL else None
	return not invoices.record_invoice_linked(so, pl)


def evaluate(doctype, name):
	"""The stage of a document and the requests behind it:
	{stage, requests: [names], controlled, sales_order, pick_list, message}"""
	so, pl = R.record_of(doctype, name)
	out = frappe._dict(stage=EXISTING, requests=[], controlled=False, sales_order=so, pick_list=pl, message="")
	if not so:
		return out
	if doctype == SO:
		order = R.order(so)
		if order and cint(order.get("custom_rl_no_invoice")):
			return out
	out.controlled = controlled(doctype, name)
	stage = LOCKED if out.controlled else EXISTING
	reqs = unresolved([so]).get(so, [])
	active = R.pick_lists(so) if reqs else []
	hit = []
	for req in reqs:
		order_level, pls = reach(req, active)
		applies = False
		if doctype == SO:
			# the order page itself: order-level requests, and a cancellation that includes it
			applies = order_level or (req.request_type == CANCELLATION and _scope_has(req.name, SO, so))
		elif pl:
			applies = pl in pls
		elif not pl and order_level:
			applies = True
		if doctype == DN and not applies and req.delivery_note == name:
			applies = True
		if applies:
			s = _stage_of_request(req)
			hit.append(req.name)
			if _PRIORITY[s] > _PRIORITY[stage]:
				stage = s
	if _PRIORITY[stage] < _PRIORITY[INVOICE_PENDING]:
		target = (PL, pl) if pl else (SO, so)
		if _invoice_pending(*target):
			stage = INVOICE_PENDING
	out.stage = stage
	out.requests = hit
	out.message = message_for(stage, hit, out.controlled)
	return out


def _scope_has(request_name, doctype, name):
	return any(d.document_type == doctype and d.document_id == name for d in _cancel_scope(request_name))


def message_for(stage, requests, is_controlled=False):
	links = ", ".join(request_link(r) for r in requests)
	suffix = f" ({links})" if links else ""
	if stage == REQUEST_PENDING:
		return PENDING_MESSAGE + suffix
	if stage == CANCEL_AWAITING:
		return CANCEL_AWAITING_MESSAGE + suffix
	if stage == EXEC_FAILED:
		return EXEC_FAILED_MESSAGE + suffix
	if stage == INVOICE_PENDING:
		return INVOICE_PENDING_MESSAGE
	if stage == LOCKED or is_controlled:
		return LOCK_MESSAGE
	return ""


def blocked(action, doctype, name):
	"""None when the action may go ahead, else the message (spec 9.10: the specific reason)."""
	ev = evaluate(doctype, name)
	stage = ev.stage
	if action not in _BLOCKED:
		return None
	if stage not in _BLOCKED[action]:
		return None
	if action in ("modify", "cancel") and stage == LOCKED:
		return LOCK_MESSAGE
	if action == "download":
		return DOWNLOAD_MESSAGE + _links(ev.requests)
	if action == "submit_dn":
		if stage == REQUEST_PENDING:
			return DN_PENDING_MESSAGE + _links(ev.requests)
		if stage == INVOICE_PENDING:
			return DN_INVOICE_MESSAGE
		return DN_EXEC_MESSAGE + _links(ev.requests) if stage == EXEC_FAILED else CANCEL_AWAITING_MESSAGE + _links(ev.requests)
	return message_for(stage, ev.requests, ev.controlled) or LOCK_MESSAGE


def _links(requests):
	return (" (" + ", ".join(request_link(r) for r in requests) + ")") if requests else ""


def check(action, doctype, name):
	msg = blocked(action, doctype, name)
	if msg:
		frappe.throw(msg, title=_("Action Restricted"))


# ── invoice visibility (spec 9.5, 9.7) ──────────────────────────────────────
MASK = "••••••••"


def invoice_visibility(so, pl=None, user=None):
	"""'visible' | 'masked' | 'hidden' for the invoice of one record. Accounts always see it."""
	if is_accounts(user):
		return "visible"
	if not pl:
		# the order's own invoice fields carry its first record's invoice
		pls = R.pick_lists(so)
		pl = pls[0].name if pls else None
	doctype, name = (PL, pl) if pl else (SO, so)
	stage = evaluate(doctype, name).stage
	if stage in (REQUEST_PENDING,):
		return "masked"
	if stage in (CANCEL_AWAITING, INVOICE_PENDING, EXEC_FAILED):
		return "hidden" if stage != EXEC_FAILED else "masked"
	return "visible"


def shown_invoice(value, so, pl=None, user=None):
	"""What a non-Accounts user may see of an invoice number."""
	if not value:
		return value
	v = invoice_visibility(so, pl, user)
	if v == "visible":
		return value
	return MASK if v == "masked" else ""


def _touched_orders(orders):
	"""Orders where something can restrict an invoice: an unresolved request or a record
	waiting for its invoice to be linked again. Everything else shows as it is."""
	orders = [o for o in {*orders} if o]
	if not orders:
		return set()
	out = set(unresolved(orders))
	if frappe.db.has_column(SO, "custom_invoice_relink_pending"):
		out |= set(frappe.get_all(SO, filters={"name": ("in", orders), "custom_invoice_relink_pending": 1}, pluck="name"))
	if frappe.db.has_column(PL, "custom_invoice_relink_pending"):
		out |= set(frappe.get_all(PL, filters={"custom_sales_order_id": ("in", orders), "custom_invoice_relink_pending": 1,
			"docstatus": ("<", 2)}, pluck="custom_sales_order_id"))
	return out


def unmasked_orders_sql(so_alias="so", user=None):
	"""A SQL condition keeping only orders whose invoice is shown as it is, for a search BY invoice
	number (spec 9.5: a masked number must not be found out through a search). Empty for Accounts."""
	if is_accounts(user) or not frappe.db.table_exists(REQUEST):
		return ""
	statuses = ", ".join(frappe.db.escape(s) for s in UNRESOLVED)
	cond = (f"{so_alias}.name NOT IN (SELECT r.sales_order FROM `tab{REQUEST}` r "
		f"WHERE r.request_status IN ({statuses}))")
	if frappe.db.has_column(SO, "custom_invoice_relink_pending"):
		cond += f" AND IFNULL({so_alias}.custom_invoice_relink_pending, 0) = 0"
	if frappe.db.has_column(PL, "custom_invoice_relink_pending"):
		cond += (f" AND {so_alias}.name NOT IN (SELECT p.custom_sales_order_id FROM `tabPick List` p "
			"WHERE p.custom_invoice_relink_pending = 1 AND p.docstatus < 2 AND IFNULL(p.custom_sales_order_id, '') <> '')")
	return cond


def mask_rows(rows, so_key="sales_order", pl_key=None, no_fields=("custom_invoice_no",), pdf_fields=("custom_invoice_pdf",),
		user=None):
	"""Mask invoice numbers / drop invoice PDFs in list rows for a non-Accounts user (spec 9.5).
	A row without a Pick List stands for the order's first record (its invoice is the order's)."""
	if not rows or is_accounts(user):
		return rows
	touched = _touched_orders(r.get(so_key) for r in rows)
	if not touched:
		return rows
	cache, first_pl = {}, {}
	for r in rows:
		so = r.get(so_key)
		if so not in touched:
			continue
		pl = r.get(pl_key) if pl_key else None
		if not pl:
			if so not in first_pl:
				pls = R.pick_lists(so)
				first_pl[so] = pls[0].name if pls else None
			pl = first_pl[so]
		if (so, pl) not in cache:
			cache[(so, pl)] = invoice_visibility(so, pl, user)
		v = cache[(so, pl)]
		if v == "visible":
			continue
		for f in no_fields:
			if r.get(f):
				r[f] = MASK if v == "masked" else ""
		for f in pdf_fields:
			if r.get(f):
				r[f] = ""
	return rows


def mark_download_blocked(rows, doctype, so_key="sales_order", name_key="name"):
	"""Set downloads_blocked on each list row (spec 9.4): only orders with an unresolved
	request can block a download, so every other row is False without a lookup."""
	if not rows:
		return rows
	touched = set(unresolved([r.get(so_key) for r in rows]))
	for r in rows:
		name = r.get(name_key)
		r["downloads_blocked"] = bool(name and r.get(so_key) in touched and blocked("download", doctype, name))
	return rows


def mask_value(value, so, pl=None, user=None):
	"""One invoice number for a non-Accounts user."""
	if not value or is_accounts(user) or so not in _touched_orders([so]):
		return value
	if not pl:
		pls = R.pick_lists(so)
		pl = pls[0].name if pls else None
	return shown_invoice(value, so, pl, user)


def download_split(doctype, names):
	"""(allowed, refused) for a bulk document download (spec 9.4)."""
	ok, left = [], []
	for n in names or []:
		(left if blocked("download", doctype, n) else ok).append(n)
	return ok, left


# ── bulk evaluation for reports (one pass per order) ────────────────────────
def record_stages(keys):
	"""{(sales order, pick list or ''): stage} for many AFR row keys at once."""
	orders = {so for so, _pl in keys if so}
	reqs = unresolved(orders)
	out = {}
	for so, pl in keys:
		if not so:
			continue
		if pl:
			out[(so, pl)] = evaluate(PL, pl).stage if reqs.get(so) or _relink_flag(PL, pl) else (LOCKED if _flag(PL, pl) else EXISTING)
		else:
			out[(so, pl)] = evaluate(SO, so).stage if reqs.get(so) or _relink_flag(SO, so) else (LOCKED if _flag(SO, so) else EXISTING)
	return out


def _relink_flag(doctype, name):
	return frappe.db.has_column(doctype, "custom_invoice_relink_pending") and cint(
		frappe.db.get_value(doctype, name, "custom_invoice_relink_pending")
	)


def export_blocked(keys):
	"""Row keys a report export must leave out (spec 12.8): previously downloaded records with a
	pending request, an approved change not yet applied, a failed execution or a cancellation
	awaiting execution. A record never downloaded keeps the existing export."""
	stages = record_stages(keys)
	out = set()
	for key, stage in stages.items():
		so, pl = key
		was = _flag(PL, pl) if pl else _flag(SO, so)
		if cint(was) and stage in _BLOCKED["afr_export"]:
			out.add(key)
	return out


def to_json(value):
	return json.dumps(value, default=str)
