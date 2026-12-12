# Copyright (c) 2026, Alpinos and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class AlpinoInvoiceDownload(Document):
	pass


def has_invoice_no():
	"""The Invoice No column exists (it came with the per-invoice log, 12 Dec 2026)."""
	return frappe.db.has_column("Alpino Invoice Download", "invoice_no")


def log(sales_order: str, user: str | None = None, invoice_no: str | None = None) -> None:
	"""Record that `user` has downloaded `invoice_no` of this Sales Order.

	An order dispatched in parts has one invoice per part, so a download is recorded per
	invoice: taking Part 1's invoice no longer hides Part 2's from the Pending Invoice
	Downloads list (SOR-2627-07969, 12 Dec 2026). A row without an invoice number was made
	before that and stands for the order's own invoice (Part 1's) only.

	Idempotent: a second download of the same invoice by the same user doesn't add a row,
	and a failure here must never break the download itself."""
	user = user or frappe.session.user
	if not sales_order or not user or user == "Guest":
		return
	invoice_no = (invoice_no or "").strip()
	try:
		filters = {"sales_order": sales_order, "user": user}
		values = {}
		if has_invoice_no():
			filters["invoice_no"] = invoice_no if invoice_no else ("is", "not set")
			values["invoice_no"] = invoice_no
		if frappe.db.exists("Alpino Invoice Download", filters):
			return
		doc = frappe.get_doc({
			"doctype": "Alpino Invoice Download",
			"sales_order": sales_order,
			"user": user,
			"downloaded_on": frappe.utils.now_datetime(),
			**values,
		})
		doc.flags.ignore_permissions = True
		doc.insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "alpinos.invoice_download_log")
