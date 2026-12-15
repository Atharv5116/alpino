"""Server-side enforcement of the restriction matrix (spec Section 9, 17.17) on the documents
themselves, so the desk forms, the entry pages, the REST API and imports all meet it.

Changes made by an approved request (frappe.flags.order_request_applying) or an approved
cancellation being executed (frappe.flags.order_request_cancelling) pass through.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from alpinos.order_requests import restrictions as RS
from alpinos.order_requests import records as R
from alpinos.order_requests.common import DN, PL, SO, is_accounts

SO_HEAD = ("po_no", "custom_po_number", "shipping_address_name", "shipping_address", "custom_cash_discount",
	"custom_shipping_gstin", "custom_site_name", "custom_shipping_address_text", "place_of_supply", "taxes_and_charges")
SO_ROW = ("item_code", "qty", "rate", "custom_flat_discount", "custom_selling_price", "custom_offer",
	"custom_additional_discount")
PL_HEAD = ("custom_po_no", "custom_transporter", "custom_gate", "custom_dispatch_date")
PL_ROW = ("item_code", "qty", "custom_box")
PL_BATCH = ("custom_batch_code", "batch_no", "custom_mfg_date", "custom_expiry_date")
DN_HEAD = ("custom_transporter_name", "custom_dispatch_date", "vehicle_no")
DN_ROW = ("item_code", "qty")
DN_BATCH = ("batch_no", "custom_batch_code")
DN_LR = ("custom_lr_gr_no",)
DATE_FIELDS = {"custom_dispatch_date"}
INVOICE_FIELDS = {SO: ("custom_invoice_no", "custom_invoice_pdf"), PL: ("custom_invoice_no",), DN: ("custom_invoice_no",)}


def _bypass():
	f = frappe.flags
	return bool(
		f.get("order_request_applying") or f.get("order_request_cancelling") or f.get("in_migrate")
		or f.get("in_install") or f.get("in_patch") or frappe.session.user == "Administrator"
		and f.get("order_request_admin_bypass")
	)


def _norm(field, v):
	if v in (None, ""):
		return None
	if field in DATE_FIELDS:
		try:
			return str(getdate(v))
		except Exception:
			return str(v)
	if isinstance(v, (int, float)):
		return flt(v, 6)
	try:
		return flt(v, 6) if field in ("qty", "custom_box", "rate", "custom_flat_discount", "custom_selling_price",
			"custom_offer", "custom_additional_discount", "custom_cash_discount") else str(v).strip()
	except Exception:
		return str(v).strip()


def _changed_head(doc, before, fields):
	return [f for f in fields if doc.meta.has_field(f) and _norm(f, doc.get(f)) != _norm(f, before.get(f))]


def _changed_rows(doc, before, table, fields):
	"""Fields changed on existing rows, plus 'rows' when a row was added or removed."""
	old = {r.name: r for r in (before.get(table) or [])}
	new = {r.name: r for r in (doc.get(table) or []) if r.name}
	out = set()
	if set(old) != set(new) or any(not r.name for r in (doc.get(table) or [])):
		out.add("rows")
	for name, r in new.items():
		o = old.get(name)
		if o is None:
			continue
		for f in fields:
			if _norm(f, r.get(f)) != _norm(f, o.get(f)):
				out.add(f)
	return out


def _before(doc):
	b = doc.get_doc_before_save()
	if b is None and not doc.is_new() and frappe.db.exists(doc.doctype, doc.name):
		b = frappe.get_doc(doc.doctype, doc.name)
	return b


def _check(action, doctype, name):
	msg = RS.blocked(action, doctype, name)
	if msg:
		frappe.throw(msg, title=_("Action Restricted"))


def _unmask(doc):
	"""Never store the masked invoice placeholder, nor the blank a withheld invoice PDF is shown as."""
	withheld = None
	for f in INVOICE_FIELDS.get(doc.doctype, ()):
		if not doc.meta.has_field(f):
			continue
		if doc.get(f) == RS.MASK:
			doc.set(f, frappe.db.get_value(doc.doctype, doc.name, f) if not doc.is_new() else None)
		elif f.endswith("_pdf") and not doc.get(f) and not doc.is_new() and not is_accounts():
			saved = frappe.db.get_value(doc.doctype, doc.name, f)
			if saved:
				if withheld is None:
					so, pl = R.record_of(doc.doctype, doc.name)
					withheld = bool(so) and RS.invoice_visibility(so, pl) != "visible"
				if withheld:
					doc.set(f, saved)
	if doc.doctype == SO:
		saved = {r.name: r for r in frappe.get_all("Sales Order Invoice", filters={"parent": doc.name},
			fields=["name", "invoice_no", "invoice_pdf"])} if not doc.is_new() else {}
		for r in doc.get("custom_invoices") or []:
			for f in ("invoice_no", "invoice_pdf"):
				if r.get(f) == RS.MASK or (f == "invoice_pdf" and r.get(f) == ""):
					if r.name in saved:
						r.set(f, saved[r.name].get(f))


# ── Sales Order ─────────────────────────────────────────────────────────────
def sales_order_before_update_after_submit(doc, method=None):
	_unmask(doc)
	if _bypass():
		return
	before = _before(doc)
	if before is None:
		return
	if _changed_head(doc, before, SO_HEAD) or _changed_rows(doc, before, "items", SO_ROW):
		_check("modify", SO, doc.name)


# ── Pick List ───────────────────────────────────────────────────────────────
def _pl_diff(doc, before):
	head = _changed_head(doc, before, PL_HEAD)
	rows = _changed_rows(doc, before, "locations", PL_ROW + PL_BATCH)
	modify = bool(head or (rows & set(PL_ROW + ("rows",))))
	batch = bool(rows & set(PL_BATCH))
	return modify, batch


def pick_list_validate(doc, method=None):
	_unmask(doc)
	if _bypass():
		return
	so = doc.get("custom_sales_order_id") or R.sales_order_of(PL, doc.name) if not doc.is_new() else doc.get("custom_sales_order_id")
	if doc.is_new() or not frappe.db.exists(PL, doc.name):
		if not so:
			so = next((r.sales_order for r in doc.get("locations") or [] if r.get("sales_order")), None)
		if so:
			_check("create_pl", SO, so)
		return
	before = _before(doc)
	if before is None:
		return
	modify, batch = _pl_diff(doc, before)
	if modify:
		_check("modify", PL, doc.name)
	if batch:
		_check("batch", PL, doc.name)


def pick_list_before_submit(doc, method=None):
	if _bypass():
		return
	_check("create_pl", PL, doc.name)


def pick_list_before_update_after_submit(doc, method=None):
	_unmask(doc)
	if _bypass():
		return
	before = _before(doc)
	if before is None:
		return
	modify, batch = _pl_diff(doc, before)
	if modify:
		_check("modify", PL, doc.name)
	if batch:
		_check("batch", PL, doc.name)


def assert_pick_list_page_save(name, header, items):
	"""The Pick List page writes straight to the database (no document hook sees it): the same
	checks, on what it is about to write."""
	doc = frappe.get_doc(PL, name)
	if cint(doc.docstatus) == 2:
		# spec 9.9: refused before anything is written, not by the submit that follows
		frappe.throw(_("This Pick List is cancelled and can no longer be changed."), title=_("Action Restricted"))
	if _bypass():
		return
	header = header or {}
	modify = any(
		f in header and _norm(f, header.get(f)) != _norm(f, doc.get(f)) for f in PL_HEAD
	)
	batch = False
	rows = {r.name: r for r in doc.locations}
	for it in items or []:
		r = rows.get(it.get("name"))
		if r is None:
			continue
		if "qty" in it and _norm("qty", it.get("qty")) != _norm("qty", r.qty):
			modify = True
		if "custom_box" in it and _norm("custom_box", it.get("custom_box")) != _norm("custom_box", r.custom_box):
			modify = True
		code = it.get("custom_batch_code") or it.get("batch_no")
		if code is not None and _norm("custom_batch_code", code) != _norm("custom_batch_code", r.custom_batch_code):
			batch = True
	if modify:
		_check("modify", PL, name)
	if batch:
		_check("batch", PL, name)


# ── Delivery Note ───────────────────────────────────────────────────────────
def _dn_diff(doc, before):
	head = _changed_head(doc, before, DN_HEAD)
	lr = _changed_head(doc, before, DN_LR)
	rows = _changed_rows(doc, before, "items", DN_ROW + DN_BATCH)
	modify = bool(head or (rows & set(DN_ROW + ("rows",))))
	return modify, bool(lr), bool(rows & set(DN_BATCH))


def _dn_pick_list(doc):
	return next((r.against_pick_list for r in doc.get("items") or [] if r.get("against_pick_list")), None)


def delivery_note_validate(doc, method=None):
	_unmask(doc)
	if _bypass() or cint(doc.get("is_return")):
		return
	if doc.is_new() or doc.flags.get("order_request_creating") or not frappe.db.exists(DN, doc.name):
		pl = _dn_pick_list(doc)
		if pl:
			_check("create_dn", PL, pl)
		else:
			so = doc.get("custom_sales_order_id") or next(
				(r.against_sales_order for r in doc.get("items") or [] if r.get("against_sales_order")), None)
			if so:
				_check("create_dn", SO, so)
		return
	before = _before(doc)
	if before is None:
		return
	modify, lr, batch = _dn_diff(doc, before)
	if modify:
		_check("modify", DN, doc.name)
	if lr:
		_check("lr", DN, doc.name)
	if batch:
		_check("batch", DN, doc.name)


def delivery_note_before_submit(doc, method=None):
	if _bypass() or cint(doc.get("is_return")):
		return
	_check("submit_dn", DN, doc.name)


def delivery_note_before_update_after_submit(doc, method=None):
	_unmask(doc)
	if _bypass():
		return
	before = _before(doc)
	if before is None:
		return
	modify, lr, batch = _dn_diff(doc, before)
	if modify:
		_check("modify", DN, doc.name)
	if lr:
		_check("lr", DN, doc.name)
	if batch:
		_check("batch", DN, doc.name)


def delivery_note_on_trash(doc, method=None):
	"""Deleting a Draft Delivery Note is its cancellation (spec 7.7.3): needs approval once locked."""
	if _bypass() or cint(doc.docstatus) != 0 or cint(doc.get("is_return")):
		return
	_check("cancel", DN, doc.name)


# ── cancellation (spec 7, 9.3 "Direct document cancellation without approval") ──
def before_cancel(doc, method=None):
	if doc.doctype == DN and cint(doc.get("is_return")):
		return
	ctx = frappe.flags.get("order_request_cancelling")
	if ctx and tuple(ctx[:2]) == (doc.doctype, doc.name):
		return
	if frappe.flags.get("in_migrate") or frappe.flags.get("in_patch"):
		return
	from alpinos.order_requests import cancellation as C

	req = C.covering(doc.doctype, doc.name)
	if req:
		try:
			C.assert_executable(req, doc.doctype, doc.name)
		except C.Invalid as e:
			frappe.throw(str(e), title=_("Cancellation"))
		return
	_check("cancel", doc.doctype, doc.name)


def on_cancel(doc, method=None):
	if doc.doctype == DN and cint(doc.get("is_return")):
		return
	from alpinos.order_requests import cancellation as C

	C.document_cancelled(doc, method)


# ── downloads (spec 9.4) ────────────────────────────────────────────────────
def before_print(doc, method=None, print_settings=None):
	if frappe.session.user == "Administrator" or doc.doctype not in (SO, PL, DN) or doc.is_new():
		return
	msg = RS.blocked("download", doc.doctype, doc.name)
	if msg:
		frappe.throw(msg, frappe.PermissionError, title=_("Action Restricted"))


# ── invoice masking on the desk forms (spec 9.5) ────────────────────────────
def onload(doc, method=None):
	if doc.doctype not in (SO, PL, DN) or doc.is_new():
		return
	try:
		so, pl = R.record_of(doc.doctype, doc.name)
		if not so:
			return
		ev = RS.evaluate(doc.doctype, doc.name)
		doc.set_onload("order_request", {"stage": ev.stage, "message": ev.message, "requests": ev.requests})
		if is_accounts():
			return
		vis = RS.invoice_visibility(so, pl)
		if vis == "visible":
			return
		shown = RS.MASK if vis == "masked" else ""
		for f in INVOICE_FIELDS.get(doc.doctype, ()):
			if doc.get(f):
				doc.set(f, "" if f.endswith("_pdf") else shown)
		if doc.doctype == SO:
			for r in doc.get("custom_invoices") or []:
				r_vis = RS.invoice_visibility(so, r.get("pick_list") or None) if r.get("pick_list") else vis
				if r_vis != "visible":
					if r.invoice_no:
						r.invoice_no = RS.MASK if r_vis == "masked" else ""
					r.invoice_pdf = ""
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Order request: form onload")


# ── Post Dispatch keeps a copy of the order's invoice number (spec 9.5) ──────
def _post_dispatch_record(doc):
	so = doc.get("sales_order")
	pl = R.pick_list_of_delivery_note(doc.delivery_note) if doc.get("delivery_note") else None
	return so, pl


def post_dispatch_onload(doc, method=None):
	if doc.is_new() or is_accounts() or not doc.get("invoice_no"):
		return
	try:
		so, pl = _post_dispatch_record(doc)
		if so and so in RS._touched_orders([so]):
			vis = RS.invoice_visibility(so, pl)
			if vis != "visible":
				doc.invoice_no = RS.MASK if vis == "masked" else ""
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Order request: Post Dispatch onload")


def post_dispatch_validate(doc, method=None):
	if not doc.is_new() and doc.get("invoice_no") in (RS.MASK, "") and frappe.db.exists(doc.doctype, doc.name):
		saved = frappe.db.get_value(doc.doctype, doc.name, "invoice_no")
		if saved and (doc.invoice_no == RS.MASK or not is_accounts()):
			doc.invoice_no = saved


# ── invoice files (spec 9.4, 9.5, 17.17: direct attachment links) ───────────
def _file_base():
	from frappe.core.doctype.file.file import File

	return File


class GuardedFile(_file_base()):
	def is_downloadable(self):
		if not super().is_downloadable():
			return False
		try:
			from alpinos.order_requests.invoices import invoice_file_allowed

			return invoice_file_allowed(self)
		except Exception:
			frappe.log_error(frappe.get_traceback(), "Order request: invoice file check")
			return True
