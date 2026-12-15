"""An order is either saved or reported as failed, and alerts go out after the save.

Run:  bench --site <local or UAT site> execute alpinos.save_safety_test.run

The import checks run Frappe's own Data Import on a small file, with a second database
connection that clashes with it the way another save did on live on 11 Dec 2026. A deadlock
only means something with real commits, so this test commits, and deletes what it made.
"""

import csv
import io
import threading
import time

import frappe
from frappe.utils import add_days, today

from alpinos import save_safety
from alpinos import so_notifications as son

LIVE_SITES = ("erp.alpino.co.in",)
RES = []


def check(label, fn):
	try:
		fn()
		RES.append(("PASS", label, ""))
	except AssertionError as e:
		RES.append(("FAIL", label, str(e)[:900]))
	except Exception as e:
		RES.append(("ERROR", label, f"{type(e).__name__}: {e}"[:900]))


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


class OtherSave:
	"""A second, bigger save on its own connection. It holds `rows` (Notification Settings
	names) in the given order, pausing between them; the database undoes the smaller save of
	a deadlock, so this one changes many rows first and is rolled back at the end."""

	def __init__(self, rows, pause=2):
		from frappe.database import get_db

		c = frappe.conf
		db = get_db(socket=c.db_socket, host=c.db_host, port=c.db_port, user=c.db_user or c.db_name,
			password=c.db_password, cur_db_name=c.db_name)
		db.connect()
		self.conn, self.rows, self.pause = db._conn, rows, pause
		self.error, self.holding = None, threading.Event()
		self.thread = threading.Thread(target=self._work)

	def _work(self):
		try:
			cur = self.conn.cursor()
			_isolation_as_live(cur.execute)
			cur.execute("update `tabDocField` set idx = idx + 100000 order by name limit 3000")
			for row in self.rows:
				cur.execute("update `tabNotification Settings` set seen = 1 - seen where name = %s", (row,))
				self.holding.set()
				time.sleep(self.pause)
		except Exception as e:
			self.error = e
		finally:
			self.holding.set()
			self.conn.rollback()
			self.conn.close()

	def start(self):
		self.thread.start()
		self.holding.wait(30)
		return self

	def finish(self):
		self.thread.join(60)


def _isolation_as_live(execute):
	"""Live runs with this off; a newer MariaDB has it on, and an older one does not have it."""
	try:
		execute("set session innodb_snapshot_isolation = OFF")
	except Exception:
		pass


def _deadlock_here(users):
	"""Lose a deadlock on this connection; the caller sees the error a save would."""
	frappe.db.sql("update `tabNotification Settings` set seen = 1 - seen where name = %s", (users[0],))
	other = OtherSave([users[1], users[0]], pause=1).start()
	try:
		frappe.db.sql("update `tabNotification Settings` set seen = 1 - seen where name = %s", (users[1],))
	finally:
		other.finish()


class Patched:
	def __init__(self, owner, name, value):
		self.owner, self.name, self.value = owner, name, value

	def __enter__(self):
		self.real = getattr(self.owner, self.name)
		setattr(self.owner, self.name, self.value)
		return self.real

	def __exit__(self, *args):
		setattr(self.owner, self.name, self.real)


# ---------------------------------------------------------------------------
# A real import
# ---------------------------------------------------------------------------
HEAD = ["company", "naming_series", "customer", "order_type", "transaction_date", "custom_channel",
	"custom_site_name", "custom_billing_address_text", "custom_billing_gstin", "custom_shipping_address_text",
	"custom_shipping_gstin", "po_no", "custom_po_date", "custom_po_expiry_date", "delivery_date",
	"custom_dispatch_date"]
ITEM = ["item_code", "qty", "custom_customer_mrp", "custom_flat_discount", "custom_selling_price", "custom_box"]


def _template_so():
	return frappe.db.sql(
		"""select so.name from `tabSales Order` so
		where so.docstatus = 1 and so.custom_channel like 'E-com%%' and ifnull(so.custom_site_name, '') != ''
			and (select count(*) from `tabSales Order Item` i where i.parent = so.name) between 2 and 6
		order by so.creation desc limit 1"""
	)[0][0]


