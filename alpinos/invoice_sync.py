"""Invoice PDF integration (spec §5), driven from the Invoice Sync page.

Download the Accounts Format report as Excel, fill in the Invoice No per Sales Order and
re-upload; process_invoice_excel stores the number on each order and, when Drive is
configured, fetches and attaches the matching PDF (filename == Invoice No) from the
<root>/<Month> folder. Google libs are lazy-imported, so setting the invoice number
works even without Drive configured.
"""

import io
import json
import re

import frappe
from frappe import _
from frappe.utils import getdate

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
SO_ID_HEADER = "Sales Order Id"
INVOICE_HEADER = "Invoice No"
# Changes(HP) #83: an empty file on Drive is not attached as the invoice
ZERO_KB_MESSAGE = (
	"Couldn’t fetch the invoice because its file size is 0 KB on Google Drive. "
	"Kindly check the invoice file and upload the Excel file again."
)


#: The digits at the end of whatever the cell holds.
_TRAILING_DIGITS = re.compile(r"(\d+)\s*$")


def invoice_number(raw):
	"""The Invoice No to store, from whatever the Excel cell holds.

	Reported 09-10: nobody could upload a sheet once the series reached 10000. This took
	the last FOUR characters of the cell -- fine while every invoice was four digits, but
	"10000" became "0000" and "10001" became "0001". The sheet still uploaded; it wrote the
	wrong number onto every order and then looked for a PDF named after it, which is why it
	read as a failed upload. Worse than failing: "10001" -> "0001" can land on a number that
	already belongs to a real invoice.

	The intent behind the four was to drop a prefix ("abcd4567" -> "4567"), so that is what
	is done now -- the trailing run of digits, whatever its width:

	    "9863"            -> "9863"        unchanged, the old common case
	    "10000"           -> "10000"       was "0000"
	    "abcd4567"        -> "4567"        the prefix case the four was for
	    "6057.pdf"        -> "6057"        the cell holds the file name (#42.3)
	    "AHF/26-27/10234" -> "10234"       the number as the report displays it
	    "6057A"           -> "6057A"       no trailing digits: kept as typed, not mangled
	"""
	text = (raw or "").strip()
	if not text:
		return ""
	# The cell holds the PDF's file name (Changes(HP) #42.3).
	text = re.sub(r"[.]pdf$", "", text, flags=re.I).strip()
	# Excel hands a whole number back as 10000, but can hand it back as "10000.0". Without
	# this the match below would take the single "0" after the point.
	text = re.sub(r"[.]0+$", "", text).strip()
	if not text:
		return ""
	if text.isdigit():
		return text
	m = _TRAILING_DIGITS.search(text)
	# Nothing numeric to find means the number is not a number; keep what was typed rather
	# than dropping the row or storing a slice of it.
	return m.group(1) if m else text


# ── config / auth ───────────────────────────────────────────────────────────
def _settings():
	return frappe.get_single("Invoice Sync Settings")


def _drive_enabled(s):
	return bool(s.get("enabled") and s.get("service_account_json") and s.get("drive_root_folder_id"))


def _drive_service(s):
	raw = (s.get("service_account_json") or "").strip()
	try:
		info = json.loads(raw)
	except Exception:
		frappe.throw(_("Service Account JSON in Invoice Sync Settings is not valid JSON."))
	try:
		from google.oauth2 import service_account
		from googleapiclient.discovery import build
	except ImportError:
		frappe.throw(_("Google libraries missing. Run: bench pip install google-api-python-client google-auth"))
	creds = service_account.Credentials.from_service_account_info(info, scopes=DRIVE_SCOPES)
	return build("drive", "v3", credentials=creds, cache_discovery=False)


def _month_label(d):
	return getdate(d).strftime("%B")  # e.g. "June"


# ── report rows (shared by the page table + the Excel download) ──────────────
def _report(from_date, to_date, channel=None, customer=None, customer_type=None, revised_only=None):
	from alpinos.alpinos_development.report.accounts_format_report.accounts_format_report import execute

	filters = {"from_date": from_date, "to_date": to_date}
	if frappe.utils.cint(revised_only):
		filters["revised_only"] = 1
	if channel:
		filters["channel"] = channel
	if customer:
		filters["customer"] = customer
	if customer_type:
		filters["customer_type"] = customer_type
	return execute(filters)


