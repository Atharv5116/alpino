"""Accounts Format Report download tracking (spec Sections 1.2, 1.6, 12.3, 12.6, 12.8, 16.7, 17.15, 17.16).

The flag and its history live on the Sales Order and on each Pick List (an Only Invoice order:
the Sales Order alone). Every successful export already writes one Accounts Format Export Log per
row (Changes(HP) #110); the same transaction now also:

  * sets Accounts Format Report Downloaded (never reset afterwards), First / Last Downloaded At,
    Download Count and Last Downloaded By on each record in the file and on its order,
  * clears Re-download Required on those records,
  * writes one Activity Log per record ("downloaded for the first time" / "again" / "Revised").

Before the file is built, records with an unresolved request are taken out of it (spec 12.8) and
are left untouched: no timestamp, no count, no flag, Re-download Required kept.
"""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import cint, now_datetime

from alpinos.order_requests.common import PL, SO

EXCLUDED_MESSAGE = _(
	"Some records have been excluded from the Accounts Format Report because Change or Cancellation "
	"Requests are pending or awaiting execution. Kindly resolve the applicable requests before "
	"downloading these records."
)

FLAG_FIELDS = (
	"custom_afr_downloaded", "custom_afr_first_downloaded_at", "custom_afr_last_downloaded_at",
	"custom_afr_download_count", "custom_afr_last_downloaded_by", "custom_afr_redownload_required",
	"custom_afr_history_review", "custom_invoice_relink_pending",
)


def _fields(insert_after):
	common = {"read_only": 1, "no_copy": 1, "allow_on_submit": 1, "print_hide": 1, "report_hide": 0}
	return [
		dict(common, fieldname="custom_afr_section", fieldtype="Section Break", label="Accounts Format Report",
			insert_after=insert_after, collapsible=1, hidden=1),
		dict(common, fieldname="custom_afr_downloaded", fieldtype="Check", label="Accounts Format Report Downloaded",
			insert_after="custom_afr_section", in_standard_filter=0),
		dict(common, fieldname="custom_afr_first_downloaded_at", fieldtype="Datetime", label="First Downloaded At",
			insert_after="custom_afr_downloaded"),
		dict(common, fieldname="custom_afr_last_downloaded_at", fieldtype="Datetime", label="Last Downloaded At",
			insert_after="custom_afr_first_downloaded_at"),
		dict(common, fieldname="custom_afr_cb1", fieldtype="Column Break", insert_after="custom_afr_last_downloaded_at"),
		dict(common, fieldname="custom_afr_download_count", fieldtype="Int", label="Download Count",
			insert_after="custom_afr_cb1"),
		dict(common, fieldname="custom_afr_last_downloaded_by", fieldtype="Link", options="User",
			label="Last Downloaded By", insert_after="custom_afr_download_count"),
		dict(common, fieldname="custom_afr_redownload_required", fieldtype="Check", label="Re-download Required",
			insert_after="custom_afr_last_downloaded_by"),
		dict(common, fieldname="custom_afr_history_review", fieldtype="Check", label="Download History Under Review",
			insert_after="custom_afr_redownload_required"),
		dict(common, fieldname="custom_invoice_relink_pending", fieldtype="Check", label="Invoice Linking Pending",
			insert_after="custom_afr_history_review"),
	]


def setup():
	create_custom_fields(
		{
			SO: _fields("custom_invoice_pdf" if frappe.db.has_column(SO, "custom_invoice_pdf") else "po_no"),
			PL: _fields("custom_invoice_no" if frappe.db.has_column(PL, "custom_invoice_no") else "custom_dispatch_date"),
		},
		ignore_validate=True,
	)


# ── marking a download ──────────────────────────────────────────────────────
def mark_downloaded(keys, source, when=None, user=None):
	"""Mark every record (sales order, pick list or '') in a successful export."""
	from alpinos.order_requests import logs

	when = when or now_datetime()
	user = user or frappe.session.user
	by_order = {}
	for so, pl in keys:
		if so:
			by_order.setdefault(so, set()).add(pl or "")
	for so, pls in by_order.items():
		for pl in sorted(p for p in pls if p):
			_mark(PL, pl, when, user, so=so, pl=pl, source=source)
		_mark(SO, so, when, user, so=so, pl=None, source=source, record_level=("" in pls))


