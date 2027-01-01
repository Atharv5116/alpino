"""Order Fulfilment Report, Pending Invoice Downloads and the invoice downloads for an order
dispatched in parts: one row, one download and one download record per part's invoice
(SOR-2627-07969, 12 Dec 2026). TEST sites only; rolled back, and the PDF files it writes
are removed.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.ofr_parts_downloads_test.run
"""

import importlib
import io
import os
import zipfile

import frappe
from frappe.utils import getdate

R = []
# Days no real order uses. Part 1 goes out in FY 2030-31, the order then moves to Part 2's day
# in FY 2031-32, so the invoice prefix shows whose date it was taken from.
D1, D2 = "2031-03-30", "2031-04-02"
INV1, INV2 = "OFRT9101", "OFRT9102"
H6 = "c0ffee"  # the sync names a PDF <inv><last 6 of its hash>.pdf when <inv>.pdf is taken
COLS = ["sales_order", "dispatch_date", "invoice_id", "pick_list", "pdf_ready", "downloaded",
	"so_amount", "total_ordered_qty", "lr_number"]


def check(label, fn):
	try:
		fn()
		R.append(("PASS", label, ""))
	except AssertionError as e:
		R.append(("FAIL", label, str(e)))
	except Exception as e:
		R.append(("ERR ", label, f"{type(e).__name__}: {e}"))


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


def _m(name):
	return importlib.import_module(name)


def Q():
	return _m("alpinos.invoice_queue_api")


def S():
	return _m("alpinos.sales_order_api")


def P():
	return _m("alpinos.alpinos_development.report.pending_invoice_downloads.pending_invoice_downloads")


_FILES = []


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit, real_print = frappe.db.commit, frappe.get_print
	frappe.db.commit = lambda *a, **k: None
	# a Sales Order / Pick List "print" is a blank page of its own size: what matters here is
	# which documents a download picks, not how they print
	frappe.get_print = lambda doctype, name, *a, **k: _pdf(50 if doctype == "Sales Order" else 60, f"{doctype} {name}")
	try:
		_run()
	finally:
		frappe.db.commit, frappe.get_print = real_commit, real_print
		frappe.db.rollback()
		for path in _FILES:
			if os.path.exists(path):
				os.remove(path)
		_FILES.clear()
		frappe.set_user("Administrator")
		frappe.local.idq_catalogue = None
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	passed = sum(1 for r in R if r[0] == "PASS")
	print(f"{passed}/{len(R)} passed")
	return passed == len(R)


# ------------------------------------------------------------------------- fixtures


def _pdf(size, title=""):
	from pypdf import PdfWriter

	w = PdfWriter()
	w.add_blank_page(width=size, height=size)
	if title:
		w.add_metadata({"/Title": title})
	buf = io.BytesIO()
	w.write(buf)
	return buf.getvalue()


def _file(so, file_name, content, content_hash=None):
	"""A PDF on disk and its File row attached to the order, as the invoice sync leaves it."""
	disk = "ofrt-" + frappe.generate_hash(length=8) + ".pdf"
	path = frappe.get_site_path("private", "files", disk)
	with open(path, "wb") as f:
		f.write(content)
	_FILES.append(path)
	url = "/private/files/" + disk
	frappe.get_doc({
		"doctype": "File", "name": "OFRT" + frappe.generate_hash(length=8), "file_name": file_name,
		"file_url": url, "is_private": 1, "attached_to_doctype": "Sales Order", "attached_to_name": so,
		"content_hash": content_hash,
	}).db_insert()
	return url


def _copy_pick_list(src, day, invoice_no):
	"""A second submitted Pick List of the same order: the same rows, its own day."""
	pl = frappe.get_doc("Pick List", src)
	new = frappe.copy_doc(pl)
	new.name = "TEST-OFRT-" + frappe.generate_hash(length=6)
	new.docstatus = 1
	new.custom_dispatch_date = day
	new.custom_invoice_no = invoice_no
	new.creation = frappe.utils.add_to_date(pl.creation, minutes=5)
	new.db_insert()
	for row in pl.locations:
		child = frappe.copy_doc(row)
		child.name = frappe.generate_hash(length=10)
		child.parent = new.name
		child.docstatus = 1
		child.db_insert()
	return new.name


