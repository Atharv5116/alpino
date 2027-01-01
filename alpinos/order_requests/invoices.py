"""Invoice handling across the request lifecycle (spec Section 11, 9.5, 9.7, 14.12).

  * raised / pending: the invoice stays linked; non-Accounts users see it masked and cannot open it;
  * rejected: nothing to undo, access comes back once no other request holds it;
  * approved change (when applied) or approved cancellation: the affected record's invoice is
    delinked (number cleared, PDF detached) after its details go into the Activity Log, and the
    record waits for a fresh invoice (Invoice Linking Pending) until Accounts links one;
  * a record's invoice is "linked" only with both a number and its PDF (spec 11.6).

Each record (Pick List part, or the order when it has none) has its own invoice; the invoices of
other parts are never touched (spec 11.9).
"""

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from alpinos.order_requests import logs
from alpinos.order_requests.common import DN, PL, SO


def _parts(so):
	from alpinos.partial_po_ref import order_parts

	return order_parts(so)


def record_invoice(so, pl=None):
	"""(invoice no, pdf url, is_first_part) of one record."""
	if pl:
		part = next((p for p in _parts(so) if p.pick_list == pl), None)
		if part:
			return part.invoice_no or "", part.invoice_pdf or "", bool(part.first)
		return (frappe.db.get_value(PL, pl, "custom_invoice_no") or "").strip(), "", False
	row = frappe.db.get_value(SO, so, ["custom_invoice_no", "custom_invoice_pdf"], as_dict=True) or {}
	return (row.get("custom_invoice_no") or "").strip(), (row.get("custom_invoice_pdf") or "").strip(), True


def record_invoice_linked(so, pl=None):
	no, pdf, _first = record_invoice(so, pl)
	return bool(no and pdf)


def delink_record(req, so, pl=None):
	"""Delink one record's invoice for an approved request. Returns the previous details or None
	when nothing was linked. Idempotent per request and record (spec 17.18)."""
	from alpinos.alpinos_development.doctype.invoice_sync_log.invoice_sync_log import log_invoice_sync

	no, pdf, first = record_invoice(so, pl)
	if not no and not pdf:
		return None
	key = f"delink:{req.name}:{so}:{pl or ''}:{no}"
	from alpinos.order_requests.records import reference

	fref = reference(so, pl)
	logs.activity(
		_("Invoice delinked following Accounts approval"),
		reference=(PL, pl) if pl else (SO, so), request=req.name, sales_order=so, pick_list=pl,
		fulfilment_reference=fref,
		details=_("Previous Invoice Number: {0}; Previous Invoice PDF: {1}; Approved By: {2}; Delinked By: System").format(
			no or "-", pdf or "-", req.approved_by or "-"),
		performed_by=logs.SYSTEM, event_key=key,
	)
	order_no = (frappe.db.get_value(SO, so, "custom_invoice_no") or "").strip()
	if pl and not first:
		frappe.db.set_value(PL, pl, "custom_invoice_no", "", update_modified=False)
		_clear_dn_invoice(pl)
		if pdf and not _used_elsewhere(so, pl, no):
			_drop_files(so, pdf)
		_clear_invoice_table(so, pl)
	else:
		# the order's own invoice: Part 1, a single fulfilment or an Only Invoice order
		values = {"custom_invoice_no": "", "custom_invoice_pdf": ""}
		if frappe.db.has_column(SO, "custom_invoice_downloaded"):
			values["custom_invoice_downloaded"] = 0
		if no == order_no or not pl:
			if pdf:
				_drop_files(so, pdf)
			frappe.db.set_value(SO, so, values, update_modified=False)
		if pl:
			frappe.db.set_value(PL, pl, "custom_invoice_no", "", update_modified=False)
			_clear_dn_invoice(pl)
			_clear_invoice_table(so, pl)
		else:
			for doctype in (PL, DN):
				frappe.db.sql(
					f"UPDATE `tab{doctype}` SET custom_invoice_no = '' WHERE custom_sales_order_id = %s AND custom_invoice_no = %s",
					(so, no),
				)
	log_invoice_sync(so, no, "Success", _("Invoice delinked automatically on approval of {0} ({1})").format(req.name, fref),
		sync_type="Delink")
	return {"sales_order": so, "pick_list": pl, "invoice_no": no, "invoice_pdf": pdf, "reference": fref}


def _clear_dn_invoice(pl):
	for dn in frappe.db.sql_list(
		"SELECT DISTINCT parent FROM `tabDelivery Note Item` WHERE against_pick_list = %s", pl
	):
		frappe.db.set_value(DN, dn, "custom_invoice_no", "", update_modified=False)


def _used_elsewhere(so, pl, invoice_no):
	return any(p.invoice_no == invoice_no for p in _parts(so) if p.pick_list != pl)


def _drop_files(so, file_url):
	for fname in frappe.get_all(
		"File", filters={"file_url": file_url, "attached_to_doctype": SO, "attached_to_name": so}, pluck="name"
	):
		frappe.delete_doc("File", fname, ignore_permissions=True, force=True)


