"""Sales Order / Pick List / Delivery Note Change and Cancellation Management (System.docx v1.0).

Once the Accounts Format Report (AFR) has been downloaded for an order or one of its fulfilment
records (a Pick List), restricted values cannot be changed and the documents cannot be cancelled
directly: a Change or Cancellation Request is raised, Accounts approves or rejects it, and the
approved change is applied (or the approved cancellation executed) by the system.

    common        statuses, roles, the permission matrix (spec Section 2)
    afr           download tracking, revised records, export exclusions (Sections 1, 12)
    records       fulfilment records of an order, their references (/1, /2 ...) (Section 16)
    restrictions  restriction stages and the action matrix (Section 9)
    changes       permitted fields, preview, validation and application of changes (4, 5, 6, 8)
    cancellation  cancellation scope, execution and pending views (Section 7)
    invoices      invoice masking, delinking and relinking (Section 11)
    logs          Activity Logs and Change Logs (Section 14)
    notify        Order Request Bot (Section 15)
    api           whitelisted entry points used by the pages
    accounts_view the Accounts View of the Order Fulfilment Report (Section 10)
    guards        document events that enforce the lock (Sections 1.4, 9, 17.17)
"""
