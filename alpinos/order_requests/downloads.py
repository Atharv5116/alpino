"""Document and invoice downloads under a request (spec 9.4): a restricted record is left out
of a bulk download and the user is told which; a single restricted download is refused."""

import frappe
from frappe import _

from alpinos.order_requests import restrictions as RS


def doc_allowed(doctype, name):
	return not RS.blocked("download", doctype, name)


def pick_list_of_url(so, file_url):
	"""The Pick List whose invoice this PDF is (None: the order's own / first part)."""
	from alpinos.partial_po_ref import order_parts

	url = (file_url or "").strip()
	if not url:
		return None
	for p in order_parts(so):
		if p.invoice_pdf and p.invoice_pdf == url:
			return p.pick_list
	return None


def invoice_allowed(so, file_url):
	from alpinos.order_requests.invoices import _pdf_blocked

	pl = pick_list_of_url(so, file_url)
	if not pl:
		pls = RS.R.pick_lists(so)
		pl = pls[0].name if pls else None
	return not _pdf_blocked(so, pl)


def message(refs):
	return RS.DOWNLOAD_MESSAGE + " " + _("Not included: {0}").format(", ".join(dict.fromkeys(refs)))


def note(refs):
	if refs:
		frappe.msgprint(message(refs), title=_("Some records were left out"), indicator="orange")


def refuse_all(refs):
	frappe.throw(message(refs), frappe.PermissionError, title=_("Action Restricted"))