@frappe.whitelist()
def get_report_rows(from_date, to_date, channel=None, customer=None, customer_type=None, revised_only=None):
	"""Columns + data for the Invoice Sync page table (same content as the Accounts Format report)."""
	columns, data = _report(from_date, to_date, channel, customer, customer_type, revised_only)
	return {"columns": columns, "data": data}


@frappe.whitelist()
def download_report_excel(from_date, to_date, channel=None, customer=None, customer_type=None, revised_only=None):
	"""Stream the Accounts Format rows as an .xlsx (Invoice No column left blank to fill in)."""
	from frappe.utils.xlsxutils import make_xlsx

	# Change & Cancellation spec 12.8: records with an unresolved request stay out of the file
	frappe.flags.afr_exporting = True
	columns, data = _report(from_date, to_date, channel, customer, customer_type, revised_only)
	# Changes(HP) #110: this export is logged per row (same transaction as the file), and the
	# file shows it in Accounts Format Exported At
	from alpinos.afr_export import record_export

	record_export(data, "Invoice Sync")
	headers = [c["label"] for c in columns]
	fieldnames = [c["fieldname"] for c in columns]
	rows = [headers]
	for d in data:
		rows.append([d.get(fn) if d.get(fn) is not None else "" for fn in fieldnames])

	xlsx = make_xlsx(rows, "Accounts Format")
	frappe.response["filename"] = f"Accounts_Format_{from_date}_{to_date}.xlsx"
	frappe.response["filecontent"] = xlsx.getvalue()
	frappe.response["type"] = "binary"


# ── upload + process ────────────────────────────────────────────────────────
def _set_invoice_no_retry(so_id, invoice_no, attempts=3, doctype="Sales Order"):
	"""Write the SO's (or a Pick List's) invoice no in its own short transaction, retrying on a
	row-lock timeout (1205) so one busy order doesn't fail the upload. Returns True on success."""
	import time

	for i in range(attempts):
		try:
			frappe.db.set_value(doctype, so_id, "custom_invoice_no", invoice_no, update_modified=False)
			frappe.db.commit()
			return True
		except Exception:
			frappe.db.rollback()
			if i < attempts - 1:
				time.sleep(0.4 * (i + 1))
	return False


@frappe.whitelist()
def process_invoice_excel(file_url):
	"""Parse the uploaded Excel (Sales Order Id + Invoice No), store the invoice number on each
	Sales Order and, when Drive is configured, fetch & attach the matching invoice PDF."""
	if not file_url:
		frappe.throw(_("No file provided."))
	try:
		import openpyxl
	except ImportError:
		frappe.throw(_("openpyxl is required to read the uploaded Excel."))

	content = _file_content(file_url)
	wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
	ws = wb.active

	rows = list(ws.iter_rows(values_only=True))
	if not rows:
		frappe.throw(_("The uploaded sheet is empty."))
	header = [str(h).strip() if h is not None else "" for h in rows[0]]
	try:
		so_idx = header.index(SO_ID_HEADER)
		inv_idx = header.index(INVOICE_HEADER)
	except ValueError:
		frappe.throw(_("The sheet must have '{0}' and '{1}' columns.").format(SO_ID_HEADER, INVOICE_HEADER))

	# Collapse to one Invoice No per Sales Order (line-level rows repeat the SO).
	mapping = {}
	for r in rows[1:]:
		if len(r) <= so_idx:
			continue
		so_id = str(r[so_idx]).strip() if r[so_idx] is not None else ""
		invoice = str(r[inv_idx]).strip() if len(r) > inv_idx and r[inv_idx] is not None else ""
		invoice = invoice_number(invoice)
		if so_id and invoice:
			mapping[so_id] = invoice

	if not mapping:
		frappe.throw(_("No valid Sales Order / Invoice rows found in the sheet."))

	# Process in the background; a large sheet with a per-SO Drive fetch would otherwise
	# exceed the gateway timeout (504). Results land in the Invoice Sync Log.
	frappe.enqueue(
		"alpinos.invoice_sync._run_invoice_sync",
		queue="long",
		timeout=3600,
		mapping=mapping,
		enqueue_after_commit=True,
	)
	return {
		"queued": True,
		"count": len(mapping),
		"message": _(
			"Syncing {0} invoice(s) in the background. Check the Invoice Sync Log for results."
		).format(len(mapping)),
	}