def _import(tag, count=3):
	"""Import `count` orders (Submit After Import on); returns the log, one row per order."""
	from frappe.core.doctype.data_import.data_import import start_import

	src = frappe.get_doc("Sales Order", _template_so())
	out = io.StringIO()
	rows = csv.writer(out)
	rows.writerow(HEAD + ["items." + f for f in ITEM])
	for n in range(1, count + 1):
		head = {f: src.get(f) for f in HEAD}
		head.update(
			po_no=f"{tag}-{n}", transaction_date=today(), custom_po_date=today(),
			custom_po_expiry_date=add_days(today(), 20), delivery_date=add_days(today(), 10),
			custom_dispatch_date=add_days(today(), 3),
		)
		for k, item in enumerate(src.items[:2]):
			rows.writerow([(head[f] or "") if not k else "" for f in HEAD] + [item.get(f) or "" for f in ITEM])
	file = frappe.get_doc(doctype="File", file_name=f"{tag}.csv", is_private=1, content=out.getvalue()).insert()
	di = frappe.get_doc(
		doctype="Data Import", reference_doctype="Sales Order", import_type="Insert New Records",
		submit_after_import=1, mute_emails=1, import_file=file.file_url,
	).insert()
	frappe.db.commit()
	F.imports.append(di.name)
	start_import(di.name)
	di.reload()
	log = frappe.get_all("Data Import Log", {"data_import": di.name},
		["success", "docname", "messages", "exception", "row_indexes"], order_by="log_index")
	return frappe._dict(status=di.status, log=log, warnings=di.template_warnings,
		saved=frappe.get_all("Sales Order", {"po_no": ("like", f"{tag}-%")}, ["name", "po_no", "docstatus"], order_by="po_no"))


def _on_submit_of(po_no, act):
	"""Run `act` at the point where the order with this PO sends its alert."""
	real = son.n01_so_submitted

	def step(doc):
		if doc.po_no == po_no:
			return act(lambda: real(doc))
		return real(doc)

	return Patched(son, "n01_so_submitted", step)


F = frappe._dict()


def _clash_at_alert():
	"""The live case: another save holds the bell rows of the same people the other way round."""
	tag = f"{F.tag}A"
	others = []

	def act(alert):
		others.append(OtherSave([F.users[1], F.users[0]]).start())
		alert()

	with _on_submit_of(f"{tag}-1", act):
		F.live = _import(tag)
	for o in others:
		o.finish()
	F.other = others


def _all_saved():
	got = F.live
	_assert(got.status == "Success", (got.status, got.warnings, [l.exception for l in got.log if not l.success][:1]))
	_assert([s.po_no for s in got.saved] == [f"{F.tag}A-{n}" for n in (1, 2, 3)], ("saved", got.saved))
	_assert(all(s.docstatus == 1 for s in got.saved), got.saved)


def _numbers_differ():
	names = [l.docname for l in F.live.log]
	_assert(len(set(names)) == 3, names)
	_assert(sorted(names) == sorted(s.name for s in F.live.saved), (names, F.live.saved))


def _alerts_queued():
	names = [l.docname for l in F.live.log]
	got = [m["docname"] for m in F.queued]
	_assert(got == names, ("queued", got, "orders", names))
	_assert(not frappe.db.exists("Notification Log", {"document_name": ("in", names)}), "an alert was written during the save")


def _alerts_arrive():
	"""The job meets the same clash, and everybody still gets one bell alert per order."""
	_assert(F.queued, "nothing was queued")
	frappe.db.commit()
	other = OtherSave([F.users[1], F.users[0]], pause=1).start()
	try:
		for message in F.queued:
			save_safety.deliver(**message)
	finally:
		other.finish()
	for name in {m["docname"] for m in F.queued}:
		got = sorted(frappe.get_all("Notification Log", {"document_name": name, "type": "Alert"}, pluck="for_user"))
		_assert(got == sorted(F.users), ("bell", name, got, F.users))
	_assert(F.other[0].error is None and other.error is None, ("the other save", F.other[0].error, other.error))


def _hidden_error_is_failed():
	"""Whatever hides the deadlock, the import must not call that order a success."""
	tag = f"{F.tag}B"

	def act(alert):
		try:
			_deadlock_here(F.users)
		except Exception:
			frappe.log_error(title=f"{F.tag} hidden on purpose")

	with _on_submit_of(f"{tag}-2", act):
		got = _import(tag)
	_assert(got.status == "Partial Success", (got.status, [(l.success, l.docname, l.row_indexes) for l in got.log], got.saved))
	_assert([s.po_no for s in got.saved] == [f"{tag}-1", f"{tag}-3"], got.saved)
	ok = [l.docname for l in got.log if l.success]
	_assert(sorted(ok) == sorted(s.name for s in got.saved), ("logged as Success", ok, "saved", got.saved))
	failed = [l for l in got.log if not l.success]
	_assert(len(failed) == 1 and "was not saved" in (failed[0].messages or ""), failed)


