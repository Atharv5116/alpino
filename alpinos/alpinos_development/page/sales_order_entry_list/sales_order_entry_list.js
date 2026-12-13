frappe.pages['sales-order-entry-list'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __('Alpino Sales Orders'),
		single_column: true,
	});
	wrapper.__so_list_page = new SalesOrderEntryListPage(page);
};

// Frappe caches custom pages, so on_page_load runs once — re-render the body on every
// show or navigating back leaves a blank/stale page. Toolbar buttons aren't touched here,
// so they don't duplicate.
frappe.pages['sales-order-entry-list'].on_page_show = function (wrapper) {
	if (wrapper.__so_list_page) wrapper.__so_list_page.render_body();
};

// Route key for alpinos.list_prefs — must stay the exact frappe.pages key.
var SO_LIST_ROUTE = 'sales-order-entry-list';
var SO_LIST_PAGE_LENGTHS = [20, 50, 100];

var SO_STATUS_OPTIONS =
	'\nDraft\nOn Hold\nTo Deliver and Bill\nTo Bill\nTo Deliver\nCompleted\nCancelled\nClosed';

var SO_WORKFLOW_STATUS_OPTIONS =
	'\nDraft\nWarehouse Approval Pending\nFuture Dispatch\nToday\'s Dispatch\nWarehouse Approved' +
	'\nPicking In Progress\nSubmission Pending\nReady For Dispatch' +
	'\nDelivery Note Created\nDispatched' +
	'\nPartial Ready For Dispatch\nPartial Delivery Note Created\nPartial Dispatched' +
	'\nForced Ready For Dispatch\nForced Delivery Note Created\nForced Dispatched\nForced Completed' +
	'\nCompleted\nCancelled\nRejected';

var SO_WF_COLORS = {
	Draft: 'gray',
	'Warehouse Approval Pending': 'orange',
	'Future Dispatch': 'yellow',
	"Today's Dispatch": 'purple',
	'Warehouse Approved': 'blue',
	'Picking In Progress': 'blue',
	'Submission Pending': 'orange',
	'Ready For Dispatch': 'blue',
	'Delivery Note Created': 'blue',
	Dispatched: 'green',
	'Partial Ready For Dispatch': 'blue',
	'Partial Delivery Note Created': 'blue',
	'Partial Dispatched': 'purple',
	'Forced Ready For Dispatch': 'orange',
	'Forced Delivery Note Created': 'orange',
	'Forced Dispatched': 'red',
	'Forced Completed': 'red',
	Completed: 'green',
	Cancelled: 'red',
	Rejected: 'red',
	'Only Invoice': 'purple', // Changes(HP) #108
};

// Dim placeholder dashes and bare zeros so real figures read first — visual
// only, never hides a value. Skips cells holding controls / links / images.
var ALP_DIM_RE = /^(?:—|-|0|0\.0+|₹\s*0(?:\.0+)?)$/;
function alpDimPlaceholderCells(root) {
	if (!root || !root.querySelectorAll) return;
	root.querySelectorAll('td').forEach((td) => {
		if (td.querySelector('button, input, img, a')) return;
		if (ALP_DIM_RE.test((td.textContent || '').trim())) td.classList.add('alp-dim');
	});
}