def _user(email, roles):
	if not frappe.db.exists("User", email):
		frappe.get_doc({
			"doctype": "User", "email": email, "first_name": email.split("@")[0],
			"send_welcome_email": 0, "user_type": "System User",
		}).insert(ignore_permissions=True)
	u = frappe.get_doc("User", email)
	u.set("roles", [])
	for role in roles:
		u.append("roles", {"role": role})
	u.save(ignore_permissions=True)
	frappe.clear_cache(user=email)
	return email


# --------------------------------------------------------------------------- reading


def _ofr(**filters):
	"""(row key, Sales Order ID, dispatch day, invoice, Pick List, PDF Ready, Downloaded)."""
	frappe.local.idq_catalogue = None
	rows = Q().get_rows(filters=filters, columns=COLS, page_length=500)["rows"]
	return [
		(r.get("row_key") or r["sales_order"], r["sales_order"], str(r.get("dispatch_date") or ""),
		 r.get("invoice_id") or "", r.get("pick_list") or "", r.get("pdf_ready"), r.get("downloaded"))
		for r in rows
	]


def _ofr_rows(**filters):
	frappe.local.idq_catalogue = None
	return Q().get_rows(filters=filters, columns=COLS, page_length=500)["rows"]


def _pending(**filters):
	"""(row key, invoice, dispatch day, Pick List) of the Pending Invoice Downloads rows."""
	rows = P().execute(filters)[1]
	return sorted(
		(r.get("row_key") or r["sales_order"], r.get("invoice_id") or "", str(r.get("dispatch_date") or ""),
		 r.get("pick_list") or "")
		for r in rows
	)


def _download(fn):
	"""{file name: bytes} of what a download endpoint handed back (a ZIP is opened)."""
	frappe.local.response = frappe._dict()
	fn()
	name, content = frappe.local.response.filename, frappe.local.response.filecontent
	if str(name).endswith(".zip"):
		with zipfile.ZipFile(io.BytesIO(content)) as z:
			return {n: z.read(n) for n in z.namelist()}
	return {name: content}


def _logged(so):
	return sorted(
		(d.user, d.get("invoice_no") or "")
		for d in frappe.get_all("Alpino Invoice Download", filters={"sales_order": so}, fields=["user", "invoice_no"])
	)


def _reset_downloads(so):
	frappe.db.delete("Alpino Invoice Download", {"sales_order": so})
	frappe.db.set_value("Sales Order", so, {"custom_invoice_downloaded": 0, "custom_invoice_downloaded_legacy": 0},
		update_modified=False)


# ------------------------------------------------------------------------------- run


