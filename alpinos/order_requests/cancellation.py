"""Cancellation Requests: scope, approval, manual execution and completion (spec Section 7, 16.10,
17.11-17.13).

Accounts approval never cancels anything by itself (spec 7.3). It makes the documents in the
approved scope eligible, in the order Delivery Note -> Pick List -> Sales Order, and each one is
then cancelled by its department (spec 7.4: every step is Manual today; EXECUTION is the one
place to switch a step to Automatic).
"""

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from alpinos.order_requests import logs, notify
from alpinos.order_requests import records as R
from alpinos.order_requests.common import (
	CANCELLATION, COMPLETED, DECISION_APPROVED, DN, FAILED, NO_PERMISSION, PENDING_SO, PENDING_WAREHOUSE, PL, REQUEST, SO,
	can_execute_cancellation,
)

MANUAL, AUTOMATIC = "Manual", "Automatic"
#: spec 7.4, the single switch per document
EXECUTION = {DN: MANUAL, PL: MANUAL, SO: MANUAL}
SEQUENCE = {DN: 1, PL: 2, SO: 3}

SCOPE_ORDER = "order"
SCOPE_PL = "pl"
SCOPE_PL_DN = "pl_dn"
SCOPE_DN = "dn"
SCOPE_DN_PL = "dn_pl"
SCOPE_LABEL = {
	SCOPE_ORDER: "Sales Order and its applicable linked documents",
	SCOPE_PL: "Pick List only",
	SCOPE_PL_DN: "Pick List and Delivery Note",
	SCOPE_DN: "Delivery Note only",
	SCOPE_DN_PL: "Delivery Note and Pick List",
}

DN_EXISTS_CONFIRM = _(
	"A Delivery Note already exists against this Pick List. Do you want to cancel both the Pick List "
	"and its linked Delivery Note after Accounts approval?"
)
DN_MUST_BE_INCLUDED = _(
	"An active Delivery Note exists against this Pick List. Kindly include the linked Delivery Note in "
	"the Cancellation Request before proceeding."
)
DN_SCOPE_QUESTION = _(
	"Do you want to cancel only this Delivery Note, or both the Delivery Note and its linked Pick List "
	"after Accounts approval?"
)
SO_NOW_MESSAGE = _(
	"Accounts has approved the cancellation request, and all applicable linked documents have been "
	"cancelled. You can now proceed with the cancellation of this Sales Order."
)
SO_APPROVED_MESSAGE = _("Accounts has approved the cancellation request. You can now proceed with the cancellation of this Sales Order.")
LINKED_FIRST = _("Kindly complete the required linked document cancellation before proceeding.")


class Invalid(frappe.ValidationError):
	pass


def _status(doctype, name):
	return R.workflow_status(doctype, name)


def options(doctype, name):
	"""The scopes the user may pick (spec 7.2): only those the document's links allow."""
	if doctype == SO:
		return [{"key": SCOPE_ORDER, "label": SCOPE_LABEL[SCOPE_ORDER], "documents": _docs(SO, name, SCOPE_ORDER)}]
	if doctype == PL:
		dns = R.delivery_notes_of_pick_list(name)
		if dns:
			return [{"key": SCOPE_PL_DN, "label": SCOPE_LABEL[SCOPE_PL_DN], "documents": _docs(PL, name, SCOPE_PL_DN),
				"confirm": DN_EXISTS_CONFIRM}]
		return [{"key": SCOPE_PL, "label": SCOPE_LABEL[SCOPE_PL], "documents": _docs(PL, name, SCOPE_PL)}]
	if doctype == DN:
		out = [{"key": SCOPE_DN, "label": SCOPE_LABEL[SCOPE_DN], "documents": _docs(DN, name, SCOPE_DN)}]
		if R.pick_list_of_delivery_note(name):
			out.append({"key": SCOPE_DN_PL, "label": SCOPE_LABEL[SCOPE_DN_PL], "documents": _docs(DN, name, SCOPE_DN_PL)})
		return out
	return []