def _run_invoice_sync(mapping):
	"""Background worker: store each invoice number and, when Drive is configured, fetch
	and attach the PDF. Every outcome is written to the Invoice Sync Log."""
	s = _settings()
	drive = None
	if _drive_enabled(s):
		drive = _drive_service(s)
	ext = s.get("pdf_extension") or ".pdf"
	folder_cache = {}

	from alpinos.alpinos_development.doctype.invoice_sync_log.invoice_sync_log import log_invoice_sync
	from alpinos.company_scope.helpers import scope_companies

	# The job runs as the uploader: only orders of the companies they work in are stamped.
	companies = scope_companies("Sales Order", narrow=False)

	from alpinos import partial_po_ref as PO

	updated, fetched, missing, skipped = 0, 0, [], []
	for ref, invoice_no in mapping.items():
		# Changes(HP) #125: "SOR-.../2" is part 2 of a Partial PO order, the reference the
		# Accounts Format Report gave that Pick List; it is logged against the order itself
		so_id, part = PO.parse(ref)
		so_company = frappe.db.get_value("Sales Order", so_id, "company")
		if not so_company:
			skipped.append(f"{so_id} (not found)")
			log_invoice_sync(so_id, invoice_no, "Failed", "Sales Order not found")
			frappe.db.commit()
			continue
		if companies is not None and so_company not in companies:
			skipped.append(f"{so_id} (another company)")
			log_invoice_sync(so_id, invoice_no, "Failed", "Sales Order belongs to a company you do not work in")
			frappe.db.commit()
			continue
		numbers = PO.part_numbers(so_id)
		pick_list = PO.pick_list_of(so_id, part) if numbers else None
		if part > 1 and not pick_list:
			skipped.append(f"{ref} (no part {part})")
			log_invoice_sync(so_id, invoice_no, "Failed", f"{ref}: this Sales Order has no Partial PO part {part}")
			frappe.db.commit()
			continue
		if pick_list and not _set_invoice_no_retry(pick_list, invoice_no, doctype="Pick List"):
			skipped.append(f"{ref} (locked)")
			log_invoice_sync(so_id, invoice_no, "Failed", f"{ref}: Pick List {pick_list} was locked — try again")
			frappe.db.commit()
			continue
		if part > 1:
			# a later part: its invoice is the Pick List's; the order keeps its own number and PDF
			updated += 1
			if not drive:
				log_invoice_sync(so_id, invoice_no, "Failed", f"{ref} (Pick List {pick_list}): Invoice Drive sync not configured")
				frappe.db.commit()
				continue
			from alpinos.sales_order_invoices import attached_invoice_pdf

			if attached_invoice_pdf(so_id, invoice_no):
				log_invoice_sync(so_id, invoice_no, "Success", f"{ref} (Pick List {pick_list}): Invoice PDF already present")
				frappe.db.commit()
				continue
			part_date = frappe.db.get_value("Pick List", pick_list, "custom_dispatch_date")
			fetched_url, err = _fetch_invoice_pdf(drive, s, so_id, invoice_no, folder_cache, ext, dispatch_date=part_date, set_on_order=False)
			if err:
				missing.append(f"{invoice_no} ({err})")
				log_invoice_sync(so_id, invoice_no, "Failed", f"{ref} (Pick List {pick_list}): {err}")
			else:
				fetched += 1
				log_invoice_sync(so_id, invoice_no, "Success", f"{ref} (Pick List {pick_list})")
			frappe.db.commit()
			continue
		# Each SO update is its own short transaction, so the row lock isn't held during
		# the slow Drive fetch below (this caused 1205 lock-wait timeouts on bulk uploads).
		if not _set_invoice_no_retry(so_id, invoice_no):
			skipped.append(f"{so_id} (locked)")
			log_invoice_sync(so_id, invoice_no, "Failed", "Sales Order was locked — try again")
			frappe.db.commit()
			continue
		updated += 1

		if not drive:
			log_invoice_sync(so_id, invoice_no, "Failed", "Invoice Drive sync not configured")
			frappe.db.commit()
			continue
		if frappe.db.get_value("Sales Order", so_id, "custom_invoice_pdf"):
			log_invoice_sync(so_id, invoice_no, "Success", "Invoice PDF already present")
			frappe.db.commit()
			continue
		# Slow network fetch; no SO row lock is held here.
		fetched_url, err = _fetch_invoice_pdf(drive, s, so_id, invoice_no, folder_cache, ext)
		if err:
			missing.append(f"{invoice_no} ({err})")
			log_invoice_sync(so_id, invoice_no, "Failed", err)
			frappe.db.commit()
			continue
		fetched += 1
		log_invoice_sync(so_id, invoice_no, "Success")
		frappe.db.commit()

	frappe.db.commit()
	return {
		"invoices_mapped": updated,
		"pdfs_fetched": fetched,
		"drive_configured": bool(drive),
		"missing": missing,
		"skipped": skipped,
	}