def _mark(doctype, name, when, user, so, pl, source, record_level=True):
	from alpinos.order_requests import logs

	if not frappe.db.has_column(doctype, "custom_afr_downloaded"):
		return
	row = frappe.db.get_value(
		doctype, name,
		["custom_afr_downloaded", "custom_afr_first_downloaded_at", "custom_afr_download_count",
		 "custom_afr_redownload_required"],
		as_dict=True,
	)
	if not row:
		return
	first = not cint(row.custom_afr_downloaded)
	revised = cint(row.custom_afr_redownload_required)
	count = cint(row.custom_afr_download_count) + 1
	values = {
		"custom_afr_downloaded": 1,
		"custom_afr_last_downloaded_at": when,
		"custom_afr_download_count": count,
		"custom_afr_last_downloaded_by": user,
		"custom_afr_redownload_required": 0,
		"custom_afr_history_review": 0,
	}
	if first or not row.custom_afr_first_downloaded_at:
		values["custom_afr_first_downloaded_at"] = when
	frappe.db.set_value(doctype, name, values, update_modified=False)
	# the order-level row of an order with Pick Lists is not a record of its own: its download is
	# already logged against each Pick List
	if doctype == SO and not record_level:
		return
	if first:
		activity = "Accounts Format Report downloaded for the first time"
	elif revised:
		activity = "Revised Accounts Format Report downloaded"
	else:
		activity = "Accounts Format Report downloaded again"
	logs.activity(
		activity,
		reference=(doctype, name),
		sales_order=so,
		pick_list=pl,
		details=_("Download count: {0} ({1})").format(count, source),
		performed_by=user,
		at=when,
		event_key=f"afr:{doctype}:{name}:{count}",
	)


# ── exclusions (spec 12.8) ──────────────────────────────────────────────────
def row_key(row):
	from alpinos.afr_export import row_key as key

	return key(row)


def split_rows(rows):
	"""(rows that may go into the file, excluded references)."""
	from alpinos.order_requests.restrictions import export_blocked

	keys = {row_key(r) for r in rows if r.get("_sales_order") or r.get("sales_order_id")}
	blocked = export_blocked(keys) if keys else set()
	if not blocked:
		return rows, []
	keep = [r for r in rows if row_key(r) not in blocked]
	refs = []
	seen = set()
	for r in rows:
		k = row_key(r)
		if k in blocked and k not in seen:
			seen.add(k)
			refs.append(r.get("sales_order_id") or k[0])
	return keep, refs


@frappe.whitelist()
def get_export_exclusions(filters=None):
	"""The records the next export of these filters will leave out, for the message."""
	from frappe.desk.query_report import run as run_report

	from alpinos.afr_export import REPORT

	# the same rows the Export will read: a prepared report's stored result (the sites run the
	# report prepared, as it is slow), else a fresh run
	filters = frappe.parse_json(filters or "{}") or {}
	data = run_report(REPORT, frappe.as_json(filters), are_default_filters=False) or {}
	rows = [r for r in (data.get("result") or []) if isinstance(r, dict)]
	_keep, refs = split_rows(rows)
	return {"excluded": refs, "message": EXCLUDED_MESSAGE if refs else ""}


# ── Revised Orders – Re-download Required filter (spec 12.6) ────────────────
def revised_keys(keys):
	"""The row keys whose record is marked Re-download Required."""
	pls = [pl for _so, pl in keys if pl]
	sos = [so for so, pl in keys if so and not pl]
	flagged_pl = set(
		frappe.get_all(PL, filters={"name": ("in", pls), "custom_afr_redownload_required": 1}, pluck="name")
	) if pls and frappe.db.has_column(PL, "custom_afr_redownload_required") else set()
	flagged_so = set(
		frappe.get_all(SO, filters={"name": ("in", sos), "custom_afr_redownload_required": 1}, pluck="name")
	) if sos and frappe.db.has_column(SO, "custom_afr_redownload_required") else set()
	return {(so, pl) for so, pl in keys if (pl and pl in flagged_pl) or (not pl and so in flagged_so)}


