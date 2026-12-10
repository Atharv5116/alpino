"""Raven search: keep its message index up to date.

Raven's search bar reads a full-text index (`raven_search.db` in the site folder), not the
messages table. Frappe adds a saved document to the indexes in
`frappe.search.sqlite_search.update_doc_index`, which walks every class in the `sqlite_search`
hook and *returns* at the first one that is switched off or has no index, instead of skipping it.
ERPNext 16 lists its Item search first, and that is off unless Global Defaults turns it on, so
from then on no Raven message reached the index: on UAT the index stopped at 15 Oct 2026 and the
search bar found nothing newer (Hetvi, 10 Dec 2026: "if I search something from the message it
doesn't show up").

While Frappe stops before Raven, this indexes Raven Messages itself, in a short background job
after the save is committed (as Frappe's own build does, so a send is not slowed by the index).
Once Frappe reaches Raven again it steps aside. `catch_up` adds what was missed; after_migrate
queues it whenever the gap exists.
"""

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

RAVEN_MESSAGE = "Raven Message"
RAVEN_SEARCH = "raven.api.search.RavenSearch"


def _search_class():
	if RAVEN_SEARCH not in (frappe.get_hooks("sqlite_search") or []):
		return None
	try:
		return frappe.get_attr(RAVEN_SEARCH)
	except Exception:
		return None


def _search():
	"""Raven's search, when it is on and its index exists."""
	cls = _search_class()
	if not cls:
		return None
	search = cls()
	if not (search.is_search_enabled() and search.index_exists()):
		return None
	return search


def frappe_skips_raven():
	"""Whether Frappe's own update_doc_index stops before it gets to Raven's search."""
	cls = _search_class()
	if not cls:
		return False
	from frappe.search.sqlite_search import get_search_classes

	for search_class in get_search_classes():
		if search_class is cls:
			return False
		search = search_class()
		if not (search.is_search_enabled() and search.index_exists()):
			return True
	return False


def _wanted():
	return frappe_skips_raven() and _search() is not None


def _enqueue(name):
	frappe.enqueue(
		"alpinos.raven_search_sync.index_message",
		queue="short",
		name=name,
		enqueue_after_commit=True,
		deduplicate=True,
		job_id=f"alp_raven_search::{name}",
	)


def on_update(doc, method=None):
	"""Raven Message on_update: index it (new messages, edits, reactions, saves)."""
	try:
		search = _search() if frappe_skips_raven() else None
		if not search:
			return
		fields = search.INDEXABLE_DOCTYPES.get(RAVEN_MESSAGE, {}).get("fields") or []
		if fields and not any(doc.has_value_changed(f) for f in fields):
			return
		_enqueue(doc.name)
	except Exception:
		frappe.log_error(title="Raven search index", message=frappe.get_traceback())


def on_trash(doc, method=None):
	"""Raven Message on_trash: take it out of the index."""
	try:
		if _wanted():
			_enqueue(doc.name)
	except Exception:
		frappe.log_error(title="Raven search index", message=frappe.get_traceback())


def index_message(name):
	"""Background job: put one message in Raven's index, or take it out once it is deleted."""
	search = _search()
	if not search:
		return
	try:
		if frappe.db.exists(RAVEN_MESSAGE, name):
			search.index_doc(RAVEN_MESSAGE, name)
		else:
			search.remove_doc(RAVEN_MESSAGE, name)
	except Exception:
		frappe.log_error(title="Raven search index", message=f"{name}\n{frappe.get_traceback()}")


def _indexed(search):
	"""{message name: its creation as stored in the index}."""
	rows = search.sql(
		"SELECT name, creation FROM search_fts WHERE doctype = ?", (RAVEN_MESSAGE,), read_only=True
	)
	return {row[0]: str(row[1] or "") for row in rows}


def _messages(search, indexable_only=False):
	"""(name, creation) of the messages in the index's scope, oldest first. `indexable_only`
	leaves out the ones Frappe's index refuses: a message without `content` (the 31,181 messages
	imported before Raven, Feb 2021 to Jan 2026, have text but no content)."""
	filters = dict((search.doc_configs.get(RAVEN_MESSAGE) or {}).get("filters") or {})
	if indexable_only:
		filters["content"] = ("is", "set")
	return frappe.get_all(
		RAVEN_MESSAGE, filters=filters, fields=["name", "creation"], order_by="creation asc", as_list=True
	)


def catch_up(since=None):
	"""Bring Raven's index level with the messages: index every message saved since `since` and
	take out the ones that no longer exist.

	Without `since` it starts at the oldest message the index is missing. A start taken from the
	newest message in the index is wrong once the live hook has run: on UAT (10 Dec) the hook
	indexed the bot messages of the first minutes after the deploy before this job ran, and a
	start of "newest minus a day" skipped 15 Oct to 9 Dec. Safe to run again: a message already in
	the index is replaced, not added twice. Run as
	`bench --site <site> execute alpinos.raven_search_sync.catch_up`."""
	search = _search()
	if not search:
		print("Raven search: no index, nothing to catch up")
		return 0
	# Rows newer than this are left alone when looking for deleted messages: a message saved
	# while this runs can be in the index but not yet visible to this job's reads.
	settled = str(add_to_date(now_datetime(), minutes=-30))
	indexed = _indexed(search)
	messages = _messages(search)

	if since:
		since = get_datetime(since)
	else:
		since = next(
			(creation for name, creation in _messages(search, indexable_only=True) if name not in indexed),
			None,
		)

	count = 0
	if since:
		count = frappe.db.count(RAVEN_MESSAGE, {"modified": (">=", since)})
		search.index_documents_changed_during_build(since)

	existing = {name for name, _creation in messages}
	gone = [name for name, creation in indexed.items() if name not in existing and creation < settled]
	for name in gone:
		search.remove_doc(RAVEN_MESSAGE, name)

	print(
		f"Raven search: {count} messages saved since {since or '(nothing missing)'} indexed,"
		f" {len(gone)} deleted ones taken out"
	)
	return count


def after_migrate():
	"""Queue a catch-up while Frappe skips Raven (a long job: it can be tens of thousands)."""
	try:
		if _wanted():
			frappe.enqueue(
				"alpinos.raven_search_sync.catch_up",
				queue="long",
				timeout=2 * 60 * 60,
				deduplicate=True,
				job_id="alp_raven_search_catch_up",
			)
	except Exception:
		frappe.log_error(title="Raven search index", message=frappe.get_traceback())