def _part_one_days(so_id):
	"""The days to look for the order's own (Part 1) invoice under: its first Pick List's
	dispatch date, then the order's.

	Partial PO (12 Dec 2026): once part 1 ships short the order's date moves on to the
	plan for the rest, which can be next month, while part 1's invoice is filed under the
	month part 1 went out. For an order in one part both are the same day."""
	first = frappe.get_all(
		"Pick List",
		filters={"custom_sales_order_id": so_id, "docstatus": 1},
		fields=["custom_dispatch_date"],
		order_by="creation asc, name asc",
		limit=1,
	)
	days = [first[0].custom_dispatch_date] if first else []
	return days + [frappe.db.get_value("Sales Order", so_id, "custom_dispatch_date")]


def _fetch_invoice_pdf(drive, s, so_id, invoice_no, folder_cache, ext=None, dispatch_date=None, set_on_order=True):
	"""Find the invoice PDF (filename == invoice_no) and attach it to the Sales Order's
	custom_invoice_pdf. Returns (file_url, error) with error set when the folder/PDF isn't found.

	A later Partial PO part (Changes(HP) #125) passes its Pick List's dispatch date and
	set_on_order=False: the PDF is attached to the order, which keeps its own invoice PDF."""
	ext = ext or (s.get("pdf_extension") or ".pdf")
	# Invoices are filed by the month they were dispatched in, not the month the order
	# was raised — an order taken in one month and dispatched in the next lives in the
	# later folder.
	months = []
	for day in ([dispatch_date] if dispatch_date else _part_one_days(so_id)):
		month = _month_label(day) if day else None
		if month and month not in months:
			months.append(month)
	if not months:
		return None, "Sales Order has no dispatch date"
	file_id, err = None, None
	for month in months:
		folder = _resolve_month_folder(drive, s.drive_root_folder_id, s.get("fy_label") or "", month, folder_cache)
		if not folder:
			err = err or f"folder {s.get('fy_label') or ''}/{month} not found"
			continue
		file_id = _find_file(drive, folder, invoice_no, ext)
		if file_id:
			break
		err = err or "PDF not found"
	if not file_id:
		return None, err
	if _file_size(drive, file_id) == 0:
		return None, _(ZERO_KB_MESSAGE)
	content = _download(drive, file_id)
	if not content:
		return None, _(ZERO_KB_MESSAGE)
	from frappe.utils.file_manager import save_file

	f = save_file(f"{invoice_no}{ext}", content, "Sales Order", so_id, is_private=1)
	if set_on_order:
		frappe.db.set_value("Sales Order", so_id, "custom_invoice_pdf", f.file_url, update_modified=False)
	return f.file_url, None


# Roles allowed to resync an invoice PDF on a Sales Order (accounts feature).
_INVOICE_RESYNC_ROLES = {"Accounts User", "Accounts Manager", "System Manager"}


def can_resync_invoices():
	"""True when the current user holds a role permitted to resync invoice PDFs."""
	return bool(_INVOICE_RESYNC_ROLES & set(frappe.get_roles()))


