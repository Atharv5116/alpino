"""An order dispatched in parts on the Post Dispatch queue, the Delivery Note pages, the Pick List
list and the SI invoices popup: each part shows, finds and stores its OWN invoice, never the
order's (that one is Part 1's). SOR-2627-07969/2 showed 13584 everywhere (12 Dec 2026). An order
that is not in parts shows the order's number exactly as before. TEST sites only; rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.parts_pages_test.run
"""

import frappe

R = []
D1, D2 = "2031-01-10", "2031-01-12"   # days no real order uses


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


# ── fixtures ────────────────────────────────────────────────────────────────────────────


def _copy_pick_list(src, day, invoice_no, docstatus=1, minutes=5):
	"""Another Pick List of the same order: the same rows, its own day, made after `src`."""
	pl = frappe.get_doc("Pick List", src)
	new = frappe.copy_doc(pl)
	new.name = "TEST-PPG-" + frappe.generate_hash(length=6)
	new.docstatus = docstatus
	new.custom_dispatch_date = day
	new.custom_invoice_no = invoice_no
	new.creation = frappe.utils.add_to_date(pl.creation, minutes=minutes)
	new.db_insert()
	for row in pl.locations:
		child = frappe.copy_doc(row)
		child.name = frappe.generate_hash(length=10)
		child.parent = new.name
		child.docstatus = docstatus
		child.db_insert()
	return new.name


def _delivery_note(name, so, pick_list, day, invoice_no):
	"""A submitted Delivery Note made from `pick_list` (written straight to the tables)."""
	o = frappe.db.get_value("Sales Order", so, ["customer", "customer_name", "company"], as_dict=True)
	item = frappe.db.get_value("Pick List Item", {"parent": pick_list}, "item_code") or "X"
	frappe.get_doc({"doctype": "Delivery Note", "name": name, "docstatus": 1, "is_return": 0,
		"customer": o.customer, "customer_name": o.customer_name, "custom_dn_so_customer_name": o.customer_name,
		"company": o.company, "custom_sales_order_id": so, "custom_invoice_no": invoice_no,
		"custom_dispatch_date": f"{day} 10:00:00", "posting_date": frappe.utils.today(),
		"custom_lr_gr_no": f"LR-{name}", "status": "To Bill", "grand_total": 1000}).db_insert()
	frappe.get_doc({"doctype": "Delivery Note Item", "name": frappe.generate_hash(length=10), "parent": name,
		"parenttype": "Delivery Note", "parentfield": "items", "idx": 1, "docstatus": 1, "item_code": item,
		"qty": 1, "against_pick_list": pick_list}).db_insert()
	return name


def _pdf_file(so, invoice_no, ext, hashed=False):
	"""The invoice PDF the sync attached to the order: <inv>.pdf, or <inv><6 of hash>.pdf."""
	h = frappe.generate_hash(length=32)
	file_name = f"{invoice_no}{h[-6:] if hashed else ''}{ext}"
	frappe.get_doc({"doctype": "File", "name": "TESTPPG" + frappe.generate_hash(length=6), "file_name": file_name,
		"file_url": f"/private/files/{file_name}", "content_hash": h, "is_private": 1,
		"attached_to_doctype": "Sales Order", "attached_to_name": so}).db_insert()
	return f"/private/files/{file_name}"


# ── the screens ─────────────────────────────────────────────────────────────────────────


def _queue(**kw):
	from alpinos.post_delivery_api import get_post_delivery_queue

	return get_post_delivery_queue(page_length=100, **kw)["data"]


def _queue_row(dn):
	return next((r for r in _queue(search=dn) if r["delivery_note"] == dn), None)


def _queue_finds(invoice_no, dns):
	return {r["delivery_note"] for r in _queue(invoice_no=invoice_no) if r["delivery_note"] in dns}


def _post_dispatch_invoice(dn):
	from alpinos.post_delivery_api import start_post_delivery

	frappe.db.delete("Post Dispatch", {"delivery_note": dn})
	return frappe.db.get_value("Post Dispatch", start_post_delivery(dn)["name"], "invoice_no") or ""


def _dn_page():
	from alpinos.alpinos_development.page.delivery_note_entry import delivery_note_entry as DNE

	return DNE