def _hidden_error_on_a_saved_draft():
	"""Submitting by hand: the draft is there already, so the check looks at its docstatus."""
	so = frappe.copy_doc(frappe.get_doc("Sales Order", F.live.saved[0].name))
	so.update(dict(po_no=f"{F.tag}D-1", docstatus=0, payment_schedule=[], payment_terms_template=None))
	so.insert()
	frappe.db.commit()

	def act(alert):
		try:
			_deadlock_here(F.users)
		except Exception:
			pass

	told = False
	with _on_submit_of(so.po_no, act):
		try:
			so.submit()
		except save_safety.SaveUndoneError:
			told = True
	frappe.db.rollback()
	_assert(told, "the user was told the order is submitted")
	_assert(frappe.db.get_value("Sales Order", so.name, "docstatus") == 0, "not a draft")
	so = frappe.get_doc("Sales Order", so.name)
	so.submit()
	frappe.db.commit()
	_assert(frappe.db.get_value("Sales Order", so.name, "docstatus") == 1, "second try not submitted")


def _raised_error_is_failed():
	"""The alert step itself no longer hides it, and the message says what to do."""
	tag = f"{F.tag}C"
	with _on_submit_of(f"{tag}-1", lambda alert: _deadlock_here(F.users)):
		got = _import(tag, 2)
	_assert(got.status == "Partial Success", (got.status, got.log))
	_assert([s.po_no for s in got.saved] == [f"{tag}-2"], got.saved)
	failed = [l for l in got.log if not l.success]
	_assert(len(failed) == 1 and "Please try again" in (failed[0].messages or ""), failed)


# ---------------------------------------------------------------------------
# The parts
# ---------------------------------------------------------------------------
def _undone_codes():
	db_error = frappe.db.OperationalError
	for e, want in (
		(db_error(1213, "deadlock"), True),
		(db_error(1020, "record has changed"), True),
		(frappe.QueryDeadlockError(db_error(1213, "deadlock")), True),
		(save_safety.SaveUndoneError("x"), True),
		(db_error(1205, "lock wait timeout"), False),
		(frappe.QueryTimeoutError(db_error(1205, "lock wait timeout")), False),
		(frappe.ValidationError("1213"), False),
		(ValueError(), False),
	):
		_assert(save_safety.save_was_undone(e) is want, (repr(e), want))


def _failed_save_sends_nothing():
	before = len(F.queued)
	save_safety.alert_after_save(F.users, "never", "Sales Order", "X")
	frappe.db.rollback()
	frappe.db.commit()
	_assert(len(F.queued) == before, F.queued[before:])


def _bulk_row_rolled_back():
	"""Only the alerts of the rows that were kept go out."""
	from alpinos.bulk_dispatch import _run_each

	before = len(F.queued)

	def worker(name):
		save_safety.alert_after_save(F.users, name, "Sales Order", name)
		if name == "bad":
			frappe.throw("no stock")
		return {"skipped": "nothing to do"} if name == "skip" else {}

	out = _run_each(["one", "bad", "skip", "two"], worker)
	_assert([d["name"] for d in out["done"]] == ["one", "two"], out)
	_assert([m["docname"] for m in F.queued[before:]] == ["one", "two"], F.queued[before:])


def _bulk_undone_is_not_done():
	"""A deadlock undoes the rows before it too, so the batch may not report them as done."""
	from alpinos.bulk_dispatch import _run_each

	before = len(F.queued)

	def worker(name):
		save_safety.alert_after_save(F.users, name, "Sales Order", name)
		if name == "second":
			_deadlock_here(F.users)
		return {}

	try:
		out = _run_each(["first", "second"], worker)
	except save_safety.SaveUndoneError:
		out = None
	frappe.db.rollback()
	_assert(out is None, ("reported", out))
	_assert(len(F.queued) == before, "alerts went out for a batch that was not saved")


def _queue_down():
	"""A saved record stays saved, and is not reported as failed, when no job can be queued."""

	def down(*args, **kwargs):
		raise ConnectionError(f"{F.tag} queue down")

	with Patched(frappe, "enqueue", down):
		save_safety.alert_after_save(F.users, "x", "Sales Order", "X")
		frappe.db.commit()
	_assert(frappe.db.exists("Error Log", {"method": "Alert not sent", "error": ("like", f"%{F.tag} queue down%")}), "not logged")


def _deleted_since():
	save_safety.deliver(F.users, F.tag, "Sales Order", f"{F.tag}-NONE")
	_assert(not frappe.db.exists("Notification Log", {"document_name": f"{F.tag}-NONE"}), "alert about a deleted order")


