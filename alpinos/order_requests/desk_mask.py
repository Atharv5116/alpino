"""Spec 9.5 on the standard list / report view and its Export.

While a request is pending an invoice number is masked (and the PDF withheld) for everyone but
Accounts, "including report exports or alternative pages". The custom pages mask their own rows;
this covers Frappe's list / report view (frappe.desk.reportview.get / get_list) and its Export
(frappe.desk.reportview.export_query) for the documents that carry an invoice number.

Rows are masked by VALUE: the invoice numbers / PDF links currently restricted for the user are
worked out once per request (only orders with an unresolved request or a pending relink can have
any, so the set is small), and those values are replaced in the invoice columns only.
"""

import re

import frappe
from frappe.desk import reportview as RV
from frappe.model.db_query import DatabaseQuery

from alpinos.order_requests import records as R
from alpinos.order_requests import restrictions as RS
from alpinos.order_requests.common import DN, PL, REQUEST, SO, UNRESOLVED, is_accounts

FIELDS = {
	SO: ("custom_invoice_no", "custom_invoice_pdf"),
	PL: ("custom_invoice_no",),
	DN: ("custom_invoice_no",),
	"Post Dispatch": ("invoice_no",),
}
_FLAG = "order_request_export_mask"


def restricted_values(user=None):
	"""{value: replacement} of every invoice number / PDF link the user may not see now."""
	cache = frappe.local.flags.setdefault("order_request_restricted_values", {})
	user = user or frappe.session.user
	if user in cache:
		return cache[user]
	out = {}
	if not is_accounts(user) and frappe.db.table_exists(REQUEST):
		orders = set(frappe.get_all(REQUEST, filters={"request_status": ("in", UNRESOLVED)}, pluck="sales_order", distinct=True))
		if frappe.db.has_column(SO, "custom_invoice_relink_pending"):
			orders |= set(frappe.get_all(SO, filters={"custom_invoice_relink_pending": 1, "docstatus": ("<", 2)}, pluck="name"))
		if frappe.db.has_column(PL, "custom_invoice_relink_pending"):
			orders |= set(frappe.get_all(PL, filters={"custom_invoice_relink_pending": 1, "docstatus": ("<", 2)},
				pluck="custom_sales_order_id"))
		for so in filter(None, orders):
			_collect(so, user, out)
	cache[user] = out
	return out


def _collect(so, user, out):
	order = frappe.db.get_value(SO, so, ["custom_invoice_no", "custom_invoice_pdf"], as_dict=True) or {}
	pls = R.pick_lists(so)
	for i, (_so, pl) in enumerate(R.records_of_order(so)):
		vis = RS.invoice_visibility(so, pl, user)
		if vis == "visible":
			continue
		shown = RS.MASK if vis == "masked" else ""
		numbers = set()
		if i == 0:
			numbers.add(order.get("custom_invoice_no"))
			if order.get("custom_invoice_pdf"):
				out[order["custom_invoice_pdf"]] = ""
		if pl:
			numbers.add(next((p.custom_invoice_no for p in pls if p.name == pl), None))
			for dn in R.delivery_notes_of_pick_list(pl):
				numbers.add(frappe.db.get_value(DN, dn, "custom_invoice_no"))
		for n in numbers:
			if n and str(n).strip():
				out[n] = shown


def _fieldname(expr):
	"""custom_invoice_no for "`tabSales Order`.`custom_invoice_no`", "x as y" -> y."""
	expr = str(expr or "").strip()
	m = re.search(r"\s+as\s+`?([\w]+)`?\s*$", expr, flags=re.I)
	if m:
		return m.group(1)
	return expr.replace("`", "").split(".")[-1].strip()


def _applies(doctype):
	"""Cheap checks first: the restricted values are only worked out for a list that shows them."""
	return doctype in FIELDS and not is_accounts()


def _mask_value(v, values):
	return values.get(v, v) if isinstance(v, str) else v


def _mask_dict_rows(rows, doctype):
	cols = [f for f in FIELDS[doctype] if rows and f in rows[0]]
	values = restricted_values() if cols else {}
	if not values:
		return
	for r in rows:
		for f in cols:
			if f in r:
				r[f] = _mask_value(r[f], values)


def _mask_list_rows(rows, keys, doctype):
	idx = [i for i, k in enumerate(keys) if _fieldname(k) in FIELDS[doctype]]
	values = restricted_values() if idx else {}
	if not values:
		return rows
	out = []
	for r in rows:
		r = list(r)
		for i in idx:
			if i < len(r):
				r[i] = _mask_value(r[i], values)
		out.append(r)
	return out


@frappe.whitelist()
@frappe.read_only()
def get():
	doctype = frappe.form_dict.get("doctype")
	data = RV.get()
	if isinstance(data, dict) and data.get("keys") and _applies(doctype):
		data["values"] = _mask_list_rows(data.get("values") or [], data["keys"], doctype)
	return data


@frappe.whitelist()
@frappe.read_only()
def get_list():
	doctype = frappe.form_dict.get("doctype")
	data = RV.get_list()
	if data and _applies(doctype):
		if isinstance(data[0], dict):
			_mask_dict_rows(data, doctype)
		else:
			fields = frappe.parse_json(frappe.form_dict.get("fields") or "[]") or []
			data = _mask_list_rows(data, fields, doctype)
	return data


class _MaskingQuery(DatabaseQuery):
	"""The export's query, masking its invoice columns while this request's export asks for it."""

	def execute(self, *args, **kwargs):
		result = super().execute(*args, **kwargs)
		if frappe.local.flags.get(_FLAG) != self.doctype or not result:
			return result
		if isinstance(result[0], dict):
			_mask_dict_rows(result, self.doctype)
			return result
		return _mask_list_rows(result, self.fields or [], self.doctype)


@frappe.whitelist()
@frappe.read_only()
def export_query():
	doctype = frappe.form_dict.get("doctype")
	if not _applies(doctype) or not restricted_values():
		return RV.export_query()
	# _export_query builds its query from this module attribute; the subclass is inert unless the
	# flag of the current request names its doctype, so other requests are unaffected
	if RV.DatabaseQuery is not _MaskingQuery:
		RV.DatabaseQuery = _MaskingQuery
	# a background export runs later in a worker, outside this request: run it here instead
	frappe.form_dict.pop("export_in_background", None)
	frappe.local.flags[_FLAG] = doctype
	try:
		return RV.export_query()
	finally:
		frappe.local.flags.pop(_FLAG, None)