// Role-based column layouts. Warehouse staff (without a sales role) get the
// warehouse layout; everyone else — sales roles, System Manager — gets sales.
// E-Com layout is specced but deferred — add here later.
// `width` (px) is the narrowest a column stays readable at. It drives the <colgroup> so
// headers and data share one fixed column grid, and the columns' sum is the table's
// min-width: a wider screen spreads the extra space over the columns, a narrower one scrolls
// the table inside its card instead of squeezing words apart ("LINK S", "Administr ator").
// `nowrap` keeps a cell (never its header) on one line: IDs and dates read badly split at a hyphen.
var SO_LIST_SELECT_COL_WIDTH = 36;
var SO_LIST_LAYOUTS = {
	sales: [
		{ label: 'ID', sort: 'name', width: 150, nowrap: true, render: (d, h) => `<strong>${h.esc(d.name)}</strong>` },
		{ label: 'Customer Name', sort: 'customer_name', width: 150, render: (d, h) => h.esc(d.customer_name) },
		// Changes(HP) #64
		{ label: 'Buyer ID', sort: 'custom_offline_buyer_master', width: 150, nowrap: true, render: (d, h) => h.esc(d.custom_offline_buyer_master || '—') },
		{ label: 'Order Date', sort: 'transaction_date', width: 111, nowrap: true, render: (d, h) => h.date(d.transaction_date) },
		{ label: 'PO No', sort: 'po_no', width: 110, render: (d, h) => h.esc(d.po_no || '—') },
		{ label: 'Workflow Status', sort: 'custom_workflow_status', width: 140, render: (d, h) => h.wf(d) },
		{ label: 'Invoice No', sort: 'custom_invoice_no', width: 95, render: (d, h) => h.esc(d.invoice_no || '—') },
		{ label: 'Links', cls: 'text-center', width: 64, render: (d, h) => h.links(d) },
		{ label: 'Created By', sort: 'owner', width: 106, render: (d, h) => h.esc(d.owner_full_name || d.owner) },
		{ label: 'Grand Total', sort: 'grand_total', cls: 'text-right', width: 125, render: (d, h) => h.money(d) },
	],
	// Opportunity to SO doc Section 8: Accounts User / Accounts Manager, the sales columns plus
	// Payment Status and Payment Attachments of the order's Quotation (after PO No.)
	accounts: [
		{ label: 'ID', sort: 'name', width: 150, nowrap: true, render: (d, h) => `<strong>${h.esc(d.name)}</strong>` },
		{ label: 'Customer Name', sort: 'customer_name', width: 150, render: (d, h) => h.esc(d.customer_name) },
		{ label: 'Buyer ID', sort: 'custom_offline_buyer_master', width: 150, nowrap: true, render: (d, h) => h.esc(d.custom_offline_buyer_master || '—') },
		{ label: 'Order Date', sort: 'transaction_date', width: 111, nowrap: true, render: (d, h) => h.date(d.transaction_date) },
		{ label: 'PO No', sort: 'po_no', width: 110, render: (d, h) => h.esc(d.po_no || '—') },
		{ label: 'Payment Status', width: 140, render: (d, h) => so_list_payment_status(d, h) },
		{ label: 'Payment Attachments', width: 130, render: (d, h) => so_list_payment_files(d, h) },
		{ label: 'Workflow Status', sort: 'custom_workflow_status', width: 140, render: (d, h) => h.wf(d) },
		{ label: 'Invoice No', sort: 'custom_invoice_no', width: 95, render: (d, h) => h.esc(d.invoice_no || '—') },
		{ label: 'Links', cls: 'text-center', width: 64, render: (d, h) => h.links(d) },
		{ label: 'Created By', sort: 'owner', width: 106, render: (d, h) => h.esc(d.owner_full_name || d.owner) },
		{ label: 'Grand Total', sort: 'grand_total', cls: 'text-right', width: 125, render: (d, h) => h.money(d) },
	],
	warehouse: [
		{ label: 'Customer Type', sort: 'order_type', width: 92, render: (d, h) => h.esc(d.order_type || '—') },
		{ label: 'ID', sort: 'name', width: 150, nowrap: true, render: (d, h) => `<strong>${h.esc(d.name)}</strong>` },
		{ label: 'PO No', sort: 'po_no', width: 110, render: (d, h) => h.esc(d.po_no || '—') },
		{ label: 'Customer Name', sort: 'customer_name', width: 150, render: (d, h) => h.esc(d.customer_name) },
		// Changes(HP) #64
		{ label: 'Buyer ID', sort: 'custom_offline_buyer_master', width: 150, nowrap: true, render: (d, h) => h.esc(d.custom_offline_buyer_master || '—') },
		{ label: 'Dispatch Date', sort: 'custom_dispatch_date', width: 111, nowrap: true, render: (d, h) => h.date(d.custom_dispatch_date) },
		{ label: 'PO Exp Date', sort: 'custom_po_expiry_date', width: 111, nowrap: true, render: (d, h) => h.date(d.custom_po_expiry_date) },
		{ label: 'Delivery Date', sort: 'delivery_date', width: 111, nowrap: true, render: (d, h) => h.date(d.delivery_date) },
		{ label: 'Workflow Status', sort: 'custom_workflow_status', width: 140, render: (d, h) => h.wf(d) },
		{ label: 'Invoice No', sort: 'custom_invoice_no', width: 95, render: (d, h) => h.esc(d.invoice_no || '—') },
		{ label: 'Links', cls: 'text-center', width: 64, render: (d, h) => h.links(d) },
		{ label: 'Created By', sort: 'owner', width: 106, render: (d, h) => h.esc(d.owner_full_name || d.owner) },
		{ label: 'Grand Total', sort: 'grand_total', cls: 'text-right', width: 125, render: (d, h) => h.money(d) },
	],
};

// Payment Status badge: Pending red, Partially Received yellow, Fully Received green; "—" for an
// order without a Quotation.
function so_list_payment_status(d, h) {
	if (!d.has_quotation || !d.payment_status) return '—';
	const color = { 'Pending': 'red', 'Partially Received': 'yellow', 'Fully Received': 'green' }[d.payment_status] || 'gray';
	return `<span class="indicator-pill ${color}">${h.esc(__(d.payment_status))}</span>`;
}

function so_list_payment_files(d, h) {
	if (!d.has_quotation || !d.payment_proof_count) return `<span class="text-muted">${__('No Files')}</span>`;
	return `<a href="#" class="so-proofs" data-so="${h.esc(d.name)}">&#128206; ${__('View Files ({0})', [d.payment_proof_count])}</a>`;
}

// The Payment Attachment preview: images and PDFs inside the dialog, Previous / Next with the
// position ("2 of 4"); closing it leaves the list where it was.
function so_list_open_proofs(sales_order) {
	frappe.xcall('alpinos.offline_sales.accounts_view.so_payment_proofs', { sales_order }).then((r) => {
		const files = (r && r.files) || [];
		if (!files.length) return frappe.msgprint(__('No Files'));
		let at = 0;
		const d = new frappe.ui.Dialog({ title: __('Payment Attachments: {0}', [sales_order]), size: 'extra-large' });
		const $b = d.$body;
		const show = () => {
			const f = files[at];
			const view = f.kind === 'image'
				? `<img src="${f.url}" style="max-width:100%; max-height:70vh; display:block; margin:0 auto;">`
				: f.kind === 'pdf'
					? `<iframe src="${f.url}" style="width:100%; height:70vh; border:0;"></iframe>`
					: `<div class="text-center" style="padding:40px;"><a href="${f.url}" target="_blank">${frappe.utils.escape_html(f.file_name)}</a></div>`;
			$b.html(`<div class="d-flex justify-content-between align-items-center" style="margin-bottom:10px;">
					<button class="btn btn-sm btn-default proof-prev" ${at === 0 ? 'disabled' : ''}>${__('Previous')}</button>
					<span class="text-muted">${__('{0} of {1}', [at + 1, files.length])} &middot; ${frappe.utils.escape_html(f.file_name)}</span>
					<button class="btn btn-sm btn-default proof-next" ${at === files.length - 1 ? 'disabled' : ''}>${__('Next')}</button>
				</div>${view}`);
			$b.find('.proof-prev').on('click', () => { if (at > 0) { at--; show(); } });
			$b.find('.proof-next').on('click', () => { if (at < files.length - 1) { at++; show(); } });
		};
		show();
		d.show();
	});
}