def _assert_resync_companies(sales_orders):
	"""The resync role must be held in each order's company (company-wise roles)."""
	from alpinos.company_scope.helpers import has_company_role

	companies = dict(
		frappe.get_all("Sales Order", filters={"name": ["in", list(sales_orders)]}, fields=["name", "company"], as_list=True)
	)
	refused = [so for so in sales_orders if so in companies and not has_company_role(_INVOICE_RESYNC_ROLES, companies[so])]
	if refused:
		frappe.throw(
			_("You are not permitted to resync invoice PDFs of {0}.").format(", ".join(refused[:5])),
			frappe.PermissionError,
		)


#: Above this many orders the work goes to a background job instead of the request.
#: One order is a couple of seconds; the gateway gives up long before a full selection is
#: through, so anything that is not a quick handful is queued.
RESYNC_INLINE_LIMIT = 3


@frappe.whitelist()
def resync_invoices_bulk(sales_orders):
	"""Resync invoice PDFs for many Sales Orders.

	A small selection runs inline and returns its results. A larger one is queued, exactly
	as process_invoice_excel already does, because the same per-order Drive fetch is behind
	both: building the Drive client, resolving <root>/<FY>/<Month>, searching, downloading.
	Serially, for a whole selection, that passes the gateway timeout and the user sees a 504
	while the job is in fact still running -- which is what was reported.
	"""
	import json

	if isinstance(sales_orders, str):
		sales_orders = json.loads(sales_orders)
	if not (_INVOICE_RESYNC_ROLES & set(frappe.get_roles())):
		frappe.throw(_("You are not permitted to resync invoice PDFs."), frappe.PermissionError)
	if not sales_orders:
		frappe.throw(_("No Sales Orders selected."))
	_assert_resync_companies(sales_orders)

	if len(sales_orders) > RESYNC_INLINE_LIMIT:
		frappe.enqueue(
			"alpinos.invoice_sync._run_resync_bulk",
			queue="long",
			timeout=3600,
			sales_orders=sales_orders,
			enqueue_after_commit=True,
		)
		return {
			"ok": True,
			"queued": True,
			"count": len(sales_orders),
			"message": _(
				"Resyncing {0} invoice(s) in the background. Check the Invoice Sync Log for results."
			).format(len(sales_orders)),
		}

	out = _run_resync_bulk(sales_orders)
	out["queued"] = False
	return out


def _run_resync_bulk(sales_orders):
	"""Resync a batch, sharing one Drive client and one folder cache across it.

	resync_invoice_pdf builds its own Drive service and passes an EMPTY folder cache, which
	is right for one order and wasteful for fifty: every order rebuilt the client and
	re-resolved the same month folder over the network. Shared here, so a batch costs one
	client and one folder lookup per month rather than per order.
	"""
	from alpinos.alpinos_development.doctype.invoice_sync_log.invoice_sync_log import log_invoice_sync

	s = _settings()
	if not _drive_enabled(s):
		frappe.throw(_("Invoice Drive sync is not enabled/configured in Invoice Sync Settings."))
	drive = _drive_service(s)
	folder_cache = {}

	success, failed, results = 0, 0, []
	for so in sales_orders:
		try:
			r = _resync_one(so, s, drive, folder_cache) or {}
			ok = bool(r.get("ok"))
			success += 1 if ok else 0
			failed += 0 if ok else 1
			results.append({"sales_order": so, "ok": ok, "message": r.get("message") or ""})
		except Exception as e:
			failed += 1
			from alpinos.partial_po_ref import parse

			so_id = parse(so)[0]
			inv = (frappe.db.get_value("Sales Order", so_id, "custom_invoice_no") or "")
			log_invoice_sync(so_id, inv, "Failed", str(e)[:500], sync_type="Resync")
			results.append({"sales_order": so, "ok": False, "message": str(e)[:200]})
		# Each order is its own short transaction, so one failure cannot undo the batch and
		# no row lock is held across the next order's Drive fetch.
		frappe.db.commit()

	msg = _("Invoice Resynced Successfully: {0}").format(success)
	if failed:
		msg += _("  |  Failed: {0}").format(failed)
	return {"ok": failed == 0, "success": success, "failed": failed, "message": msg, "results": results}


