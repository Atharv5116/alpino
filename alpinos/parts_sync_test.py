"""Partial PO parts in the background syncs (12 Dec 2026, after SOR-2627-07969):

  * a Dispatch Date corrected on an earlier part does not move the order's own date
    (dispatch_date_sync), which is the plan for the rest or the later part's day;
  * part 1's invoice PDF is looked for under part 1's own month even after the order's
    date moved on, and a later part's PDF can be re-synced on its own (invoice_sync).

TEST sites only; rolled back. No Google Drive is called: the Drive steps are stubbed.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.parts_sync_test.run
"""

import frappe
from frappe.utils import getdate

R = []
JAN, JAN2, JAN3 = "2031-01-30", "2031-01-29", "2031-01-28"   # days no real order uses
FEB, FEB2 = "2031-02-03", "2031-02-05"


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


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	try:
		_run()
	finally:
		frappe.db.commit = real_commit
		frappe.db.rollback()
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	passed = sum(1 for r in R if r[0] == "PASS")
	print(f"{passed}/{len(R)} passed")
	return passed == len(R)


def _so_day(so):
	return str(getdate(frappe.db.get_value("Sales Order", so, "custom_dispatch_date")))


def _pl_day(pl):
	return str(getdate(frappe.db.get_value("Pick List", pl, "custom_dispatch_date")))


def _copy_pick_list(src, day, invoice_no, docstatus=1):
	pl = frappe.get_doc("Pick List", src)
	new = frappe.copy_doc(pl)
	new.name = "TEST-PSY-" + frappe.generate_hash(length=6)
	new.docstatus = docstatus
	new.custom_dispatch_date = day
	new.custom_invoice_no = invoice_no
	new.creation = frappe.utils.add_to_date(pl.creation, minutes=5)
	new.db_insert()
	for row in pl.locations:
		child = frappe.copy_doc(row)
		child.name = frappe.generate_hash(length=10)
		child.parent = new.name
		child.docstatus = docstatus
		child.db_insert()
	return new.name


def _pick_order():
	"""A submitted order with one Pick List that covers everything ordered."""
	from alpinos.partial_dispatch import committed_covers_ordered

	rows = frappe.db.sql(
		"""
		SELECT s.name, pl.name pl FROM `tabSales Order` s
		JOIN `tabPick List` pl ON pl.custom_sales_order_id = s.name AND pl.docstatus = 1
		WHERE s.docstatus = 1 AND IFNULL(s.custom_force_closed, 0) = 0
			AND (SELECT COUNT(*) FROM `tabPick List` x WHERE x.custom_sales_order_id = s.name AND x.docstatus < 2) = 1
		ORDER BY s.creation DESC LIMIT 40
		""",
		as_dict=True,
	)
	return next((r for r in rows if committed_covers_ordered(r.name)), None)


class _Drive:
	"""Stands in for the Drive steps of invoice_sync: one folder per month, files by name."""

	def __init__(self, files):
		self.files, self.folders, self.saved = files, [], []

	def install(self, IS):
		import frappe.utils.file_manager as fm

		self.real = (IS._resolve_month_folder, IS._find_file, IS._file_size, IS._download, fm.save_file)
		IS._resolve_month_folder = lambda drive, root, fy, month, cache: (self.folders.append(month) or month)
		IS._find_file = lambda drive, folder, inv, ext: f"{folder}/{inv}" if (folder, inv) in self.files else None
		IS._file_size = lambda drive, file_id: 10
		IS._download = lambda drive, file_id: b"%PDF-1.4 test"
		fm.save_file = lambda fname, content, dt, dn, is_private=1, **k: (
			self.saved.append((fname, dn)) or frappe._dict(file_url=f"/private/files/{fname}"))

	def remove(self, IS):
		import frappe.utils.file_manager as fm

		IS._resolve_month_folder, IS._find_file, IS._file_size, IS._download, fm.save_file = self.real