$(document).on('click', '.so-proofs', function (e) {
	e.preventDefault();
	e.stopPropagation();
	so_list_open_proofs($(this).data('so'));
});

function so_list_layout_for_user() {
	const roles = frappe.user_roles || [];
	const WAREHOUSE_ROLES = [
		'Warehouse Admin', 'Warehouse Manager', 'Warehouse User',
		'PL User', 'PL Manager', 'DN User', 'DN Manager',
	];
	const SALES_ROLES = ['Sales Admin', 'Sales Manager', 'Sales User'];
	const isWarehouse = WAREHOUSE_ROLES.some((r) => roles.includes(r));
	const isSales = SALES_ROLES.some((r) => roles.includes(r));
	const isAccounts = ['Accounts User', 'Accounts Manager'].some((r) => roles.includes(r));
	if (isWarehouse && !isSales) return 'warehouse';
	return isAccounts && !isSales ? 'accounts' : 'sales';
}

var SalesOrderEntryListPage = class {
	constructor(page) {
		this.page = page;
		this.wrapper = $(page.main);
		this.page_length = 20;
		this.start = 0;
		this._last_meta = { has_more: 0 };
		this._filter_fields = {};
		this._sort = { field: '', dir: 'desc' };
		this._columns = SO_LIST_LAYOUTS[so_list_layout_for_user()];
		this.setup_toolbar(); // page-header buttons: added ONCE, never on re-render
		this.render_body();
	}

	// Safe to call on every page show; does NOT touch the toolbar (re-adding buttons would duplicate them).
	render_body() {
		this.page.main.html(frappe.render_template('sales_order_entry_list'));
		this.wrapper = $(this.page.main);
		this.render_header();
		this.setup_filters();
		// Restore filters/sort/page size BEFORE the first load and before events bind, so nothing fires mid-restore.
		this._restore_view_prefs();
		this.bind_events();
		this.wrapper.find('.so-list-filters-title').text(__('Filters'));
		this.wrapper.find('.btn-so-list-apply').text(__('Apply'));
		this.wrapper.find('.btn-so-list-clear').text(__('Clear'));
		this.wrapper.find('.btn-so-list-prev').text(__('Previous'));
		this.wrapper.find('.btn-so-list-next').text(__('Next'));
		this.wrapper.find('.so-list-page-length').attr('title', __('Rows per page'));
		this._init_filter_collapse();
		this.load_list();
	}

	setup_toolbar() {
		if (frappe.model.can_create('Sales Order')) {
			this.page.set_primary_action(
				__('New Sales Order'),
				() => frappe.set_route('sales-order-entry'),
				'fa fa-plus'
			);
		}
		this.page.add_inner_button(__('Refresh'), () => this.load_list());
		this.btn_download_pdf = this.page.add_inner_button(__('Download PDFs'), () =>
			this.download_selected_pdfs()
		);
		if (this.btn_download_pdf) this.btn_download_pdf.hide();
		this.btn_export_invoices = this.page.add_inner_button(__('Export Invoices'), () =>
			this.export_selected_invoices()
		);
		if (this.btn_export_invoices) this.btn_export_invoices.hide();
		// merged PDF: SO1, Invoice1, SO2, Invoice2, ...
		this.btn_order_invoice = this.page.add_inner_button(__('Order + Invoice'), () =>
			this.download_orders_with_invoices()
		);
		if (this.btn_order_invoice) this.btn_order_invoice.hide();
		// Keeps the selection after resync so Export Invoices / Download PDFs can run right after.
		this._can_resync = ['Accounts User', 'Accounts Manager', 'System Manager']
			.some((r) => (frappe.user_roles || []).includes(r));
		if (this._can_resync) {
			this.btn_resync_invoices = this.page.add_inner_button(__('Resync Invoice'), () =>
				this.resync_selected_invoices()
			);
			if (this.btn_resync_invoices) this.btn_resync_invoices.hide();
		}
		// Changes(HP) #105: bulk Reject / Cancel for the Admin (BA team)
		if (window.alpinos && alpinos.so_bulk && alpinos.so_bulk.allowed()) {
			this.btn_bulk_reject = this.page.add_inner_button(__('Reject Orders'), () =>
				alpinos.so_bulk.run('reject', this._selected_names(), () => this.load_list()), __('Bulk')
			);
			this.btn_bulk_cancel = this.page.add_inner_button(__('Cancel Orders'), () =>
				alpinos.so_bulk.run('cancel', this._selected_names(), () => this.load_list()), __('Bulk')
			);
		}
		// Changes(HP) #59: create Draft Pick Lists for the selected orders. Warehouse only,
		// so nobody else is shown a button the server will refuse.
		this._can_bulk_pl = ['Warehouse Admin', 'Warehouse Manager', 'System Manager'].some((r) =>
			(frappe.user_roles || []).includes(r)
		);
		if (this._can_bulk_pl) {
			this.btn_bulk_pick_lists = this.page.add_inner_button(__('Create Pick Lists'), () =>
				this.bulk_create_pick_lists()
			);
			if (this.btn_bulk_pick_lists) this.btn_bulk_pick_lists.hide();
		}
		// Change & Cancellation Requests (spec 7.11): approved cancellations awaiting the order's cancellation
		if (window.alpinos && alpinos.order_requests && alpinos.order_requests.can_view_pending('Sales Order')) {
			this.page.add_inner_button(__('Pending Cancellation'), () =>
				alpinos.order_requests.open_pending_cancellations('Sales Order')
			);
		}
		// Only for someone the queue will let in, or the button leads to "Not permitted".
		// v15 boots the permitted pages; v16 does not, so ask the server there.
		const add_queue_button = () =>
			this.page.add_inner_button(__('Order Fulfilment Report'), () =>
				frappe.set_route('invoice-download-queue')
			);
		if (frappe.boot.page_info) {
			if (frappe.boot.page_info['invoice-download-queue']) add_queue_button();
		} else {
			frappe
				.xcall('alpinos.invoice_queue_api.can_open_page')
				.then((ok) => ok && add_queue_button());
		}
	}

	bulk_create_pick_lists() {
		const sales_orders = this._selected_names();
		if (!sales_orders.length) {
			frappe.msgprint(__('Please select at least one Sales Order.'));
			return;
		}
		// Say what will actually happen before it happens: an order that already has a
		// Pick List, or is force closed, is not going to produce one.
		frappe.call({
			method: 'alpinos.bulk_dispatch.bulk_action_preview',
			args: { sales_orders },
			callback: (p) => {
				const rows = ((p.message || {}).pick_lists_to_create) || [];
				const eligible = rows.filter((r) => r.eligible).length;
				const blocked = rows.length - eligible;
				const note = blocked
					? __('{0} of {1} will be skipped (already picked, or not submitted).', [
							blocked,
							rows.length,
					  ])
					: '';
				frappe.confirm(
					__('Create Draft Pick Lists for {0} order(s)?', [eligible]) +
						(note ? `<br><span class="text-muted">${note}</span>` : ''),
					() => {
						frappe.dom.freeze(__('Creating Pick Lists…'));
						frappe.call({
							method: 'alpinos.bulk_dispatch.bulk_create_pick_lists',
							args: { sales_orders },
							always: () => frappe.dom.unfreeze(),
							callback: (r) => {
								if (!r.message) return;
								const esc = frappe.utils.escape_html;
								const res = r.message;
								let html = `<p><b>${res.counts.done}</b> ${__(
									'Draft Pick List(s) created'
								)}.</p>`;
								if ((res.skipped || []).length) {
									html +=
										`<p><b>${res.skipped.length}</b> ${__('skipped')}:</p><ul>` +
										res.skipped
											.map((x) => `<li>${esc(x.name)} — ${esc(x.reason)}</li>`)
											.join('') +
										'</ul>';
								}
								if ((res.failed || []).length) {
									html +=
										`<p style="color:var(--text-danger,#c0392b);"><b>${res.failed.length}</b> ${__(
											'failed'
										)}:</p><ul>` +
										res.failed
											.map((x) => `<li>${esc(x.name)} — ${esc(x.error)}</li>`)
											.join('') +
										'</ul>';
								}
								frappe.msgprint({
									title: __('Create Pick Lists'),
									message: html,
									indicator: res.counts.failed ? 'red' : 'green',
								});
								this.load_list();
							},
						});
					}
				);
			},
		});
	}

	resync_selected_invoices() {
		const names = this._selected_names();
		if (!names.length) {
			frappe.msgprint(__('Please select at least one Sales Order.'));
			return;
		}
		frappe.call({
			method: 'alpinos.invoice_sync.resync_invoices_bulk',
			args: { sales_orders: names },
			freeze: true,
			freeze_message: __('Resyncing invoices...'),
			callback: (r) => {
				if (r.exc || !r.message) return;
				const m = r.message;
				frappe.show_alert(
					{
						message: m.message || __('Invoice Resynced Successfully ({0})', [m.success || 0]),
						indicator: m.failed ? 'orange' : 'green',
					},
					7
				);
				// selection intentionally not cleared — user can Export Invoices / Download PDFs right after
			},
		});
	}

	_selected_names() {
		const names = [];
		this.wrapper.find('.so-list-row-select:checked').each((i, el) => {
			names.push($(el).data('name'));
		});
		return names;
	}

	update_selection() {
		const all_boxes = this.wrapper.find('.so-list-row-select');
		const checked = this.wrapper.find('.so-list-row-select:checked');
		this.wrapper
			.find('.so-list-select-all')
			.prop('checked', all_boxes.length > 0 && checked.length === all_boxes.length);

		if (checked.length > 0) {
			if (this.btn_download_pdf) this.btn_download_pdf.show();
			if (this.btn_export_invoices) this.btn_export_invoices.show();
			if (this.btn_order_invoice) this.btn_order_invoice.show();
			if (this.btn_resync_invoices) this.btn_resync_invoices.show();
			if (this.btn_bulk_pick_lists) this.btn_bulk_pick_lists.show();
			if (this.page.set_indicator) {
				this.page.set_indicator(__('{0} selected', [checked.length]), 'orange');
			}
		} else {
			if (this.btn_download_pdf) this.btn_download_pdf.hide();
			if (this.btn_export_invoices) this.btn_export_invoices.hide();
			if (this.btn_order_invoice) this.btn_order_invoice.hide();
			if (this.btn_resync_invoices) this.btn_resync_invoices.hide();
			if (this.btn_bulk_pick_lists) this.btn_bulk_pick_lists.hide();
			if (this.page.clear_indicator) this.page.clear_indicator();
		}
		// spec 9.4: a selection of only restricted orders cannot be downloaded
		if (window.alpinos && alpinos.order_requests) {
			alpinos.order_requests.sync_bulk_downloads(checked, [this.btn_download_pdf, this.btn_order_invoice]);
		}
	}

	download_selected_pdfs() {
		const names = this._selected_names();
		if (!names.length) {
			frappe.msgprint(__('Please select at least one Sales Order.'));
			return;
		}
		// A PDF takes up to ~2.5 s and a request is cut off at 120 s, so a larger selection is
		// put in a ZIP by a background job (sales_order_api.SO_ZIP_INLINE_LIMIT).
		if (names.length > 25) {
			this._listen_for_pdf_zip();
			frappe.call({
				method: 'alpinos.sales_order_api.queue_sales_orders_zip',
				args: { names: JSON.stringify(names) },
				freeze: true,
				callback: (r) => {
					if (r.exc) return;
					frappe.msgprint({
						title: __('Preparing PDFs'),
						indicator: 'blue',
						message: __('{0} Sales Order PDFs are being prepared. You can keep working: the download link will appear here, and in your notifications (the bell), in a few minutes.', [names.length]),
					});
				},
			});
			return;
		}
		const url =
			'/api/method/alpinos.sales_order_api.download_sales_orders_zip?names=' +
			encodeURIComponent(JSON.stringify(names));
		const w = window.open(frappe.urllib.get_full_url(url), '_blank');
		if (!w) frappe.msgprint(__('Please allow pop-ups to download the PDFs.'));
	}

	_listen_for_pdf_zip() {
		// Once per browser session; the other Sales Order list page registers the same flag.
		if (frappe.__alpinos_so_zip_listener) return;
		frappe.__alpinos_so_zip_listener = true;
		frappe.realtime.on('alpinos_sales_orders_zip', (d) => {
			const esc = frappe.utils.escape_html;
			frappe.msgprint({
				title: d.file_url ? __('PDFs Ready') : __('PDFs Not Ready'),
				indicator: d.file_url ? ((d.failed || []).length ? 'orange' : 'green') : 'red',
				message: esc(d.message || '') + (d.file_url
					? `<div style="margin-top:12px;"><a class="btn btn-primary btn-sm" href="${esc(d.file_url)}" target="_blank">${__('Download ZIP')}</a></div>`
					: ''),
			});
		});
	}

	download_orders_with_invoices() {
		const names = this._selected_names();
		if (!names.length) {
			frappe.msgprint(__('Please select at least one Sales Order.'));
			return;
		}
		const open_merged = () => {
			const url =
				'/api/method/alpinos.sales_order_api.download_orders_with_invoices_pdf?names=' +
				encodeURIComponent(JSON.stringify(names));
			const w = window.open(frappe.urllib.get_full_url(url), '_blank');
			if (!w) frappe.msgprint(__('Please allow pop-ups to download the PDF.'));
		};
		// orders with no fetched invoice yet still download, just without an invoice after them
		frappe.call({
			method: 'alpinos.sales_order_api.sales_invoices_availability',
			args: { names: JSON.stringify(names) },
			callback: (r) => {
				if (r.exc || !r.message) return;
				const m = r.message;
				if (m.available < m.total) {
					frappe.confirm(
						__('{0} of {1} selected orders have no fetched invoice yet — those will download with only the Sales Order. Continue?', [m.available, m.total]),
						open_merged
					);
				} else {
					open_merged();
				}
			},
		});
	}

	export_selected_invoices() {
		const names = this._selected_names();
		if (!names.length) {
			frappe.msgprint(__('Please select at least one Sales Order.'));
			return;
		}
		// pre-check so "none have an invoice" shows a clean message, not a raw server-error tab
		frappe.call({
			method: 'alpinos.sales_order_api.sales_invoices_availability',
			args: { names: JSON.stringify(names) },
			callback: (r) => {
				const m = r.message || {};
				if (!m.available) {
					frappe.msgprint(__('None of the selected Sales Orders have a fetched invoice PDF yet.'));
					return;
				}
				if (m.missing && m.missing.length) {
					frappe.show_alert(
						{ message: __('{0} of {1} order(s) have an invoice — downloading those; {2} skipped.', [m.available, m.total, m.missing.length]), indicator: 'orange' },
						7
					);
				}
				const url =
					'/api/method/alpinos.sales_order_api.download_sales_invoices_zip?names=' +
					encodeURIComponent(JSON.stringify(names));
				const w = window.open(frappe.urllib.get_full_url(url), '_blank');
				if (!w) frappe.msgprint(__('Please allow pop-ups to download the invoices.'));
			},
		});
	}

	setup_filters() {
		const w = this.wrapper;
		this._filter_fields.search = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Data',
				fieldname: 'search',
				label: __('Search (ID, customer, Buyer ID)'),
			},
			parent: w.find('.fld-search'),
			render_input: true,
		});
		// #27 separate from the ID/customer box so Order Id and Customer PO number aren't confused
		this._filter_fields.po_no = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Data',
				fieldname: 'po_no',
				label: __('PO No.'),
			},
			parent: w.find('.fld-po-no'),
			render_input: true,
		});
		this._filter_fields.status = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Select',
				fieldname: 'status',
				label: __('Status'),
				options: SO_STATUS_OPTIONS,
			},
			parent: w.find('.fld-status'),
			render_input: true,
		});
		this._filter_fields.workflow_status = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Select',
				fieldname: 'workflow_status',
				label: __('Workflow Status'),
				options: SO_WORKFLOW_STATUS_OPTIONS,
			},
			parent: w.find('.fld-workflow-status'),
			render_input: true,
		});
		this._filter_fields.company = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Link',
				fieldname: 'company',
				label: __('Company'),
				options: 'Company',
			},
			parent: w.find('.fld-company'),
			render_input: true,
		});
		this._filter_fields.customer = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Link',
				fieldname: 'customer',
				label: __('Customer'),
				options: 'Customer',
			},
			parent: w.find('.fld-customer'),
			render_input: true,
		});
		this._filter_fields.from_date = frappe.ui.form.make_control({
			df: { fieldtype: 'Date', fieldname: 'from_date', label: __('From date') },
			parent: w.find('.fld-from-date'),
			render_input: true,
		});
		this._filter_fields.to_date = frappe.ui.form.make_control({
			df: { fieldtype: 'Date', fieldname: 'to_date', label: __('To date') },
			parent: w.find('.fld-to-date'),
			render_input: true,
		});
		this._filter_fields.additional_units_damage_filter = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Select',
				fieldname: 'additional_units_damage_filter',
				label: __('Add. units damage'),
				options: '\n\nYes\nNo',
			},
			parent: w.find('.fld-au-damage-filter'),
			render_input: true,
		});
		// Changes(HP) #108
		this._filter_fields.only_invoice = frappe.ui.form.make_control({
			df: { fieldtype: 'Select', fieldname: 'only_invoice', label: __('Only Invoice'), options: '\nYes\nNo' },
			parent: w.find('.fld-only-invoice'),
			render_input: true,
		});
		// reveals finished (Dispatched / Forced Dispatched / Completed / Forced Completed),
		// Cancelled and Rejected orders (warehouse view) and all channels; default off
		this._filter_fields.show_all = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Check',
				fieldname: 'show_all',
				label: __('Show All'),
			},
			parent: w.find('.fld-show-all'),
			render_input: true,
		});
	}

	bind_events() {
		// render_body() calls this on every page show; delegated handlers live on the persistent
		// container so they'd duplicate without this — clear via the .solist namespace first.
		this.wrapper.off('.solist');
		this.wrapper.find('.btn-so-list-apply').on('click', () => {
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		});
		this.wrapper.find('.btn-so-list-clear').on('click', () => {
			Object.values(this._filter_fields).forEach((f) => f && f.set_value(''));
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		});
		this.wrapper.find('.so-list-page-length').on('change', (e) => {
			const v = cint($(e.currentTarget).val());
			this.page_length = SO_LIST_PAGE_LENGTHS.includes(v) ? v : 20;
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		});
		this.wrapper.find('.btn-so-list-prev').on('click', () => {
			this.start = Math.max(0, this.start - this.page_length);
			this.load_list();
		});
		this.wrapper.find('.btn-so-list-next').on('click', () => {
			if (this._last_meta.has_more) {
				this.start += this.page_length;
				this.load_list();
			}
		});
		this.wrapper.on('click.solist', '.so-list-row', (e) => {
			if ($(e.target).closest('a,button,input[type="checkbox"]').length) return;
			const name = $(e.currentTarget).data('name');
			if (!name) return;
			frappe.set_route('sales-order-entry-view', name);
		});
		this.wrapper.on('click.solist', '.so-list-link-btn', (e) => {
			e.stopPropagation();
			const $btn = $(e.currentTarget);
			const so = $btn.data('so');
			const route = $btn.data('route');
			// PL / DN buttons carry the SO name -> open the list filtered to it.
			if (so) frappe.route_options = { sales_order: String(so) };
			if (Array.isArray(route)) frappe.set_route(...route);
		});
		// downloads the already-fetched invoice PDF (no resync); marks the order downloaded so bulk export skips it.
		// An order with an invoice per part (Changes(HP) #51) opens the list of its invoices instead.
		this.wrapper.on('click.solist', '.so-list-si-btn', (e) => alpinos.order_invoice_click(e));
		this.wrapper.on('change.solist', '.so-list-select-all', (e) => {
			const checked = $(e.target).prop('checked');
			this.wrapper.find('.so-list-row-select').prop('checked', checked);
			this.update_selection();
		});
		this.wrapper.on('change.solist', '.so-list-row-select', () => this.update_selection());
		this.wrapper.on('click.solist', '.so-sort-th', (e) => {
			const field = $(e.currentTarget).data('sort');
			if (this._sort.field === field) {
				this._sort.dir = this._sort.dir === 'asc' ? 'desc' : 'asc';
			} else {
				this._sort.field = field;
				this._sort.dir = 'asc';
			}
			this.start = 0;
			this.render_header();
			this._save_view_prefs();
			this.load_list();
		});
		// filters apply as the user types/picks, debounced; Apply button stays for an explicit trigger
		const apply = frappe.utils.debounce(() => {
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		}, 350);
		Object.values(this._filter_fields).forEach((f) => {
			if (f && f.$input) f.$input.on('input change awesomplete-selectcomplete', apply);
		});
	}

	// toggle button is display:none above 768px; on phones the filters start collapsed to save space
	_init_filter_collapse() {
		const card = this.wrapper.find('.so-list-filters');
		const btn = this.wrapper.find('.btn-so-list-toggle-filters');
		if (!btn.length) return;
		const sync = () => {
			const collapsed = card.hasClass('so-list-filters-collapsed');
			btn.text(collapsed ? __('Show Filters') : __('Hide Filters'));
			btn.attr('aria-expanded', collapsed ? 'false' : 'true');
		};
		btn.on('click', () => {
			card.toggleClass('so-list-filters-collapsed');
			sync();
		});
		if (window.matchMedia && window.matchMedia('(max-width: 768px)').matches) {
			card.addClass('so-list-filters-collapsed');
		}
		sync();
	}

	// snapshots filters + sort + page size (never the pagination offset) via alpinos.list_prefs
	_save_view_prefs() {
		if (!window.alpinos || !alpinos.list_prefs) return;
		const f = this._filter_fields;
		const val = (name) => (f[name] && f[name].get_value()) || '';
		alpinos.list_prefs.save(SO_LIST_ROUTE, {
			filters: {
				search: val('search'),
				po_no: val('po_no'),
				status: val('status'),
				workflow_status: val('workflow_status'),
				company: val('company'),
				customer: val('customer'),
				from_date: val('from_date'),
				to_date: val('to_date'),
				additional_units_damage_filter: val('additional_units_damage_filter'),
			},
			sort_field: this._sort.field || '',
			sort_dir: this._sort.dir === 'asc' ? 'asc' : 'desc',
			page_length: this.page_length,
		});
	}

	_restore_view_prefs() {
		if (!window.alpinos || !alpinos.list_prefs) return;
		const saved = alpinos.list_prefs.load(SO_LIST_ROUTE);
		if (!saved || typeof saved !== 'object') return;

		// Select values must still be a known option — renamed statuses etc. are silently dropped
		const filters = saved.filters && typeof saved.filters === 'object' ? saved.filters : {};
		Object.keys(filters).forEach((name) => {
			const field = this._filter_fields[name];
			const value = filters[name];
			if (!field || typeof value !== 'string' || !value) return;
			if (field.df.fieldtype === 'Select') {
				const options = String(field.df.options || '').split('\n');
				if (!options.includes(value)) return;
			}
			try {
				// set_input applies synchronously so the first load_list() sees it via get_value();
				// set_value is promise-based and can land after the first request.
				if (typeof field.set_input === 'function') field.set_input(value);
				else field.set_value(value);
			} catch (e) {
				// a bad saved value must never break the page
			}
		});

		// only fields present in this user's column layout (sales vs warehouse differ)
		const sortable = this._columns.filter((c) => c.sort).map((c) => c.sort);
		if (typeof saved.sort_field === 'string' && sortable.includes(saved.sort_field)) {
			this._sort.field = saved.sort_field;
			this._sort.dir = saved.sort_dir === 'asc' ? 'asc' : 'desc';
			this.render_header();
		}

		const pl = cint(saved.page_length);
		if (SO_LIST_PAGE_LENGTHS.includes(pl)) this.page_length = pl;
		this.wrapper.find('.so-list-page-length').val(String(this.page_length));

		// pagination offset is deliberately never restored — always page 1
		this.start = 0;
	}

	_args() {
		const f = this._filter_fields;
		const aug = f.additional_units_damage_filter.get_value();
		let additional_units_damage_filter = '';
		if (aug === 'Yes') additional_units_damage_filter = 'yes';
		else if (aug === 'No') additional_units_damage_filter = 'no';
		return {
			start: this.start,
			page_length: this.page_length,
			channel: 'Offline',
			search: f.search.get_value() || '',
			po_no: f.po_no.get_value() || '',
			status: f.status.get_value() || '',
			workflow_status: f.workflow_status.get_value() || '',
			company: f.company.get_value() || '',
			customer: f.customer.get_value() || '',
			from_date: f.from_date.get_value() || '',
			to_date: f.to_date.get_value() || '',
			additional_units_damage_filter,
			only_invoice: (f.only_invoice && f.only_invoice.get_value()) || '',
			show_all: f.show_all && f.show_all.get_value() ? 1 : 0,
			sort_field: this._sort.field || '',
			sort_dir: this._sort.dir || 'desc',
		};
	}

	load_list() {
		const me = this;
		me.wrapper.find('.so-list-select-all').prop('checked', false);
		if (me.btn_download_pdf) me.btn_download_pdf.hide();
		if (me.btn_export_invoices) me.btn_export_invoices.hide();
		if (me.page.clear_indicator) me.page.clear_indicator();
		frappe.call({
			method: 'alpinos.sales_order_api.get_sales_order_entry_list',
			args: me._args(),
			freeze: true,
			freeze_message: __('Loading...'),
			callback(r) {
				if (r.exc) return;
				const msg = r.message || {};
				me._last_meta = {
					has_more: cint(msg.has_more),
					start: cint(msg.start),
					page_length: cint(msg.page_length),
				};
				me.render_rows(msg.data || []);
				me.update_pager();
			},
		});
	}

	render_header() {
		// colgroup so header row and data rows share the same column widths
		const table = this.wrapper.find('.so-list-table');
		let cg = table.children('colgroup');
		if (!cg.length) { cg = $('<colgroup></colgroup>'); table.prepend(cg); }
		cg.empty().append(`<col style="width:${SO_LIST_SELECT_COL_WIDTH}px">`);
		this._columns.forEach((c) => cg.append(`<col style="width:${c.width}px">`));
		// Inline, as alpinos_pages.css's .alp-scroll--wide min-width outranks the page's own rule.
		const min_width = this._columns.reduce((sum, c) => sum + c.width, SO_LIST_SELECT_COL_WIDTH);
		table.css('min-width', `${min_width}px`);

		const tr = this.wrapper.find('.so-list-table thead tr').empty();
		tr.append(
			'<th style="text-align: center;"><input type="checkbox" class="so-list-select-all"></th>'
		);
		this._columns.forEach((c) => {
			if (!c.sort) {
				tr.append(`<th class="${c.cls || ''}">${__(c.label)}</th>`);
				return;
			}
			const active = this._sort.field === c.sort;
			// The label may wrap between its words (never clipped); the no-break space keeps
			// the arrow on the label's last line.
			const arrow = active ? (this._sort.dir === 'asc' ? ' ▲' : ' ▼') : ' ⇅';
			tr.append(
				`<th class="${c.cls || ''} so-sort-th" data-sort="${c.sort}" ` +
				`style="cursor:pointer; user-select:none;" title="${__('Click to sort')}">` +
				`${__(c.label)}<span class="text-muted" style="font-size:10px; opacity:${active ? 1 : 0.4};">${arrow}</span></th>`
			);
		});
	}

	render_rows(rows) {
		const tb = this.wrapper.find('.so-list-table tbody').empty();
		if (!rows.length) {
			tb.append(
				`<tr><td colspan="${this._columns.length + 1}" class="text-muted text-center">${__('No Sales Orders found')}</td></tr>`
			);
			return;
		}
		const esc = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
		const helpers = {
			esc,
			date: (v) => (v && frappe.datetime.str_to_user(String(v))) || '—',
			money: (d) => format_currency(d.grand_total || 0, d.currency),
			wf: (d) => {
				const wf = d.custom_workflow_status || '';
				const c = SO_WF_COLORS[wf] || 'gray';
				return wf ? `<span class="indicator-pill ${c}">${esc(wf)}</span>` : '—';
			},
			// shown only when the doc exists AND the user's role can read that doctype
			links: (d) => {
				const btns = [];
				const mk = (label, route, title) =>
					`<button type="button" class="btn btn-xs btn-default so-list-link-btn"
						data-route='${esc(JSON.stringify(route))}' title="${esc(title)}">${label}</button>`;
				// PL / DN open the list filtered to this SO, so every linked doc is shown, not just the latest
				const mkList = (label, listRoute, title) =>
					`<button type="button" class="btn btn-xs btn-default so-list-link-btn"
						data-route='${esc(JSON.stringify([listRoute]))}' data-so="${esc(d.name)}" title="${esc(title)}">${label}</button>`;
				if (d.pick_list && frappe.model.can_read('Pick List')) {
					btns.push(mkList('PL', 'pick_list_list', __('Pick Lists for {0}', [d.name])));
				}
				if (d.delivery_note && frappe.model.can_read('Delivery Note')) {
					btns.push(mkList('DN', 'delivery_note_entry_list', __('Delivery Notes for {0}', [d.name])));
				}
				if (d.sales_invoice && frappe.model.can_read('Sales Invoice')) {
					btns.push(mk('INV', ['Form', 'Sales Invoice', d.sales_invoice], d.sales_invoice));
				}
				// Changes(HP) #51: "SI (2)" when the order has an invoice per part; it opens the list
				const si = alpinos.order_invoice_button(d, 'so-list-si-btn');
				if (si) btns.push(si);
				return btns.join(' ') || '—';
			},
		};
		rows.forEach((d) => {
			const cells = this._columns
				.map((c) => `<td class="${c.cls || ''}"${c.nowrap ? ' style="white-space:nowrap"' : ''}>${c.render(d, helpers)}</td>`)
				.join('');
			tb.append(`<tr class="so-list-row" data-name="${esc(d.name)}" style="cursor:pointer;">
				<td style="text-align: center;"><input type="checkbox" class="so-list-row-select" data-name="${esc(d.name)}"></td>
				${cells}
			</tr>`);
		});
		alpDimPlaceholderCells(tb && tb[0]);
		// spec 9.4: rows whose documents may not be downloaded now (server flag downloads_blocked)
		if (window.alpinos && alpinos.order_requests) alpinos.order_requests.note_download_rows(tb, rows, '.so-list-row-select');
	}

	update_pager() {
		const n = this.wrapper.find('.so-list-table tbody tr.so-list-row').length;
		if (!n) {
			this.wrapper.find('.so-list-count').text(__('No rows on this page'));
		} else {
			const from = this._last_meta.start + 1;
			const to = this._last_meta.start + n;
			this.wrapper.find('.so-list-count').text(__('Showing {0}–{1}', [from, to]));
		}
		this.wrapper.find('.btn-so-list-prev').prop('disabled', this.start <= 0);
		this.wrapper.find('.btn-so-list-next').prop('disabled', !this._last_meta.has_more);
	}
}
