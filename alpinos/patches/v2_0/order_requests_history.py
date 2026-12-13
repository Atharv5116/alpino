"""Change & Cancellation spec 17.16: set the Accounts Format Report download flag of existing
records from the export log, and mark the ones that cannot be told apart for Accounts review."""


def execute():
	from alpinos.order_requests import afr, notify

	afr.setup()
	notify.setup()
	afr.initialise_history()
