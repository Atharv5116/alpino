"""Activity Logs and Change Logs (spec Section 14).

Activity Logs say what was done (downloads, submissions, decisions, executions, invoice delinks,
cancellations, failures, retries). Change Logs say what value changed, and only for changes that
were actually applied. Both are insert-only: their controllers refuse edits and deletes.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from alpinos.order_requests.common import ACTIVITY, CHANGE_LOG, DN, PL, REQUEST, SO

SYSTEM = "System"


def activity(
	text, reference=None, request=None, sales_order=None, pick_list=None, delivery_note=None,
	fulfilment_reference=None, details=None, performed_by=None, at=None, event_key=None,
):
	"""Write one Activity Log. `event_key` makes it idempotent (spec 17.18)."""
	if event_key and frappe.db.exists(ACTIVITY, {"event_key": event_key}):
		return None
	ref_dt, ref_name = reference if reference else (None, None)
	if not sales_order and ref_dt and ref_name:
		from alpinos.order_requests.records import sales_order_of

		sales_order = sales_order_of(ref_dt, ref_name)
	if ref_dt == PL and not pick_list:
		pick_list = ref_name
	if ref_dt == DN and not delivery_note:
		delivery_note = ref_name
	if not fulfilment_reference and sales_order:
		from alpinos.order_requests.records import reference as fref

		try:
			fulfilment_reference = fref(sales_order, pick_list)
		except Exception:
			fulfilment_reference = sales_order
	doc = frappe.get_doc(
		{
			"doctype": ACTIVITY,
			"activity": text,
			"performed_by": performed_by or frappe.session.user,
			"performed_at": at or now_datetime(),
			"request": request,
			"reference_doctype": ref_dt,
			"reference_name": ref_name,
			"sales_order": sales_order,
			"pick_list": pick_list,
			"delivery_note": delivery_note,
			"fulfilment_reference": fulfilment_reference,
			"details": details,
			"event_key": event_key,
		}
	)
	doc.flags.ignore_permissions = True
	doc.flags.ignore_links = True
	doc.insert()
	return doc.name


def change(req, affected_doctype, affected_document, field_name, field_label, previous, new,
		change_type="Modified", product_category=None, sku=None, seq=0):
	"""One applied change (spec 14.7). Unchanged values are not logged (spec 14.8)."""
	if _same(previous, new):
		return None
	doc = frappe.get_doc(
		{
			"doctype": CHANGE_LOG,
			"request": req.name,
			"requested_from": req.requested_from,
			"originating_document": req.reference_document,
			"affected_doctype": affected_doctype,
			"affected_document": affected_document,
			"sales_order": req.sales_order,
			"field_name": field_name,
			"field_label": field_label,
			"product_category": product_category,
			"sku": sku,
			"previous_value": _txt(previous),
			"new_value": _txt(new),
			"change_type": change_type,
			"requested_by": req.requested_by,
			"requested_at": req.requested_at,
			"approved_by": req.approved_by,
			"approved_at": req.approved_at,
			"changed_by": SYSTEM,
			"changed_at": now_datetime(),
			"seq": seq,
		}
	)
	doc.flags.ignore_permissions = True
	doc.flags.ignore_links = True
	doc.insert()
	return doc.name


def _txt(v):
	if v is None:
		return ""
	if isinstance(v, float):
		return frappe.utils.fmt_money(v, precision=3).replace(",", "") if v != int(v) else str(int(v))
	return str(v)


def _same(a, b):
	if a in (None, "") and b in (None, ""):
		return True
	try:
		return abs(float(a) - float(b)) < 1e-9
	except (TypeError, ValueError):
		return str(a or "") == str(b or "")


# ── reading (spec 14.6, 14.14: the document's own read permission) ──────────
def _assert_read(doctype, name):
	if doctype not in (SO, PL, DN):
		frappe.throw(_("Not supported"))
	if not frappe.has_permission(doctype, "read", name):
		frappe.throw(_("You do not have permission to perform this action."), frappe.PermissionError)


@frappe.whitelist()
def get_change_logs(doctype, name):
	"""Applied changes on a document, grouped by request (spec 14.8)."""
	_assert_read(doctype, name)
	rows = frappe.get_all(
		CHANGE_LOG,
		filters={"affected_doctype": doctype, "affected_document": name},
		fields=["*"],
		order_by="changed_at asc, seq asc, creation asc",
	)
	groups = {}
	order = []
	for r in rows:
		if r.request not in groups:
			order.append(r.request)
			groups[r.request] = {
				"request": r.request,
				"requested_from": r.requested_from,
				"originating_document": r.originating_document,
				"requested_by": r.requested_by,
				"requested_at": r.requested_at,
				"approved_by": r.approved_by,
				"approved_at": r.approved_at,
				"changed_by": r.changed_by,
				"changed_at": r.changed_at,
				"rows": [],
			}
		groups[r.request]["rows"].append(
			{
				"field_label": r.field_label,
				"field_name": r.field_name,
				"product_category": r.product_category,
				"sku": r.sku,
				"previous_value": r.previous_value,
				"new_value": r.new_value,
				"change_type": r.change_type,
				"affected_document": r.affected_document,
			}
		)
	return [groups[k] for k in reversed(order)]


@frappe.whitelist()
def get_activity_logs(doctype, name):
	"""Request-related activity on a document (spec 14.2-14.5, 14.13)."""
	_assert_read(doctype, name)
	if doctype == SO:
		cond = {"sales_order": name}
	elif doctype == PL:
		cond = {"pick_list": name}
	else:
		cond = {"delivery_note": name}
	rows = frappe.get_all(
		ACTIVITY,
		filters=cond,
		fields=["name", "activity", "performed_by", "performed_at", "request", "reference_doctype",
			"reference_name", "fulfilment_reference", "details"],
		order_by="performed_at desc, creation desc",
		limit=500,
	)
	# requests raised from / covering the document, even when the activity row names another one
	reqs = set(_requests_of(doctype, name))
	if reqs:
		seen = {r.name for r in rows}
		for r in frappe.get_all(
			ACTIVITY,
			filters={"request": ("in", list(reqs))},
			fields=["name", "activity", "performed_by", "performed_at", "request", "reference_doctype",
				"reference_name", "fulfilment_reference", "details"],
			order_by="performed_at desc, creation desc",
			limit=500,
		):
			if r.name not in seen:
				rows.append(r)
		rows.sort(key=lambda r: (str(r.performed_at), r.name), reverse=True)
	return rows


def _requests_of(doctype, name):
	field = {SO: "sales_order", PL: "pick_list", DN: "delivery_note"}[doctype]
	return frappe.get_all(REQUEST, filters={field: name}, pluck="name")


@frappe.whitelist()
def get_request_activity(request):
	if not frappe.has_permission(REQUEST, "read", request):
		frappe.throw(_("You do not have permission to perform this action."), frappe.PermissionError)
	return frappe.get_all(
		ACTIVITY,
		filters={"request": request},
		fields=["activity", "performed_by", "performed_at", "reference_doctype", "reference_name", "details"],
		order_by="performed_at asc, creation asc",
	)
