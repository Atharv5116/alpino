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
from frappe.utils import add_days, get_datetime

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


def newest_indexed():
	"""The creation time of the newest message in Raven's index (None without one)."""
	search = _search()
	if not search:
		return None
	rows = search.sql("SELECT MAX(creation) FROM search_fts", read_only=True)
	return rows[0][0] if rows and rows[0][0] else None


def catch_up(since=None):
	"""Index every Raven Message saved since `since` (default: a day before the newest message
	already in the index) and drop the ones deleted since. Safe to run again: a message already
	in the index is replaced, not added twice. Run as
	`bench --site <site> execute alpinos.raven_search_sync.catch_up`."""
	search = _search()
	if not search:
		print("Raven search: no index, nothing to catch up")
		return 0
	since = get_datetime(since) if since else None
	if not since:
		newest = newest_indexed()
		since = add_days(get_datetime(newest), -1) if newest else get_datetime("2000-01-01")
	count = frappe.db.count(RAVEN_MESSAGE, {"modified": (">=", since)})
	search.index_documents_changed_during_build(since)
	print(f"Raven search: {count} messages saved since {since} indexed")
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