@frappe.whitelist()
def resync_invoice_pdf(sales_order):
	"""Re-fetch a single Sales Order's invoice PDF from Drive, replacing any attached copy."""
	if not (_INVOICE_RESYNC_ROLES & set(frappe.get_roles())):
		frappe.throw(_("You are not permitted to resync invoice PDFs."), frappe.PermissionError)
	_assert_resync_companies([sales_order])
	s = _settings()
	if not _drive_enabled(s):
		frappe.throw(_("Invoice Drive sync is not enabled/configured in Invoice Sync Settings."))
	return _resync_one(sales_order, s, _drive_service(s), {})


def _resync_one(sales_order, s, drive, folder_cache):
	"""One order, against a Drive client and folder cache the caller owns.

	Split out so a batch can build those once instead of once per order. The permission
	check stays with the whitelisted callers; this is internal.

	`sales_order` may be a Partial PO part's reference ("SOR-.../2"): that part's own
	invoice is re-fetched instead, under its own Pick List's month, and the order keeps
	its own number and PDF.
	"""
	from alpinos import partial_po_ref as PO

	so_id, part = PO.parse(sales_order)
	if part > 1 and so_id and frappe.db.exists("Sales Order", so_id):
		return _resync_part(so_id, part, s, drive, folder_cache)
	if not sales_order or not frappe.db.exists("Sales Order", sales_order):
		frappe.throw(_("Sales Order not found."))

	invoice_no = (frappe.db.get_value("Sales Order", sales_order, "custom_invoice_no") or "").strip()
	if not invoice_no:
		frappe.throw(_("This Sales Order has no Invoice No to resync."))

	# Empty the current value first: delete the attached File(s) and clear the field, so the
	# resync always pulls a fresh copy even if one is already present.
	old = (frappe.db.get_value("Sales Order", sales_order, "custom_invoice_pdf") or "").strip()
	if old:
		for fname in frappe.get_all(
			"File",
			filters={"file_url": old, "attached_to_doctype": "Sales Order", "attached_to_name": sales_order},
			pluck="name",
		):
			frappe.delete_doc("File", fname, ignore_permissions=True, force=True)
	frappe.db.set_value("Sales Order", sales_order, "custom_invoice_pdf", "", update_modified=False)

	from alpinos.alpinos_development.doctype.invoice_sync_log.invoice_sync_log import log_invoice_sync

	file_url, err = _fetch_invoice_pdf(drive, s, sales_order, invoice_no, folder_cache)
	frappe.db.commit()
	if err:
		log_invoice_sync(sales_order, invoice_no, "Failed", err, sync_type="Resync")
		return {"ok": False, "file_url": "", "message": _("Could not fetch invoice {0}: {1}").format(invoice_no, err)}
	log_invoice_sync(sales_order, invoice_no, "Success", sync_type="Resync")
	return {"ok": True, "file_url": file_url, "message": _("Invoice {0} re-synced.").format(invoice_no)}


def _resync_part(so_id, part, s, drive, folder_cache):
	"""Re-fetch a later Partial PO part's invoice PDF, replacing the copy attached for it."""
	from alpinos import partial_po_ref as PO
	from alpinos.alpinos_development.doctype.invoice_sync_log.invoice_sync_log import log_invoice_sync

	ref = PO.reference(so_id, part)
	pick_list = PO.pick_list_of(so_id, part)
	if not pick_list:
		frappe.throw(_("{0}: this Sales Order has no Partial PO part {1}.").format(ref, part))
	pl = frappe.db.get_value("Pick List", pick_list, ["custom_invoice_no", "custom_dispatch_date"], as_dict=True)
	order_invoice = frappe.db.get_value("Sales Order", so_id, "custom_invoice_no")
	invoice_no = PO.part_invoice_no(pl.custom_invoice_no, order_invoice, False)
	if not invoice_no:
		frappe.throw(_("{0} has no Invoice No to resync.").format(ref))

	ext = s.get("pdf_extension") or ".pdf"
	for fname in frappe.db.sql_list(
		"""
		SELECT name FROM `tabFile`
		WHERE attached_to_doctype = 'Sales Order' AND attached_to_name = %(so)s
			AND (file_name = %(plain)s OR file_name = CONCAT(%(inv)s, RIGHT(content_hash, 6), %(ext)s))
		""",
		{"so": so_id, "plain": f"{invoice_no}{ext}", "inv": invoice_no, "ext": ext},
	):
		frappe.delete_doc("File", fname, ignore_permissions=True, force=True)

	file_url, err = _fetch_invoice_pdf(
		drive, s, so_id, invoice_no, folder_cache, ext, dispatch_date=pl.custom_dispatch_date, set_on_order=False
	)
	frappe.db.commit()
	if err:
		log_invoice_sync(so_id, invoice_no, "Failed", f"{ref} (Pick List {pick_list}): {err}", sync_type="Resync")
		return {"ok": False, "file_url": "", "message": _("Could not fetch invoice {0}: {1}").format(invoice_no, err)}
	log_invoice_sync(so_id, invoice_no, "Success", f"{ref} (Pick List {pick_list})", sync_type="Resync")
	return {"ok": True, "file_url": file_url, "message": _("Invoice {0} re-synced.").format(invoice_no)}