def _dn_list(tag, **kw):
	return {r.name: (r.custom_invoice_no or "") for r in _dn_page().get_delivery_note_list(
		search=tag, page_length=100, **kw)["data"]}


def _dn_form(dn):
	return _dn_page().get_delivery_note_data(dn)["custom_invoice_no"]


def _lr_sheet(dns):
	return {r.name: (r.invoice_id or "") for r in _dn_page()._lr_rows(dns)}


def _pl_list(so, *names):
	"""{pick list: invoice no} as the Pick List list shows them, for this run's Pick Lists."""
	from alpinos.alpinos_development.page.pick_list_entry.pick_list_entry import get_pick_list_entry_list

	return {r.name: (r.custom_invoice_no or "") for r in get_pick_list_entry_list(sales_order=so, page_length=100)["data"]
		if r.name in names}


def _popup(so):
	from alpinos.sales_order_invoices import get_sales_order_invoices

	return [(i["invoice_no"], i["part_label"], i["pick_list"], i["invoice_pdf"])
		for i in get_sales_order_invoices(so)["invoices"]]


def _counts(so):
	from alpinos.sales_order_invoices import invoice_counts

	return invoice_counts([so]).get(so, 0)


# ── the run ─────────────────────────────────────────────────────────────────────────────


def _run():
	found = frappe.db.sql(
		"""
		SELECT s.name, pl.name pl FROM `tabSales Order` s
		JOIN `tabPick List` pl ON pl.custom_sales_order_id = s.name AND pl.docstatus = 1
		WHERE s.docstatus = 1 AND IFNULL(s.custom_rl_no_invoice, 0) = 0 AND IFNULL(s.custom_only_invoice, 0) = 0
			AND (SELECT COUNT(*) FROM `tabPick List` x WHERE x.custom_sales_order_id = s.name AND x.docstatus < 2) = 1
			AND EXISTS (SELECT 1 FROM `tabPick List Item` i WHERE i.parent = pl.name)
			AND NOT EXISTS (SELECT 1 FROM `tabSales Order Invoice` t WHERE t.parent = s.name)
		ORDER BY s.creation DESC LIMIT 2
		""",
		as_dict=True,
	)
	if len(found) < 2:
		R.append(("FAIL", "two submitted orders with one Pick List each exist on this site", ""))
		return
	ext = frappe.db.get_single_value("Invoice Sync Settings", "pdf_extension") or ".pdf"
	tag = "PPG" + frappe.generate_hash(length=5).upper()
	_in_parts(found[0].name, found[0].pl, tag, ext)
	_not_in_parts(found[1].name, found[1].pl, tag, ext)