def _clear_invoice_table(so, pl):
	if frappe.db.table_exists("Sales Order Invoice"):
		frappe.db.sql(
			"DELETE FROM `tabSales Order Invoice` WHERE parent = %s AND parenttype = 'Sales Order' AND pick_list = %s",
			(so, pl),
		)


def set_relink_pending(so, pl=None):
	doctype, name = (PL, pl) if pl else (SO, so)
	if frappe.db.has_column(doctype, "custom_invoice_relink_pending"):
		frappe.db.set_value(doctype, name, "custom_invoice_relink_pending", 1, update_modified=False)


def sweep_relinked(sales_orders=None):
	"""Clear Invoice Linking Pending on records whose invoice is linked again, and log it
	(spec 14.3 "Invoice linked again"). Restrictions themselves already read the live linkage."""
	pls = frappe.get_all(
		PL,
		filters={"custom_invoice_relink_pending": 1, **({"custom_sales_order_id": ("in", sales_orders)} if sales_orders else {})},
		fields=["name", "custom_sales_order_id"],
	) if frappe.db.has_column(PL, "custom_invoice_relink_pending") else []
	sos = frappe.get_all(
		SO,
		filters={"custom_invoice_relink_pending": 1, **({"name": ("in", sales_orders)} if sales_orders else {})},
		pluck="name",
	) if frappe.db.has_column(SO, "custom_invoice_relink_pending") else []
	done = 0
	for p in pls:
		if record_invoice_linked(p.custom_sales_order_id, p.name):
			no, _pdf, _f = record_invoice(p.custom_sales_order_id, p.name)
			frappe.db.set_value(PL, p.name, "custom_invoice_relink_pending", 0, update_modified=False)
			_log_relinked(p.custom_sales_order_id, p.name, no)
			done += 1
	for so in sos:
		if record_invoice_linked(so, None):
			no, _pdf, _f = record_invoice(so, None)
			frappe.db.set_value(SO, so, "custom_invoice_relink_pending", 0, update_modified=False)
			_log_relinked(so, None, no)
			done += 1
	return done


def _log_relinked(so, pl, invoice_no):
	logs.activity(
		_("Invoice successfully linked again"),
		reference=(PL, pl) if pl else (SO, so), sales_order=so, pick_list=pl,
		details=_("Linked Invoice Number: {0}").format(invoice_no),
		event_key=f"relinked:{so}:{pl or ''}:{invoice_no}:{now_datetime().strftime('%Y%m%d%H%M')}",
	)


def file_after_insert(doc, method=None):
	"""An invoice PDF attached to an order may complete a pending re-link."""
	if doc.get("attached_to_doctype") == SO and doc.get("attached_to_name"):
		try:
			sweep_relinked([doc.attached_to_name])
		except Exception:
			frappe.log_error(frappe.get_traceback(), "Order request: invoice relink check")


def scheduled_sweep():
	sweep_relinked()


# ── access to invoice files (spec 9.4, 9.5, 9.11) ───────────────────────────
def invoice_record_of_file(file_doc):
	"""(sales order, pick list or None) whose invoice this File is, else None."""
	if file_doc.get("attached_to_doctype") != SO or not file_doc.get("attached_to_name"):
		return None
	so = file_doc.attached_to_name
	url = file_doc.get("file_url") or ""
	if not url:
		return None
	for p in _parts(so):
		if p.invoice_pdf and p.invoice_pdf == url:
			return so, p.pick_list
	own = (frappe.db.get_value(SO, so, "custom_invoice_pdf") or "").strip()
	if own and own == url:
		return so, None
	return None


def invoice_file_allowed(file_doc, user=None):
	rec = invoice_record_of_file(file_doc)
	if not rec:
		return True
	from alpinos.order_requests.restrictions import invoice_visibility

	so, pl = rec
	return invoice_visibility(so, pl, user) == "visible" and not _pdf_blocked(so, pl, user)


def _pdf_blocked(so, pl, user=None):
	from alpinos.order_requests.common import is_accounts
	from alpinos.order_requests.restrictions import blocked

	if is_accounts(user):
		return False
	return bool(blocked("invoice_pdf", PL if pl else SO, pl or so))


def assert_invoice_access(so, pl=None):
	"""Raise for a non-Accounts user while the record's invoice is restricted."""
	if _pdf_blocked(so, pl):
		from alpinos.order_requests.restrictions import DOWNLOAD_MESSAGE

		frappe.throw(DOWNLOAD_MESSAGE, frappe.PermissionError, title=_("Action Restricted"))


def assert_orders_invoice_access(sales_orders):
	"""For bulk invoice downloads: the orders whose invoices may go out, and those left out."""
	ok, left = [], []
	for so in sales_orders or []:
		restricted = False
		for p in _parts(so):
			if _pdf_blocked(so, p.pick_list):
				restricted = True
				break
		(left if restricted else ok).append(so)
	return ok, left