def _file_content(file_url):
	row = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if row:
		return frappe.get_doc("File", row).get_content()
	from frappe.utils.file_manager import get_file

	return get_file(file_url)[1]


# ── Drive helpers ───────────────────────────────────────────────────────────
def _folder_id(value):
	"""Return a bare Drive folder ID from either an ID or a pasted Drive URL.

	People routinely paste the whole URL into Drive Root Folder ID, which the API rejects
	as a parent id, so normalise it here.
	"""
	v = (value or "").strip()
	if not v:
		return ""
	m = re.search(r"/folders/([a-zA-Z0-9_-]+)", v) or re.search(r"[?&]id=([a-zA-Z0-9_-]+)", v)
	if m:
		return m.group(1)
	return v.rstrip("/").split("/")[-1].split("?")[0].strip()


def _child_folder(drive, parent_id, name):
	q = (
		f"'{parent_id}' in parents and name = '{name}' "
		"and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
	)
	res = drive.files().list(
		q=q, fields="files(id,name)", pageSize=1,
		supportsAllDrives=True, includeItemsFromAllDrives=True,
	).execute()
	files = res.get("files", [])
	return files[0]["id"] if files else None


def _resolve_month_folder(drive, root_id, fy_label, month, cache):
	"""Resolve the month sub-folder under the root; descend through fy_label first if set."""
	if not month:
		return None
	key = (fy_label, month)
	if key in cache:
		return cache[key]
	# root_id may be a pasted Drive URL; reduce it to the bare folder ID.
	parent = _folder_id(root_id)
	if fy_label:
		parent = _child_folder(drive, parent, fy_label)
		if not parent:
			cache[key] = None
			return None
	folder = _child_folder(drive, parent, month)
	cache[key] = folder
	return folder


def _find_file(drive, folder_id, invoice_no, ext):
	for name in (f"{invoice_no}{ext}", invoice_no):
		q = f"'{folder_id}' in parents and name = '{name}' and trashed = false"
		res = drive.files().list(
			q=q, fields="files(id,name)", pageSize=1,
			supportsAllDrives=True, includeItemsFromAllDrives=True,
		).execute()
		if res.get("files"):
			return res["files"][0]["id"]
	q = f"'{folder_id}' in parents and name contains '{invoice_no}' and trashed = false"
	res = drive.files().list(
		q=q, fields="files(id,name)", pageSize=1,
		supportsAllDrives=True, includeItemsFromAllDrives=True,
	).execute()
	files = res.get("files", [])
	return files[0]["id"] if files else None


def _file_size(drive, file_id):
	"""The file's size in bytes as Drive reports it, or None when Drive gives none."""
	size = drive.files().get(fileId=file_id, fields="size", supportsAllDrives=True).execute().get("size")
	return int(size) if size not in (None, "") else None


def _download(drive, file_id):
	from googleapiclient.http import MediaIoBaseDownload

	buf = io.BytesIO()
	downloader = MediaIoBaseDownload(buf, drive.files().get_media(fileId=file_id, supportsAllDrives=True))
	done = False
	while not done:
		_status, done = downloader.next_chunk()
	return buf.getvalue()