def _docs(doctype, name, scope):
	"""[(doctype, name)] the scope covers, active documents only (cancelled ones are skipped)."""
	out = []
	if scope == SCOPE_ORDER:
		for p in R.pick_lists(name):
			for dn in R.delivery_notes_of_pick_list(p.name):
				out.append((DN, dn))
			out.append((PL, p.name))
		# a Delivery Note made straight from the order (no Pick List)
		for dn in frappe.get_all(DN, filters={"custom_sales_order_id": name, "docstatus": ("<", 2), "is_return": 0}, pluck="name"):
			if (DN, dn) not in out:
				out.insert(0, (DN, dn))
		out.append((SO, name))
	elif scope in (SCOPE_PL, SCOPE_PL_DN):
		if scope == SCOPE_PL_DN:
			out += [(DN, d) for d in R.delivery_notes_of_pick_list(name)]
		out.append((PL, name))
	elif scope in (SCOPE_DN, SCOPE_DN_PL):
		out.append((DN, name))
		if scope == SCOPE_DN_PL:
			pl = R.pick_list_of_delivery_note(name)
			if pl:
				other = [d for d in R.delivery_notes_of_pick_list(pl) if d != name]
				out = [(DN, d) for d in other] + out + [(PL, pl)]
	seen, uniq = set(), []
	for d in out:
		if d not in seen:
			seen.add(d)
			uniq.append(d)
	return [{"document_type": dt, "document_id": dn, "status": _status(dt, dn)} for dt, dn in uniq]


def build(doctype, name, scope):
	"""Validated cancellation details for the request (spec 7.2, 7.6.2, 7.7.3, 17.2)."""
	docstatus = frappe.db.get_value(doctype, name, "docstatus")
	if docstatus is None:
		raise Invalid(_("{0} {1} does not exist.").format(doctype, name))
	if docstatus == 2:
		raise Invalid(_("A Cancellation Request cannot be raised against a cancelled document."))
	valid = {o["key"] for o in options(doctype, name)}
	if doctype == PL and scope == SCOPE_PL and R.delivery_notes_of_pick_list(name):
		raise Invalid(DN_MUST_BE_INCLUDED)
	if scope not in valid:
		raise Invalid(_("Select a valid cancellation scope."))
	docs = _docs(doctype, name, scope)
	rows = []
	for d in docs:
		rows.append({
			"document_type": d["document_type"],
			"document_id": d["document_id"],
			"execution_sequence": SEQUENCE[d["document_type"]],
			"execution_status": "Pending",
		})
	rows.sort(key=lambda r: r["execution_sequence"])
	return frappe._dict(scope=scope, label=SCOPE_LABEL[scope], details=rows, documents=docs)


def records_in_scope(req):
	"""Fulfilment records whose invoice an approved cancellation delinks (spec 11.8)."""
	so = req.sales_order
	if any(d.document_type == SO for d in req.cancellation_details):
		return R.records_of_order(so)
	pls = {d.document_id for d in req.cancellation_details if d.document_type == PL}
	for d in req.cancellation_details:
		if d.document_type == DN:
			pl = R.pick_list_of_delivery_note(d.document_id)
			if pl:
				pls.add(pl)
	return [(so, pl) for pl in sorted(pls)] or [(so, None)]


# ── after approval ──────────────────────────────────────────────────────────
def on_approved(req):
	"""Delink the affected invoices and open the first execution stage (spec 7.5, 11.8)."""
	from alpinos.order_requests import invoices

	for so, pl in records_in_scope(req):
		invoices.delink_record(req, so, pl)
	# documents cancelled meanwhile are skipped (spec 7.3)
	for d in req.cancellation_details:
		if frappe.db.get_value(d.document_type, d.document_id, "docstatus") == 2 and d.execution_status != "Completed":
			d.execution_status = "Completed"
			d.cancelled_at = d.cancelled_at or now_datetime()
	_advance(req, notify_stage=True)


