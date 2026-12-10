"""Raven search keeps its index up to date (alpinos/raven_search_sync.py, 10 Dec 2026).

Needs Raven's search index on the site (`bench --site <site> execute
frappe.search.sqlite_search.build_index --kwargs "{'search_class_path':
'raven.api.search.RavenSearch', 'force': True}"`). TEST sites only: the database is rolled back and
the test's own messages are taken out of the index again.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.raven_search_sync_test.run
"""

import frappe
from frappe.utils import add_to_date, now_datetime

from alpinos import raven_search_sync as RS

R = []
MSG = RS.RAVEN_MESSAGE


def check(label, fn):
	try:
		fn()
		R.append(("PASS", label, ""))
	except AssertionError as e:
		R.append(("FAIL", label, str(e)))
	except Exception as e:
		import traceback

		R.append(("ERR ", label, f"{type(e).__name__}: {e} @ {traceback.format_exc().splitlines()[-3].strip()}"))
	finally:
		frappe.set_user("Administrator")


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	made = []
	try:
		_run(made)
	finally:
		frappe.db.commit = real_commit
		frappe.db.rollback()
		search = RS._search()
		for name in made:
			if search:
				search.remove_doc(MSG, name)
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)} {detail}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")


def _in_index(name):
	return bool(RS._search().sql("SELECT 1 FROM search_fts WHERE name = ?", (name,), read_only=True))


def _found(word):
	rows = RS._search().sql("SELECT name FROM search_fts WHERE search_fts MATCH ?", (f'"{word}"*',), read_only=True)
	return {r[0] for r in rows}


def _message(word, made):
	"""A text message in an ordinary channel, sent by one of its members."""
	row = frappe.db.sql(
		"""
		SELECT m.channel_id, m.user_id FROM `tabRaven Channel Member` m
		JOIN `tabRaven Channel` c ON c.name = m.channel_id
		WHERE IFNULL(c.is_thread, 0) = 0 AND IFNULL(c.is_archived, 0) = 0
		ORDER BY c.modified DESC LIMIT 1
		""",
		as_dict=True,
	)[0]
	frappe.set_user(row.user_id)
	try:
		doc = frappe.get_doc(
			{"doctype": MSG, "channel_id": row.channel_id, "message_type": "Text", "text": f"<p>stock check {word} today</p>"}
		)
		doc.insert(ignore_permissions=True)
	finally:
		frappe.set_user("Administrator")
	made.append(doc.name)
	return doc