def _run():
	so = frappe.db.sql(
		"""
		SELECT s.name, s.custom_channel, pl.name pl FROM `tabSales Order` s
		JOIN `tabPick List` pl ON pl.custom_sales_order_id = s.name AND pl.docstatus = 1
		WHERE s.docstatus = 1 AND IFNULL(s.custom_rl_no_invoice, 0) = 0 AND IFNULL(s.custom_only_invoice, 0) = 0
			AND IFNULL(s.custom_channel, '') <> ''
			AND (SELECT COUNT(*) FROM `tabPick List` x WHERE x.custom_sales_order_id = s.name AND x.docstatus < 2) = 1
		ORDER BY s.creation DESC LIMIT 1
		""",
		as_dict=True,
	)
	if not so:
		R.append(("FAIL", "a submitted order with one Pick List exists on this site", ""))
		return
	name, channel, pl1 = so[0].name, so[0].custom_channel, so[0].pl
	admin = frappe.session.user
	pdf1, pdf2 = _pdf(72, INV1), _pdf(144, INV2)
	url1 = _file(name, INV1 + ".pdf", pdf1)
	frappe.db.set_value("Sales Order", name, {
		"custom_partial_order_allowed": 1, "custom_dispatch_date": D1,
		"custom_invoice_no": INV1, "custom_invoice_pdf": url1,
	}, update_modified=False)
	frappe.db.set_value("Pick List", pl1, {"custom_dispatch_date": D1, "custom_invoice_no": INV1}, update_modified=False)
	_reset_downloads(name)
	ref2 = name + "/2"

	# ---- an order not in parts: as before
	check("one Pick List: one row, the order's own invoice, PDF and day", lambda: _assert(
		_ofr(sales_order=name) == [(name, name, D1, f"AHF/30-31/{INV1}", pl1, "Yes", "No")], _ofr(sales_order=name)))
	check("one Pick List: one pending row, named by the order", lambda: _assert(
		_pending(sales_order=name) == [(name, INV1, D1, pl1)], _pending(sales_order=name)))
	check("one Pick List: the order's ZIP has its invoice, marks the order, logs its invoice", lambda: (
		_assert(list(_download(lambda: S().download_sales_invoices_zip(frappe.as_json([name]))).values()) == [pdf1]),
		_assert(frappe.db.get_value("Sales Order", name, "custom_invoice_downloaded") == 1),
		_assert(_logged(name) == [(admin, INV1)], _logged(name)),
		_assert(_pending(sales_order=name) == [], _pending(sales_order=name))))
	_reset_downloads(name)

	def _single_part_keys():
		keys = Q().get_all_sales_orders({})
		in_parts = set(frappe.db.sql_list(
			"""SELECT custom_sales_order_id FROM `tabPick List` WHERE docstatus = 1
			AND IFNULL(custom_sales_order_id, '') <> '' GROUP BY custom_sales_order_id HAVING COUNT(*) > 1"""))
		want = set(frappe.db.sql_list(
			"SELECT name FROM `tabSales Order` WHERE docstatus < 2 AND IFNULL(custom_invoice_no, '') <> ''")) - in_parts
		got = {k for k in keys if "/" not in k}
		_assert(got == want, f"{len(got)} vs {len(want)}: {sorted(got ^ want)[:5]}")
		_assert(not any("/" in k and k.split("/")[0] not in in_parts for k in keys), "a part key for an order not in parts")

	check("every order not in parts: exactly one row, keyed by the order", _single_part_keys)

	# ---- part 1 went out on D1 and was invoiced; the rest moved to D2 as part 2
	frappe.db.set_value("Sales Order", name, "custom_dispatch_date", D2, update_modified=False)
	pl2 = _copy_pick_list(pl1, D2, INV2)
	# Change & Cancellation spec 16.5: part 1 shows /1 as well
	row1 = (name + "/1", name + "/1", D1, f"AHF/30-31/{INV1}", pl1, "Yes", "No")
	row2_no_pdf = (ref2, ref2, D2, f"AHF/31-32/{INV2}", pl2, "No", "No")

	check("OFR: part 2's invoice is its own row, on its own day, its PDF not fetched yet", lambda: _assert(
		_ofr(sales_order=name) == [row1, row2_no_pdf], _ofr(sales_order=name)))
	check("Pending: part 2's invoice is its own row, pending even before its PDF is fetched", lambda: _assert(
		_pending(sales_order=name) == sorted([(name + "/1", INV1, D1, pl1), (ref2, INV2, D2, pl2)]),
		_pending(sales_order=name)))

	_file(name, INV2 + H6 + ".pdf", pdf2, content_hash="0" * 26 + H6)
	row2 = (ref2, ref2, D2, f"AHF/31-32/{INV2}", pl2, "Yes", "No")
	check("OFR: part 2's PDF (saved as <inv><hash>.pdf) makes its row PDF Ready", lambda: _assert(
		_ofr(sales_order=name) == [row1, row2], _ofr(sales_order=name)))
	check("OFR: the Dispatch Date filter finds each part on its own day", lambda: (
		_assert(_ofr(sales_order=name, dispatch_date_from=D1, dispatch_date_to=D1) == [row1],
			_ofr(sales_order=name, dispatch_date_from=D1, dispatch_date_to=D1)),
		_assert(_ofr(sales_order=name, dispatch_date_from=D2, dispatch_date_to=D2) == [row2],
			_ofr(sales_order=name, dispatch_date_from=D2, dispatch_date_to=D2))))
	check("OFR: searching part 2's invoice finds its row (with or without the AHF prefix)", lambda: (
		_assert(_ofr(invoice_id=INV2) == [row2], _ofr(invoice_id=INV2)),
		_assert(_ofr(invoice_id=f"AHF/31-32/{INV2}") == [row2], _ofr(invoice_id=f"AHF/31-32/{INV2}")),
		_assert(_ofr(invoice_id=INV1) == [row1], _ofr(invoice_id=INV1))))
	check("OFR: Sales Order ID SOR-.../2 finds part 2 alone", lambda: _assert(
		_ofr(sales_order=ref2) == [row2], _ofr(sales_order=ref2)))
	check("OFR: the order's figures once, on part 1's row; each row opens its order", lambda: (
		lambda rows: (
			_assert([bool(r.get("so_amount")) for r in rows] == [True, False], rows),
			_assert(rows[1].get("total_ordered_qty") is None, rows[1]),
			_assert({r.get("so_name") for r in rows} == {name}, rows)))(_ofr_rows(sales_order=name)))
	check("OFR: Download All / select-all name each part", lambda: _assert(
		Q().get_all_sales_orders({"sales_order": name}) == [name + "/1", ref2],
		Q().get_all_sales_orders({"sales_order": name})))

	# ---- downloads
	check("OFR INV of part 2: its own PDF only", lambda: _assert(
		list(_download(lambda: Q().download_invoices_zip(frappe.as_json([ref2]))).values()) == [pdf2]))
	_reset_downloads(name)
	check("OFR INV of part 1: its own PDF only", lambda: _assert(
		list(_download(lambda: Q().download_invoices_zip(frappe.as_json([name + "/1"]))).values()) == [pdf1]))
	_reset_downloads(name)
	check("Sales Order list ZIP of the order: both parts' invoices", lambda: _assert(
		sorted(_download(lambda: S().download_sales_invoices_zip(frappe.as_json([name]))).values()) == sorted([pdf1, pdf2]),
		sorted(_download(lambda: S().download_sales_invoices_zip(frappe.as_json([name]))))))
	check("the ZIP logged both invoices and set the order's flag (its own invoice was in it)", lambda: (
		_assert(_logged(name) == sorted([(admin, INV1), (admin, INV2)]), _logged(name)),
		_assert(frappe.db.get_value("Sales Order", name, "custom_invoice_downloaded") == 1)))
	_reset_downloads(name)
	check("availability counts the order once it has any part's PDF", lambda: _assert(
		S().sales_invoices_availability(frappe.as_json([name]))["available"] == 1))

	def _bundle(keys, parts):
		return _download(lambda: S().download_order_bundle(frappe.as_json(keys), parts=parts))

	def _titles(files):
		from pypdf import PdfReader

		return sorted(str((PdfReader(io.BytesIO(c)).metadata or {}).get("/Title") or "") for c in files.values())

	check("Club SO + PL + Invoice of part 2: its own Pick List and invoice", lambda: _assert(
		_titles(_bundle([ref2], "so,pl,invoice")) == sorted([f"Sales Order {name}", f"Pick List {pl2}", INV2]),
		_titles(_bundle([ref2], "so,pl,invoice"))))
	check("Club SO + PL + Invoice of part 1: its own Pick List and invoice", lambda: _assert(
		_titles(_bundle([name + "/1"], "so,pl,invoice")) == sorted([f"Sales Order {name}", f"Pick List {pl1}", INV1]),
		_titles(_bundle([name + "/1"], "so,pl,invoice"))))
	check("a bundle of the whole order: the order once, each part's Pick List and invoice", lambda: _assert(
		_titles(_bundle([name], "so,pl,invoice"))
		== sorted([f"Sales Order {name}", f"Pick List {pl1}", INV1, f"Pick List {pl2}", INV2]),
		_titles(_bundle([name], "so,pl,invoice"))))
	_reset_downloads(name)

	def _order_plus_invoices():
		from pypdf import PdfReader

		files = _download(lambda: S().download_orders_with_invoices_pdf(frappe.as_json([name])))
		pages = PdfReader(io.BytesIO(list(files.values())[0])).pages
		_assert([int(p.mediabox.width) for p in pages] == [50, 72, 144], [int(p.mediabox.width) for p in pages])

	check("Order + Invoice PDF: the order, then both parts' invoices", _order_plus_invoices)
	_reset_downloads(name)

	# ---- pending per invoice
	both = sorted([(name + "/1", INV1, D1, pl1), (ref2, INV2, D2, pl2)])
	check("Pending: one row per part's invoice, each with its own day and Pick List", lambda: _assert(
		_pending(sales_order=name) == both, _pending(sales_order=name)))
	check("Pending: the Dispatch Date filter on part 2's day", lambda: _assert(
		_pending(sales_order=name, dispatch_date=D2) == [(ref2, INV2, D2, pl2)],
		_pending(sales_order=name, dispatch_date=D2)))
	frappe.get_doc({"doctype": "Alpino Invoice Download", "sales_order": name, "user": admin,
		"downloaded_on": frappe.utils.now_datetime()}).insert(ignore_permissions=True)
	check("Pending: a download recorded before the per-invoice log hides part 1's invoice only", lambda: _assert(
		_pending(sales_order=name) == [(ref2, INV2, D2, pl2)], _pending(sales_order=name)))
	_reset_downloads(name)
	frappe.db.set_value("Sales Order", name, "custom_invoice_downloaded_legacy", 1, update_modified=False)
	check("Pending: the legacy flag hides part 1's invoice only", lambda: _assert(
		_pending(sales_order=name) == [(ref2, INV2, D2, pl2)], _pending(sales_order=name)))
	_reset_downloads(name)

	check("single download of part 2: its PDF, logged as part 2's invoice, order flag untouched", lambda: (
		_assert(list(_download(lambda: S().download_single_invoice(name, invoice_no=INV2)).values()) == [pdf2]),
		_assert(_logged(name) == [(admin, INV2)], _logged(name)),
		_assert(not frappe.db.get_value("Sales Order", name, "custom_invoice_downloaded"))))
	check("... and part 1 stays pending, part 2 drops off", lambda: _assert(
		_pending(sales_order=name) == [(name + "/1", INV1, D1, pl1)], _pending(sales_order=name)))
	check("... and the OFR shows part 2 Downloaded, part 1 not", lambda: _assert(
		[r[-1] for r in _ofr(sales_order=name)] == ["No", "Yes"], _ofr(sales_order=name)))
	check("single download named by the part's row (<order>/2) gives part 2's PDF", lambda: _assert(
		list(_download(lambda: S().download_single_invoice(ref2)).values()) == [pdf2]))
	check("single download of the order's own invoice: part 1's PDF, the order's flag, nothing pending", lambda: (
		_assert(list(_download(lambda: S().download_single_invoice(name)).values()) == [pdf1]),
		_assert(frappe.db.get_value("Sales Order", name, "custom_invoice_downloaded") == 1),
		_assert(_logged(name) == sorted([(admin, INV1), (admin, INV2)]), _logged(name)),
		_assert(_pending(sales_order=name) == [], _pending(sales_order=name))))
	check("downloading again adds no second record", lambda: (
		_download(lambda: S().download_single_invoice(name, invoice_no=INV2)),
		_assert(_logged(name) == sorted([(admin, INV1), (admin, INV2)]), _logged(name))))
	_reset_downloads(name)

	# ---- a part's row cannot reach another channel
	from alpinos.channel_access import OFFLINE_CHANNELS

	email = _user("ofrt.chan@example.com", ["E-Commerce Manager"] if channel in OFFLINE_CHANNELS else ["Sales User"])

	def _outside():
		frappe.set_user(email)
		try:
			Q().assert_orders_in_channel([ref2])
		except frappe.PermissionError:
			return
		finally:
			frappe.set_user("Administrator")
		raise AssertionError("a part's row of another channel was let through")

	check("a part's row (<order>/2) is checked against the order's channel", _outside)