def _advance(req, notify_stage=False, just_cancelled=None):
	"""Set the request status from the cancellation progress (spec 7.12)."""
	details = req.cancellation_details
	warehouse = [d for d in details if d.document_type in (PL, DN)]
	so_rows = [d for d in details if d.document_type == SO]
	wh_left = [d for d in warehouse if d.execution_status != "Completed"]
	failed = [d for d in details if d.execution_status == "Failed"]
	before = req.request_status
	if failed:
		req.request_status = FAILED
	elif wh_left:
		req.request_status = PENDING_WAREHOUSE
	elif so_rows and so_rows[0].execution_status != "Completed":
		req.request_status = PENDING_SO
	else:
		req.request_status = COMPLETED
		req.cancellation_completed_at = req.cancellation_completed_at or now_datetime()
	if req.request_status == before and not notify_stage:
		return
	if req.request_status == PENDING_WAREHOUSE and (notify_stage or before != PENDING_WAREHOUSE):
		notify.cancellation_approved_warehouse(req)
	elif req.request_status == PENDING_SO and before != PENDING_SO:
		notify.sales_order_cancellation_due(req, after_warehouse=bool(warehouse))
	elif req.request_status == COMPLETED and before != COMPLETED:
		logs.activity(_("Cancellation Request completed"), reference=(req.requested_from, req.reference_document),
			request=req.name, sales_order=req.sales_order,
			details=_("Completed scope: {0}").format(", ".join(f"{d.document_type} {d.document_id}" for d in details)),
			performed_by=logs.SYSTEM, event_key=f"cancel_done:{req.name}")
		notify.cancellation_completed(req)
		if not so_rows and warehouse:
			# Warehouse documents gone, the order stays active (spec 7.6.3, 7.8, 15.5.9)
			if not R.pick_lists(req.sales_order):
				notify.warehouse_done_order_active(req, [(d.document_type, d.document_id) for d in warehouse])


def _save(req):
	req.flags.ignore_permissions = True
	req.flags.order_request_system_update = True
	req.save()


# ── execution ───────────────────────────────────────────────────────────────
def covering(doctype, name):
	"""The approved cancellation awaiting execution that covers this document, if any."""
	so = R.sales_order_of(doctype, name)
	if not so:
		return None
	for r in frappe.get_all(
		REQUEST,
		filters={"sales_order": so, "request_type": CANCELLATION, "request_status": ("in", (PENDING_WAREHOUSE, PENDING_SO, FAILED))},
		pluck="name",
		order_by="approved_at asc",
	):
		req = frappe.get_doc(REQUEST, r)
		if any(d.document_type == doctype and d.document_id == name and d.execution_status != "Completed"
				for d in req.cancellation_details):
			return req
	return None


def assert_executable(req, doctype, name, user=None):
	"""spec 17.11: approved, the user's department, in scope, dependants first, not twice."""
	# the request may be named by the caller: it must itself be an approved cancellation, never a
	# pending or rejected one
	if not req or req.request_type != CANCELLATION or req.accounts_decision != DECISION_APPROVED \
			or req.request_status not in (PENDING_WAREHOUSE, PENDING_SO, FAILED, COMPLETED):
		raise Invalid(_("This document is not covered by an approved Cancellation Request."))
	if not can_execute_cancellation(doctype, req.sales_order, user):
		frappe.throw(NO_PERMISSION, frappe.PermissionError)
	row = next((d for d in req.cancellation_details if d.document_type == doctype and d.document_id == name), None)
	if not row:
		raise Invalid(_("This document is not included in the approved cancellation scope."))
	if row.execution_status == "Completed" or frappe.db.get_value(doctype, name, "docstatus") == 2:
		raise Invalid(_("This document has already been cancelled."))
	for d in req.cancellation_details:
		if d.execution_sequence < row.execution_sequence and d.execution_status != "Completed" \
				and frappe.db.get_value(d.document_type, d.document_id, "docstatus") != 2:
			if doctype == PL and d.document_type == DN and R.pick_list_of_delivery_note(d.document_id) != name:
				continue
			raise Invalid(LINKED_FIRST + f" ({d.document_type} {d.document_id})")
	if doctype == SO:
		active = [p.name for p in R.pick_lists(name)] + frappe.get_all(
			DN, filters={"custom_sales_order_id": name, "docstatus": ("<", 2), "is_return": 0}, pluck="name")
		if active:
			raise Invalid(LINKED_FIRST + f" ({', '.join(active)})")
	if doctype == PL and R.delivery_notes_of_pick_list(name):
		raise Invalid(LINKED_FIRST + f" ({', '.join(R.delivery_notes_of_pick_list(name))})")
	return row