def _approval_dm_waits():
	"""Leave, expense and attendance approvals use the same bot, and wait for the save too."""
	from alpinos.raven_notifications import _send_dm

	before, sent = len(F.queued), []
	bot = frappe._dict(send_direct_message=lambda *a, **k: sent.append(a))
	_send_dm(bot, F.users[0], "hello", frappe._dict(doctype="Leave Application", name="LA"))
	_assert(not sent and len(F.queued) == before, "sent during the save")
	frappe.db.commit()
	_assert([(m["users"], m["docname"], m["bell"]) for m in F.queued[before:]] == [([F.users[0]], "LA", False)], F.queued[before:])


# ---------------------------------------------------------------------------
def run():
	if frappe.local.site in LIVE_SITES:
		frappe.throw("This test commits Sales Orders. Run it on a local or UAT site.")
	RES.clear()
	frappe.set_user("Administrator")
	frappe.db.commit()
	_isolation_as_live(frappe.db.sql)
	F.clear()
	F.tag = "SST" + frappe.generate_hash(length=6).upper()
	F.started, F.imports, F.queued = frappe.utils.now_datetime(), [], []
	F.series = frappe.db.sql("select name, current from tabSeries where name like 'SOR-%%'", as_dict=True)
	F.users = [u for u in son._role_users(son.WAREHOUSE) if u not in ("Administrator", "Guest")]
	real_enqueue = frappe.enqueue

	def enqueue(method, *args, **kwargs):
		if method != "alpinos.save_safety.deliver":
			return real_enqueue(method, *args, **kwargs)
		F.queued.append({k: v for k, v in kwargs.items() if k not in ("queue", "now")})

	try:
		with Patched(frappe, "enqueue", enqueue):
			_assert(len(F.users) > 1, "needs two warehouse users")
			_clash_at_alert()
			check("import with a clash at the alert: every order is saved", _all_saved)
			check("every order has its own number, and the log names the saved ones", _numbers_differ)
			check("the alerts wait for the save and are queued once per order", _alerts_queued)
			check("the alerts arrive, even when they meet the same clash", _alerts_arrive)
			check("an order lost to a hidden error is logged as Failed", _hidden_error_is_failed)
			check("submitting a draft by hand: a lost submit is reported, and works on the second try", _hidden_error_on_a_saved_draft)
			check("a deadlock in the alert step is logged as Failed with a clear message", _raised_error_is_failed)
			check("only the errors that undo a save count as one", _undone_codes)
			check("a save that fails sends no alert", _failed_save_sends_nothing)
			check("bulk: a row that is rolled back sends no alert", _bulk_row_rolled_back)
			check("bulk: a batch the database undid is not reported as done", _bulk_undone_is_not_done)
			check("a record stays saved when the queue is down", _queue_down)
			check("no alert about a record deleted since", _deleted_since)
			check("approval messages wait for the save too", _approval_dm_waits)
	finally:
		_cleanup()

	width = max([len(r[1]) for r in RES] or [1])
	for status, label, detail in RES:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	print(f"{sum(1 for r in RES if r[0] == 'PASS')}/{len(RES)} passed")
	return RES


def _cleanup():
	frappe.db.rollback()
	orders = frappe.get_all("Sales Order", {"po_no": ("like", f"{F.tag}%")}, pluck="name")
	for name in orders:
		for df in frappe.get_meta("Sales Order").get_table_fields():
			frappe.db.delete(df.options, {"parent": name, "parenttype": "Sales Order"})
		for dt, field in (("Notification Log", "document_name"), ("Version", "docname"), ("Comment", "reference_name"),
			("Raven Message", "link_document"), ("Payment Ledger Entry", "voucher_no"), ("Activity Log", "reference_name")):
			if frappe.db.table_exists(dt) and frappe.db.has_column(dt, field):
				frappe.db.delete(dt, {field: name})
		frappe.db.delete("Sales Order", {"name": name})
	for name in F.imports:
		frappe.db.delete("Data Import Log", {"data_import": name})
		frappe.db.delete("Data Import", {"name": name})
	for name in frappe.get_all("File", {"file_name": ("like", f"{F.tag}%")}, pluck="name"):
		frappe.delete_doc("File", name, force=True, ignore_permissions=True)
	frappe.db.delete("Deleted Document", {"creation": (">=", F.started), "data": ("like", f"%{F.tag}%")})
	frappe.db.delete("Error Log", {"creation": (">=", F.started), "error": ("like", f"%{F.tag}%")})
	for s in F.series:
		if not frappe.db.sql("select name from `tabSales Order` where creation >= %s limit 1", F.started):
			frappe.db.sql("update tabSeries set current = %s where name = %s", (s.current, s.name))
	frappe.db.commit()