def mark_revised(so, pick_lists):
	"""An approved change was applied: these records need a fresh download (spec 12.6). Only a
	record already downloaded is marked; the rest are not downloaded yet anyway."""
	if pick_lists:
		for pl in pick_lists:
			if cint(frappe.db.get_value(PL, pl, "custom_afr_downloaded")):
				frappe.db.set_value(PL, pl, "custom_afr_redownload_required", 1, update_modified=False)
	elif cint(frappe.db.get_value(SO, so, "custom_afr_downloaded")):
		frappe.db.set_value(SO, so, "custom_afr_redownload_required", 1, update_modified=False)


# ── history initialisation (spec 17.16) ─────────────────────────────────────
def logging_started_at():
	"""When the Accounts Format Export Log began recording (its DocType was installed)."""
	return frappe.db.get_value("DocType", "Accounts Format Export Log", "creation")


def initialise_history(dry_run=False):
	"""Set the download flag and history of existing records from the Accounts Format Export Log.

	  * logged exports: flag Yes, first/last/count/by from the log, one Activity Log per export;
	  * eligible before logging began and never logged: uncertain, marked for review (flag left No,
	    no assumed timestamps);
	  * eligible only after logging began and never logged: reliably not downloaded, left alone.
	"""
	from alpinos.order_requests import logs

	started = logging_started_at()
	stats = frappe._dict(logged_pl=0, logged_so=0, review_pl=0, review_so=0, activities=0)
	rows = frappe.db.sql(
		"""
		SELECT name, sales_order, IFNULL(pick_list, '') AS pick_list, exported_on, exported_by, source
		FROM `tabAccounts Format Export Log`
		ORDER BY exported_on ASC, creation ASC
		""",
		as_dict=True,
	) if frappe.db.table_exists("Accounts Format Export Log") else []
	by_record, by_order = {}, {}
	for r in rows:
		by_record.setdefault((r.sales_order, r.pick_list), []).append(r)
		by_order.setdefault(r.sales_order, {}).setdefault(r.exported_on, r)
	if not dry_run:
		for (so, pl), hist in by_record.items():
			doctype, name = (PL, pl) if pl else (SO, so)
			if not frappe.db.exists(doctype, name):
				continue
			_set_history(doctype, name, hist)
			stats["logged_pl" if pl else "logged_so"] += 1
			for i, h in enumerate(hist, 1):
				logs.activity(
					"Accounts Format Report downloaded for the first time" if i == 1 else "Accounts Format Report downloaded again",
					reference=(doctype, name), sales_order=so, pick_list=pl or None,
					details=_("Download count: {0} ({1}, from the export log)").format(i, h.source or "export"),
					performed_by=h.exported_by, at=h.exported_on, event_key=f"afrlog:{h.name}",
				)
				stats.activities += 1
		for so, stamps in by_order.items():
			if (so, "") in by_record or not frappe.db.exists(SO, so):
				continue
			_set_history(SO, so, list(stamps.values()))
			stats.logged_so += 1

	if started:
		# Pick Lists submitted before the log existed, still active, never logged
		pls = frappe.db.sql(
			"""
			SELECT pl.name, pl.custom_sales_order_id AS so FROM `tabPick List` pl
			INNER JOIN `tabSales Order` so ON so.name = pl.custom_sales_order_id
			WHERE pl.docstatus = 1 AND so.docstatus = 1 AND IFNULL(so.custom_rl_no_invoice, 0) = 0
				AND IFNULL(pl.custom_afr_downloaded, 0) = 0
				AND COALESCE(pl.custom_submitted_on, pl.modified) < %(started)s
			""",
			{"started": started},
			as_dict=True,
		)
		logged = {pl for (_so, pl) in by_record if pl}
		for p in pls:
			if p.name in logged:
				continue
			stats.review_pl += 1
			if not dry_run:
				frappe.db.set_value(PL, p.name, "custom_afr_history_review", 1, update_modified=False)
		if frappe.db.has_column(SO, "custom_only_invoice"):
			sos = frappe.db.sql_list(
				"""
				SELECT name FROM `tabSales Order`
				WHERE docstatus = 1 AND IFNULL(custom_only_invoice, 0) = 1 AND IFNULL(custom_rl_no_invoice, 0) = 0
					AND IFNULL(custom_afr_downloaded, 0) = 0 AND modified < %(started)s
				""",
				{"started": started},
			)
			logged_so = {so for (so, pl) in by_record if not pl}
			for so in sos:
				if so in logged_so:
					continue
				stats.review_so += 1
				if not dry_run:
					frappe.db.set_value(SO, so, "custom_afr_history_review", 1, update_modified=False)
	return stats