@frappe.whitelist(methods=["POST"])
def execute(request, doctype, name):
	"""Cancel one document of an approved scope (spec 7.4 Manual). A failure is recorded against
	the request and leaves the earlier, completed cancellations as they are (spec 17.11)."""
	req = frappe.get_doc(REQUEST, request, for_update=True)
	try:
		row = assert_executable(req, doctype, name)
	except Invalid as e:
		frappe.throw(str(e), title=_("Cancellation"))
	frappe.db.savepoint("order_request_cancel")
	req.last_execution_attempt_at = now_datetime()
	req.last_executed_by = frappe.session.user
	retry = req.request_status == FAILED
	try:
		_cancel(doctype, name, req)
	except Exception as e:
		frappe.db.rollback(save_point="order_request_cancel")
		frappe.clear_messages()
		reason = frappe.utils.strip_html(str(e)) or type(e).__name__
		req = frappe.get_doc(REQUEST, request)
		row = next(d for d in req.cancellation_details if d.document_type == doctype and d.document_id == name)
		row.execution_status = "Failed"
		row.failure_reason = reason
		req.request_status = FAILED
		req.failed_document = f"{doctype} {name}"
		req.execution_failure_reason = reason
		req.last_execution_attempt_at = now_datetime()
		req.last_executed_by = frappe.session.user
		_save(req)
		logs.activity(_("Execution failed"), reference=(doctype, name), request=req.name,
			details=_("{0} {1} could not be cancelled: {2}").format(doctype, name, reason))
		if retry:
			logs.activity(_("Execution retried"), reference=(doctype, name), request=req.name,
				details=_("Result: failed"))
		notify.cancellation_failed(req, doctype, name)
		return {"ok": False, "message": reason, "status": req.request_status}
	req = frappe.get_doc(REQUEST, request)
	mark_cancelled(req, doctype, name, retry=retry)
	return {"ok": True, "status": req.request_status}


def mark_cancelled(req, doctype, name, retry=False):
	row = next((d for d in req.cancellation_details if d.document_type == doctype and d.document_id == name), None)
	if not row or row.execution_status == "Completed":
		return
	row.execution_status = "Completed"
	row.cancelled_by = frappe.session.user
	row.cancelled_at = now_datetime()
	row.failure_reason = None
	if req.request_status == FAILED and not any(d.execution_status == "Failed" for d in req.cancellation_details):
		req.execution_failure_reason = None
		req.failed_document = None
	req.last_executed_by = frappe.session.user
	req.last_execution_attempt_at = now_datetime()
	logs.activity(_("{0} cancelled").format(doctype), reference=(doctype, name), request=req.name,
		details=_("Cancelled under the approved Cancellation Request {0}").format(req.name))
	if retry:
		logs.activity(_("Execution retried"), reference=(doctype, name), request=req.name, details=_("Result: cancelled"))
	_advance(req)
	_save(req)


def _cancel(doctype, name, req):
	frappe.flags.order_request_cancelling = (doctype, name, req.name)
	try:
		if doctype in (DN, PL) and cint(frappe.db.get_value(doctype, name, "docstatus")) == 0:
			_cancel_draft(doctype, name)
			return
		doc = frappe.get_doc(doctype, name)
		doc.flags.cancellation_reason = req.reason or req.name
		doc.flags.ignore_permissions = True
		doc.cancel()
		if doctype == SO and doc.meta.has_field("custom_cancellation_reason"):
			frappe.db.set_value(SO, name, {
				"custom_cancellation_reason": _("{0} ({1})").format(req.reason or "", req.name),
				"custom_cancelled_by": frappe.session.user,
				"custom_cancelled_on": now_datetime(),
			}, update_modified=False)
	finally:
		frappe.flags.order_request_cancelling = None