def _in_parts(so, pl1, tag, ext):
	inv1, inv2 = f"{tag}-13584", f"{tag}-13708"
	order_pdf = f"/private/files/{inv1}{ext}"
	# part 1 went out on D1 and was invoiced on the order (its own Pick List field stays blank,
	# as on live); the rest of the order moved on to D2
	frappe.db.set_value("Sales Order", so, {"custom_partial_order_allowed": 1, "custom_dispatch_date": D2,
		"custom_invoice_no": inv1, "custom_invoice_pdf": order_pdf, "custom_appointment_required": 1},
		update_modified=False)
	frappe.db.set_value("Pick List", pl1, {"custom_dispatch_date": D1, "custom_invoice_no": ""}, update_modified=False)
	# part 1's Delivery Note was made before the invoice (blank); part 2, made after part 1 was
	# invoiced: its Pick List and Delivery Note copied the order's number
	pl2 = _copy_pick_list(pl1, D2, inv1)
	dn1 = _delivery_note(f"TEST-{tag}-DN1", so, pl1, D1, "")
	dn2 = _delivery_note(f"TEST-{tag}-DN2", so, pl2, D2, inv1)
	both = {dn1, dn2}

	# ── part 2 not invoiced yet: blank, never the order's (part 1's) number ──
	def queue_rows():
		r1, r2 = _queue_row(dn1), _queue_row(dn2)
		_assert(r1 and r2, "the notes are not in the Post Dispatch queue")
		_assert((r1["invoice_no"], r1["invoice_pdf"]) == (inv1, order_pdf), r1)
		_assert((r2["invoice_no"], r2["invoice_pdf"]) == ("", ""), (r2["invoice_no"], r2["invoice_pdf"]))
	check("Post Dispatch queue: part 1 shows the order's invoice, part 2 none yet", queue_rows)
	check("Post Dispatch Invoice No filter: the order's number finds part 1 only",
		lambda: _assert(_queue_finds(inv1, both) == {dn1}, _queue_finds(inv1, both)))
	check("Start Post Dispatch: part 2 does not store the order's number",
		lambda: _assert(_post_dispatch_invoice(dn2) == "", _post_dispatch_invoice(dn2)))
	check("Start Post Dispatch: part 1 stores the order's number",
		lambda: _assert(_post_dispatch_invoice(dn1) == inv1, _post_dispatch_invoice(dn1)))
	check("Delivery Note list: part 2 shows no invoice yet, part 1 the order's",
		lambda: _assert(_dn_list(tag) == {dn1: inv1, dn2: ""}, _dn_list(tag)))
	check("Delivery Note list Invoice No filter: the order's number finds part 1 only",
		lambda: _assert(_dn_list(tag, invoice_no=inv1) == {dn1: inv1}, _dn_list(tag, invoice_no=inv1)))
	check("Delivery Note form: part 2 shows no invoice yet",
		lambda: _assert((_dn_form(dn1), _dn_form(dn2)) == (inv1, ""), (_dn_form(dn1), _dn_form(dn2))))
	check("LR Excel INVOICE ID: part 2 blank, part 1 the order's",
		lambda: _assert(_lr_sheet([dn1, dn2]) == {dn1: inv1, dn2: ""}, _lr_sheet([dn1, dn2])))
	check("Pick List list: part 2 shows no invoice yet, part 1 the order's",
		lambda: _assert(_pl_list(so, pl1, pl2) == {pl1: inv1, pl2: ""}, _pl_list(so, pl1, pl2)))
	check("SI popup: the order's invoice is Part 1, not Part 2",
		lambda: _assert(_popup(so) == [(inv1, "Part 1", pl1, order_pdf)], _popup(so)))
	check("SI count: one invoice so far", lambda: _assert(_counts(so) == 1, _counts(so)))

	draft = _copy_pick_list(pl2, D2, inv1, docstatus=0, minutes=10)
	check("Pick List list: a draft next part does not show the order's number",
		lambda: _assert(_pl_list(so, draft) == {draft: ""}, _pl_list(so, draft)))
	frappe.db.delete("Pick List", draft)

	# ── part 2 gets its own invoice (on its Pick List, PDF attached to the order) ──
	frappe.db.set_value("Pick List", pl2, "custom_invoice_no", inv2, update_modified=False)
	pdf2 = _pdf_file(so, inv2, ext, hashed=True)

	def queue_rows_2():
		r1, r2 = _queue_row(dn1), _queue_row(dn2)
		_assert((r1["invoice_no"], r1["invoice_pdf"]) == (inv1, order_pdf), r1)
		_assert((r2["invoice_no"], r2["invoice_pdf"]) == (inv2, pdf2), (r2["invoice_no"], r2["invoice_pdf"]))
		_assert(r2["invoice_count"] == 2, r2["invoice_count"])
	check("Post Dispatch queue: part 2 shows its own invoice and PDF", queue_rows_2)
	check("Post Dispatch Invoice No filter: part 2 found by its own number",
		lambda: _assert(_queue_finds(inv2, both) == {dn2}, _queue_finds(inv2, both)))
	check("Post Dispatch Invoice No filter: the order's number still finds part 1 only",
		lambda: _assert(_queue_finds(inv1, both) == {dn1}, _queue_finds(inv1, both)))
	check("Start Post Dispatch: part 2 stores its own number",
		lambda: _assert(_post_dispatch_invoice(dn2) == inv2, _post_dispatch_invoice(dn2)))
	check("Delivery Note list: part 2 shows its own invoice",
		lambda: _assert(_dn_list(tag) == {dn1: inv1, dn2: inv2}, _dn_list(tag)))
	check("Delivery Note list Invoice No filter: part 2 found by its own number",
		lambda: _assert(_dn_list(tag, invoice_no=inv2) == {dn2: inv2}, _dn_list(tag, invoice_no=inv2)))
	check("Delivery Note form: part 2 shows its own invoice",
		lambda: _assert(_dn_form(dn2) == inv2, _dn_form(dn2)))
	check("LR Excel INVOICE ID: part 2's own invoice",
		lambda: _assert(_lr_sheet([dn2, dn1]) == {dn1: inv1, dn2: inv2}, _lr_sheet([dn2, dn1])))
	check("Pick List list: part 2 shows its own invoice",
		lambda: _assert(_pl_list(so, pl1, pl2) == {pl1: inv1, pl2: inv2}, _pl_list(so, pl1, pl2)))
	check("SI popup: Part 1 = the order's invoice, Part 2 = its own, each with its PDF",
		lambda: _assert(_popup(so) == [(inv1, "Part 1", pl1, order_pdf), (inv2, "Part 2", pl2, pdf2)], _popup(so)))
	check("SI count: two invoices", lambda: _assert(_counts(so) == 2, _counts(so)))

	# part 2's invoice recorded only on its Delivery Note (its Pick List blank)
	frappe.db.set_value("Pick List", pl2, "custom_invoice_no", "", update_modified=False)
	frappe.db.set_value("Delivery Note", dn2, "custom_invoice_no", inv2, update_modified=False)
	check("part 2's invoice only on its Delivery Note: shown and found on every list", lambda: (
		_assert(_queue_row(dn2)["invoice_no"] == inv2, _queue_row(dn2)["invoice_no"]),
		_assert(_dn_list(tag, invoice_no=inv2) == {dn2: inv2}, _dn_list(tag, invoice_no=inv2)),
		_assert(_pl_list(so, pl2) == {pl2: inv2}, _pl_list(so, pl2)),
		_assert(_popup(so) == [(inv1, "Part 1", pl1, order_pdf), (inv2, "Part 2", pl2, pdf2)], _popup(so))))