def _set_history(doctype, name, hist):
	hist = sorted(hist, key=lambda h: h.exported_on)
	frappe.db.set_value(
		doctype, name,
		{
			"custom_afr_downloaded": 1,
			"custom_afr_first_downloaded_at": hist[0].exported_on,
			"custom_afr_last_downloaded_at": hist[-1].exported_on,
			"custom_afr_download_count": len(hist),
			"custom_afr_last_downloaded_by": hist[-1].exported_by,
			"custom_afr_history_review": 0,
		},
		update_modified=False,
	)


@frappe.whitelist()
def review_list():
	"""Records whose download history is uncertain (spec 17.16), for Accounts to settle."""
	from alpinos.order_requests.common import assert_can_decide

	assert_can_decide()
	out = []
	for r in frappe.get_all(PL, filters={"custom_afr_history_review": 1, "docstatus": 1},
			fields=["name", "custom_sales_order_id", "custom_dispatch_date", "custom_invoice_no"], limit=2000):
		out.append({"doctype": PL, "name": r.name, "sales_order": r.custom_sales_order_id,
			"dispatch_date": r.custom_dispatch_date, "invoice_no": r.custom_invoice_no})
	for r in frappe.get_all(SO, filters={"custom_afr_history_review": 1, "docstatus": 1},
			fields=["name", "custom_dispatch_date", "custom_invoice_no"], limit=2000):
		out.append({"doctype": SO, "name": r.name, "sales_order": r.name,
			"dispatch_date": r.custom_dispatch_date, "invoice_no": r.custom_invoice_no})
	return out


@frappe.whitelist()
def settle_review(records, downloaded):
	"""Accounts settles uncertain records: downloaded (lock them) or not (existing workflow).
	No timestamps are assumed; the decision itself is logged."""
	from alpinos.order_requests import logs
	from alpinos.order_requests.common import assert_can_decide

	assert_can_decide()
	records = frappe.parse_json(records) if isinstance(records, str) else records
	downloaded = cint(downloaded)
	done = 0
	for rec in records or []:
		doctype, name = rec.get("doctype"), rec.get("name")
		if doctype not in (SO, PL) or not cint(frappe.db.get_value(doctype, name, "custom_afr_history_review")):
			continue
		values = {"custom_afr_history_review": 0}
		if downloaded:
			values["custom_afr_downloaded"] = 1
		frappe.db.set_value(doctype, name, values, update_modified=False)
		so = name if doctype == SO else frappe.db.get_value(PL, name, "custom_sales_order_id")
		if downloaded and doctype == PL and so:
			frappe.db.set_value(SO, so, "custom_afr_downloaded", 1, update_modified=False)
		logs.activity(
			"Download history reviewed",
			reference=(doctype, name), sales_order=so, pick_list=name if doctype == PL else None,
			details=_("Marked as downloaded (no download date on record)") if downloaded else _("Marked as not downloaded"),
		)
		done += 1
	return {"updated": done}
