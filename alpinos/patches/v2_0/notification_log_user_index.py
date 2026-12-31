"""An index on Notification Log (for_user, creation) for the bell list.

The bell (frappe get_notification_logs) asks for one user's newest 20 alerts. With only the
single-column indexes MariaDB walks the creation index from the newest row and checks each
row's user, so for someone whose last alert is months old it reads the whole table: about 1.3
million rows on live in Dec 2026, mostly from disk, on every page load. Those requests held the
web workers for 120 s and every other page waited behind them (10:00-10:15 IST most days).
With (for_user, creation) it reads that user's 20 index entries and stops.
"""

import frappe


def execute():
	frappe.db.add_index("Notification Log", ["for_user", "creation"], index_name="for_user_creation")