def _not_in_parts(so, pl, tag, ext):
	"""One Pick List: every screen shows and finds the order's own number and PDF, as before,
	even when the note still carries an older copy of it."""
	inv, old = f"{tag}-20001", f"{tag}-OLD"
	order_pdf = f"/private/files/{inv}{ext}"
	frappe.db.set_value("Sales Order", so, {"custom_invoice_no": inv, "custom_invoice_pdf": order_pdf,
		"custom_appointment_required": 1}, update_modified=False)
	frappe.db.set_value("Pick List", pl, "custom_invoice_no", "", update_modified=False)
	dn = _delivery_note(f"TEST-{tag}-DNS", so, pl, D1, old)
	one = {dn}

	check("one part: Post Dispatch queue shows the order's invoice and PDF", lambda: _assert(
		(_queue_row(dn)["invoice_no"], _queue_row(dn)["invoice_pdf"]) == (inv, order_pdf), _queue_row(dn)))
	check("one part: Post Dispatch filter finds it by the order's number, not the note's copy", lambda: (
		_assert(_queue_finds(inv, one) == one, _queue_finds(inv, one)),
		_assert(_queue_finds(old, one) == set(), _queue_finds(old, one))))
	check("one part: Start Post Dispatch stores the order's number",
		lambda: _assert(_post_dispatch_invoice(dn) == inv, _post_dispatch_invoice(dn)))
	check("one part: Delivery Note list, filter, form and LR Excel read the order's number", lambda: (
		_assert(_dn_list(f"TEST-{tag}-DNS") == {dn: inv}, _dn_list(f"TEST-{tag}-DNS")),
		_assert(_dn_list(f"TEST-{tag}-DNS", invoice_no=inv) == {dn: inv}, "filter"),
		_assert(_dn_list(f"TEST-{tag}-DNS", invoice_no=old) == {}, "the note's own copy was searched"),
		_assert(_dn_form(dn) == inv, _dn_form(dn)),
		_assert(_lr_sheet([dn]) == {dn: inv}, _lr_sheet([dn]))))
	check("one part: Pick List list shows the order's number",
		lambda: _assert(_pl_list(so, pl) == {pl: inv}, _pl_list(so, pl)))
	check("one part: SI popup lists the order's invoice with its PDF, no part label",
		lambda: _assert((inv, "", pl, order_pdf) in _popup(so) or (inv, "", "", order_pdf) in _popup(so), _popup(so)))