def _run(made):
	_assert(RS._search() is not None, "this site has no Raven search index: build it first (see the docstring)")
	word = "zq" + frappe.generate_hash(length=8).lower()
	queued = []
	real_enqueue = frappe.enqueue

	def _capture(method, *args, **kw):
		queued.append((method, kw))

	def _frappe_skips():
		_assert(RS.frappe_skips_raven(), "Frappe's update already reaches Raven here: nothing to cover")

	check("Frappe's index update stops before Raven (ERPNext Item search is off and listed first)", _frappe_skips)

	def _bug():
		frappe.enqueue = _capture
		try:
			doc = _message(word, made)
		finally:
			frappe.enqueue = real_enqueue
		from frappe.search.sqlite_search import update_doc_index

		update_doc_index(doc)  # what Frappe runs on every save
		_assert(not _in_index(doc.name), "Frappe indexed the message after all")
		jobs = [kw for m, kw in queued if m == "alpinos.raven_search_sync.index_message"]
		_assert(jobs and jobs[0]["name"] == doc.name, f"no index job queued: {queued}")
		_assert(jobs[0].get("enqueue_after_commit"), "the job would run before the message is committed")
		RS.index_message(doc.name)  # the job
		_assert(_in_index(doc.name), "the job did not index the message")
		_assert(doc.name in _found(word), "searching the word does not find the message")
		_assert(doc.name in _found(word[:6]), "searching the start of the word does not find the message")

	check("a new message: Frappe skips it, our job indexes it, and searching its word finds it", _bug)

	def _edit():
		doc = frappe.get_doc(MSG, made[0])
		new_word = "zr" + frappe.generate_hash(length=8).lower()
		doc.text = f"<p>updated {new_word}</p>"
		frappe.enqueue = _capture
		try:
			doc.save(ignore_permissions=True)
		finally:
			frappe.enqueue = real_enqueue
		RS.index_message(doc.name)
		_assert(doc.name in _found(new_word), "the edited text is not searchable")
		_assert(doc.name not in _found(word), "the old text is still found")

	check("an edited message is found by its new text, not the old", _edit)

	def _delete():
		name = made[0]
		frappe.delete_doc(MSG, name, ignore_permissions=True, force=True)
		RS.index_message(name)
		_assert(not _in_index(name), "a deleted message stays in the index")

	check("a deleted message leaves the index", _delete)

	def _catch_up():
		w2 = "zs" + frappe.generate_hash(length=8).lower()
		frappe.enqueue = _capture
		try:
			doc = _message(w2, made)
		finally:
			frappe.enqueue = real_enqueue
		_assert(not _in_index(doc.name), "already indexed")
		RS.catch_up(since=add_to_date(now_datetime(), minutes=-5))
		_assert(doc.name in _found(w2), "catch_up did not index a message saved in its window")

	check("catch_up indexes the messages saved since a time (the 15 Oct gap on UAT)", _catch_up)

	def _catch_up_after_hook():
		older = "zt" + frappe.generate_hash(length=8).lower()
		newer = "zu" + frappe.generate_hash(length=8).lower()
		frappe.enqueue = _capture
		try:
			missed = _message(older, made)
			live = _message(newer, made)
		finally:
			frappe.enqueue = real_enqueue
		RS._search().remove_doc(MSG, missed.name)
		RS.index_message(live.name)  # the live hook got to the newer message first
		_assert(not _in_index(missed.name) and _in_index(live.name), "setup")
		RS.catch_up()
		_assert(missed.name in _found(older), "catch_up with no start skipped a message older than the newest indexed one")

	check("catch_up with no start begins at the oldest missing message, even after the live hook indexed newer ones (UAT 10 Dec)", _catch_up_after_hook)

	def _catch_up_gone():
		search = RS._search()
		fields = search.INDEXABLE_DOCTYPES[MSG]["fields"]
		source = frappe.db.get_value(MSG, made[-1], fields, as_dict=1)
		old_fake, new_fake = "zzgone" + frappe.generate_hash(length=6).lower(), "zznew" + frappe.generate_hash(length=6).lower()
		for fake, creation in ((old_fake, "2026-01-01 00:00:00"), (new_fake, str(now_datetime()))):
			doc = frappe._dict(source, doctype=MSG, name=fake)
			document = search.prepare_document(doc)
			document["creation"] = creation
			search._index_documents([document])
			made.append(fake)
		_assert(_in_index(old_fake) and _in_index(new_fake), "setup")
		RS.catch_up()
		_assert(not _in_index(old_fake), "a message that no longer exists stays in the index")
		_assert(_in_index(new_fake), "a row saved in the last minutes was taken out (it may not be visible to the job yet)")

	check("catch_up takes out messages that no longer exist, but not rows from the last half hour", _catch_up_gone)

	def _steps_aside():
		import frappe.search.sqlite_search as SS

		real = SS.get_search_classes
		SS.get_search_classes = lambda: [frappe.get_attr(RS.RAVEN_SEARCH)]
		queued.clear()
		frappe.enqueue = _capture
		try:
			_assert(not RS.frappe_skips_raven(), "still thinks Frappe skips Raven")
			doc = frappe.get_doc(MSG, next(n for n in reversed(made) if frappe.db.exists(MSG, n)))
			doc.text = "<p>once more</p>"
			doc.save(ignore_permissions=True)
		finally:
			SS.get_search_classes = real
			frappe.enqueue = real_enqueue
		_assert(not [m for m, kw in queued if m == "alpinos.raven_search_sync.index_message"], "indexed twice")

	check("once Frappe reaches Raven itself (fixed upstream), this steps aside", _steps_aside)