def _run():
	from alpinos import dispatch_date_sync as DS
	from alpinos import invoice_sync as IS
	from alpinos.partial_dispatch import is_partial_round

	row = _pick_order()
	if not row:
		R.append(("FAIL", "a submitted order with one covering Pick List exists on this site", ""))
		return
	so, pl1 = row.name, row.pl
	qty = {r.name: r.qty for r in frappe.get_all("Pick List Item", filters={"parent": pl1}, fields=["name", "qty"])}
	frappe.db.set_value("Sales Order", so, {"custom_partial_order_allowed": 0, "custom_dispatch_date": JAN,
		"custom_invoice_no": "", "custom_invoice_pdf": "", "custom_force_closed": 0}, update_modified=False)
	frappe.db.set_value("Pick List", pl1, {"custom_dispatch_date": JAN, "custom_invoice_no": ""}, update_modified=False)

	# ── dispatch date ───────────────────────────────────────────────────────────────
	DS.from_pick_list(pl1, JAN2)
	check("one Pick List: a date change on it moves the order, as before",
		lambda: _assert(_so_day(so) == JAN2, _so_day(so)))

	# part 1 ships short and the rest is planned for February
	frappe.db.set_value("Sales Order", so, {"custom_partial_order_allowed": 1, "custom_dispatch_date": FEB},
		update_modified=False)
	for name in qty:
		frappe.db.set_value("Pick List Item", name, "qty", 0, update_modified=False)
	check("(setup) the order now waits for the rest", lambda: _assert(is_partial_round(so)))
	DS.from_pick_list(pl1, JAN3)
	check("short part 1, rest still to pick: correcting part 1 keeps the order's planned day",
		lambda: _assert(_so_day(so) == FEB, _so_day(so)))

	frappe.db.set_value("Sales Order", so, "custom_force_closed", 1, update_modified=False)
	DS.from_pick_list(pl1, JAN)
	check("order force closed after part 1: part 1 moves the order again",
		lambda: _assert(_so_day(so) == JAN, _so_day(so)))
	frappe.db.set_value("Sales Order", so, {"custom_force_closed": 0, "custom_dispatch_date": FEB}, update_modified=False)

	# part 2 is drafted for the rest: its date is the order's plan
	pl2 = _copy_pick_list(pl1, FEB, "", docstatus=0)
	for name, q in qty.items():
		frappe.db.set_value("Pick List Item", {"parent": pl2, "item_code": frappe.db.get_value(
			"Pick List Item", name, "item_code")}, "qty", q, update_modified=False)
	DS.from_pick_list(pl2, FEB2)
	check("draft part 2 for the rest: its date moves the order",
		lambda: _assert(_so_day(so) == FEB2, _so_day(so)))

	# the rest is drafted as part 2: a correction on part 1 stays on part 1
	DS.from_pick_list(pl1, JAN2)
	check("part 2 drafted for the rest: correcting part 1 leaves the order on part 2's planned day",
		lambda: _assert(_so_day(so) == FEB2, _so_day(so)))

	real = (DS._sales_order_of_delivery_note, DS._pick_lists_of_delivery_note, DS._post_dispatch)
	try:
		DS._sales_order_of_delivery_note = lambda dn: so
		DS._pick_lists_of_delivery_note = lambda dn: [pl1]
		DS._post_dispatch = lambda dn, day, source: None
		DS.from_delivery_note("TEST-DN-PART1", JAN3)
		check("a Delivery Note of part 1 meanwhile: its Pick List takes the day, the order does not",
			lambda: (_assert(_pl_day(pl1) == JAN3, _pl_day(pl1)), _assert(_so_day(so) == FEB2, _so_day(so))))

		# part 2 submitted, nothing left: Changes(HP) #35 as before, the most recent change wins
		frappe.db.set_value("Pick List", pl2, "docstatus", 1, update_modified=False)
		frappe.db.sql("UPDATE `tabPick List Item` SET docstatus = 1 WHERE parent = %s", pl2)
		DS.from_delivery_note("TEST-DN-PART1", JAN)
		check("every part out: a change on part 1 moves the order, as #35",
			lambda: _assert(_so_day(so) == JAN, _so_day(so)))
		DS._pick_lists_of_delivery_note = lambda dn: [pl2]
		DS.from_delivery_note("TEST-DN-PART2", FEB)
		check("every part out: a change on part 2 moves the order, as #35",
			lambda: _assert(_so_day(so) == FEB, _so_day(so)))
	finally:
		DS._sales_order_of_delivery_note, DS._pick_lists_of_delivery_note, DS._post_dispatch = real

	# ── invoice sync ────────────────────────────────────────────────────────────────
	frappe.db.set_value("Pick List", pl1, "custom_dispatch_date", JAN, update_modified=False)
	frappe.db.set_value("Sales Order", so, {"custom_dispatch_date": FEB, "custom_invoice_no": "INV-PS1",
		"custom_invoice_pdf": ""}, update_modified=False)
	s = frappe._dict(drive_root_folder_id="root", fy_label="", pdf_extension=".pdf")

	check("part 1's days: its own Pick List's, then the order's",
		lambda: _assert([str(getdate(d)) for d in IS._part_one_days(so)] == [JAN, FEB], IS._part_one_days(so)))

	drive = _Drive({("January", "INV-PS1")})
	drive.install(IS)
	try:
		url, err = IS._fetch_invoice_pdf(None, s, so, "INV-PS1", {}, ".pdf")
		check("part 1's PDF is found under part 1's month after the order moved on",
			lambda: (_assert(not err and url, err), _assert(drive.folders == ["January"], drive.folders),
				_assert(frappe.db.get_value("Sales Order", so, "custom_invoice_pdf") == url)))
	finally:
		drive.remove(IS)

	frappe.db.set_value("Sales Order", so, "custom_invoice_pdf", "", update_modified=False)
	drive = _Drive({("February", "INV-PS1")})
	drive.install(IS)
	try:
		url, err = IS._fetch_invoice_pdf(None, s, so, "INV-PS1", {}, ".pdf")
		check("filed under the order's month instead: still found (looked there second)",
			lambda: (_assert(not err and url, err), _assert(drive.folders == ["January", "February"], drive.folders)))
	finally:
		drive.remove(IS)

	drive = _Drive(set())
	drive.install(IS)
	try:
		url, err = IS._fetch_invoice_pdf(None, s, so, "INV-PS1", {}, ".pdf")
		check("not on Drive: 'PDF not found', as before", lambda: _assert(err == "PDF not found" and not url, err))
	finally:
		drive.remove(IS)

	# part 2 has its own invoice and an old copy of its PDF attached
	frappe.db.set_value("Sales Order", so, "custom_invoice_pdf", "/private/files/INV-PS1.pdf", update_modified=False)
	frappe.db.set_value("Pick List", pl2, "custom_invoice_no", "INV-PS2", update_modified=False)
	old = "TESTPSY" + frappe.generate_hash(length=6)
	frappe.get_doc({"doctype": "File", "name": old, "file_name": "INV-PS2.pdf", "file_url": "/private/files/INV-PS2.pdf",
		"is_private": 1, "attached_to_doctype": "Sales Order", "attached_to_name": so}).db_insert()
	drive = _Drive({("February", "INV-PS2")})
	drive.install(IS)
	try:
		res = {}
		check("resync of part 2: its own invoice, under its own month, old copy replaced",
			lambda: (res.update(IS._resync_one(so + "/2", s, None, {}) or {}),
				_assert(res.get("ok"), res), _assert(drive.folders == ["February"], drive.folders),
				_assert(drive.saved == [("INV-PS2.pdf", so)], drive.saved),
				_assert(not frappe.db.exists("File", old), "old copy still attached")))
		check("resync of part 2 leaves the order's own invoice and PDF alone", lambda: _assert(
			frappe.db.get_value("Sales Order", so, ["custom_invoice_no", "custom_invoice_pdf"])
			== ("INV-PS1", "/private/files/INV-PS1.pdf")))

		def _no_part_3():
			try:
				IS._resync_one(so + "/3", s, None, {})
			except frappe.ValidationError as e:
				_assert("part 3" in str(e), str(e))
				return
			raise AssertionError("no error for a part that does not exist")

		check("resync of a part that does not exist says so", _no_part_3)
	finally:
		drive.remove(IS)