def _cancel_draft(doctype, name):
	"""A Draft has nothing posted and Frappe cannot cancel it: it is closed as Cancelled, keeps its
	record, and releases what a cancelled one releases. A Draft Delivery Note needs no LR No. for
	this (spec 7.7.3); a Draft Pick List is part of a whole-order cancellation (spec 7.5)."""
	from alpinos import so_invoice_value, stock_reservation, workflow_engine

	doc = frappe.get_doc(doctype, name)
	frappe.db.set_value(doctype, name, "docstatus", 2, update_modified=True)
	for table in doc.meta.get_table_fields():
		frappe.db.sql(f"UPDATE `tab{table.options}` SET docstatus = 2 WHERE parent = %s AND parenttype = %s", (name, doctype))
	if doc.meta.has_field("status"):
		frappe.db.set_value(doctype, name, "status", "Cancelled", update_modified=False)
	doc.docstatus = 2
	if doctype == DN:
		workflow_engine.delivery_note_on_cancel(doc)
	else:
		workflow_engine.pick_list_on_cancel(doc)
		stock_reservation.release_for_cancelled_pick_list(doc)
		so_invoice_value.refresh_from_pick_list(doc)


def document_cancelled(doc, method=None):
	"""on_cancel: a document of an approved scope was cancelled through its own button."""
	ctx = frappe.flags.get("order_request_cancelling")
	if ctx and ctx[:2] == (doc.doctype, doc.name):
		return  # execute() records it
	req = covering(doc.doctype, doc.name)
	if req:
		mark_cancelled(req, doc.doctype, doc.name)


def message_for(doctype, name):
	"""What the document page says about an approved cancellation (spec 7.5 step 4, 7.8)."""
	req = covering(doctype, name)
	if not req:
		return None
	if doctype == SO and req.request_status == PENDING_SO:
		has_wh = any(d.document_type in (PL, DN) for d in req.cancellation_details)
		return {"request": req.name, "message": SO_NOW_MESSAGE if has_wh else SO_APPROVED_MESSAGE, "can_execute":
			can_execute_cancellation(SO, req.sales_order)}
	return {"request": req.name, "message": _("Accounts has approved the cancellation of this document."),
		"can_execute": can_execute_cancellation(doctype, req.sales_order), "status": req.request_status}


# ── Pending Cancellation views (spec 7.11) ──────────────────────────────────
@frappe.whitelist()
def pending_cancellations(module):
	"""module 'Pick List': awaiting Warehouse; 'Sales Order': awaiting the order's cancellation.
	Execution failures stay listed with their reason."""
	from alpinos.order_requests.common import ECOM_ROLES, SALES_ROLES, WAREHOUSE_ROLES, is_ecom, roles

	mine = roles()
	if module == PL:
		if not mine & set(WAREHOUSE_ROLES):
			frappe.throw(NO_PERMISSION, frappe.PermissionError)
		statuses = (PENDING_WAREHOUSE, FAILED)
	elif module == SO:
		if not mine & set(SALES_ROLES + ECOM_ROLES):
			frappe.throw(NO_PERMISSION, frappe.PermissionError)
		statuses = (PENDING_SO, FAILED)
	else:
		frappe.throw(_("Unknown module."))
	out = []
	for r in frappe.get_all(
		REQUEST,
		filters={"request_type": CANCELLATION, "request_status": ("in", statuses)},
		fields=["name", "sales_order", "pick_list", "delivery_note", "customer", "customer_name", "dispatch_date",
			"cancellation_scope", "reason", "remarks", "requested_by", "approved_by", "approved_at", "request_status",
			"channel", "execution_failure_reason", "failed_document"],
		order_by="approved_at asc",
	):
		if not frappe.has_permission(SO, "read", r.sales_order):
			continue
		req = frappe.get_doc(REQUEST, r.name)
		pend = [d for d in req.cancellation_details if d.execution_status != "Completed"]
		if module == PL:
			pend = [d for d in pend if d.document_type in (PL, DN)]
			if not pend:
				continue
		else:
			if any(d.document_type in (PL, DN) and d.execution_status != "Completed" for d in req.cancellation_details):
				continue
			if not any(d.document_type == SO for d in pend):
				continue
			if not (mine & set(ECOM_ROLES if is_ecom(r.channel) else SALES_ROLES)):
				continue
		r["documents"] = [{"document_type": d.document_type, "document_id": d.document_id,
			"execution_status": d.execution_status, "failure_reason": d.failure_reason,
			"sequence": d.execution_sequence} for d in req.cancellation_details]
		r["next"] = [{"document_type": d.document_type, "document_id": d.document_id} for d in pend]
		out.append(r)
	return out
