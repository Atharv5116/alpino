frappe.pages['ecom-sales-order-entry-list'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __('E-Com Sales Orders'),
		single_column: true,
	});
	page.main.html(frappe.render_template('ecom_sales_order_entry_list'));
	new EcomSalesOrderListPage(page);
};

// must match the frappe.pages key above
var ESO_LIST_ROUTE = 'ecom-sales-order-entry-list';

var ESO_PAGE_LENGTHS = [20, 50, 100];

var ESO_STATUS_OPTIONS =
	'\nDraft\nOn Hold\nTo Deliver and Bill\nTo Bill\nTo Deliver\nCompleted\nCancelled\nClosed';

var ESO_WF_STATUS_OPTIONS =
	'\nDraft\nWarehouse Approval Pending\nFuture Dispatch\nToday\'s Dispatch\nWarehouse Approved' +
	'\nPicking In Progress\nSubmission Pending\nReady For Dispatch\nDelivery Note Created\nDispatched' +
	'\nPartial Ready For Dispatch\nPartial Delivery Note Created\nPartial Dispatched' +
	'\nForced Ready For Dispatch\nForced Delivery Note Created\nForced Dispatched' +
	'\nCompleted\nForced Completed\nCancelled';

var ESO_WF_COLORS = {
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
	Completed: 'green',
	'Forced Completed': 'red',
	Cancelled: 'red',
	'Only Invoice': 'purple', // Changes(HP) #108
};

// specced separately from the offline Sales/Warehouse layouts.
// `width` drives the <colgroup>, as it does on the offline list. The shared CSS puts this
// table in table-layout:fixed, which ignores a cell's min-width and splits the width evenly
// between columns -- without these the Workflow Status pill is nowrap in a 129px column and
// prints straight over the Invoice No beside it. Workflow Status is the widest on purpose:
// its longest label ("Partial Delivery Note Created") needs ~207px of pill.
// Frappe 16: `width` is now the narrowest (px) a column stays readable at, measured with production
// data, and the table's min-width is their sum: beside the Frappe 16 sidebar the page is ~270px
// narrower than on Frappe 15, and percentage columns squeezed IDs and dates onto two lines. A wider
// screen spreads the extra space; a narrower one scrolls the table in its card. `nowrap` keeps a
// cell (never its header) on one line.
var ESO_SELECT_COL_WIDTH = 36;
var ESO_COLUMNS = [
	{ label: 'ID', sort: 'name', width: 145, nowrap: true, render: (d, h) => `<strong>${h.esc(d.name)}</strong>` },
	{ label: 'PO No', sort: 'custom_po_number', width: 170, render: (d, h) => h.esc(d.custom_po_number || d.po_no || '—') },
	{ label: 'Customer Name', sort: 'customer_name', width: 150, render: (d, h) => h.esc(d.customer_name) },
	{ label: 'Site Name', sort: 'custom_site_name', width: 150, render: (d, h) => h.esc(d.custom_site_name || '—') },
	{ label: 'PO Date', sort: 'custom_po_date', width: 108, nowrap: true, render: (d, h) => h.date(d.custom_po_date || d.po_date) },
	{ label: 'PO Exp Date', sort: 'custom_po_expiry_date', width: 108, nowrap: true, render: (d, h) => h.date(d.custom_po_expiry_date) },
	{ label: 'Delivery By', sort: 'custom_delivery_by_date', width: 108, nowrap: true, render: (d, h) => h.date(d.custom_delivery_by_date || d.delivery_date) },
	{ label: 'Dispatch Date', sort: 'custom_dispatch_date', width: 108, nowrap: true, render: (d, h) => h.date(d.custom_dispatch_date) },
	{ label: 'Links', cls: 'text-center', width: 120, render: (d, h) => h.links(d) },
	{ label: 'ASN Detail', width: 70, render: (d, h) => h.asn(d) },
	{ label: 'Workflow Status', sort: 'custom_workflow_status', cls: 'eso-col-wf', width: 150, render: (d, h) => h.wf(d) },
	{ label: 'Invoice No', sort: 'custom_invoice_no', width: 95, render: (d, h) => h.esc(d.invoice_no || '—') },
	{ label: 'Created By', sort: 'owner', width: 106, render: (d, h) => h.esc(d.owner_full_name || d.owner) },
	{ label: 'Grand Total', sort: 'grand_total', cls: 'text-right', width: 120, render: (d, h) => h.money(d) },
];

var EcomSalesOrderListPage = class {
	constructor(page) {
		this.page = page;
		this.wrapper = $(page.main);
		this.page_length = 20;
		this.start = 0;
		this._last_meta = { has_more: 0 };
		this._filters = {};
		this._columns = ESO_COLUMNS;
		this._sort = { field: '', dir: 'desc' };
		this.render_header();
		this.setup_toolbar();
		this.setup_filters();
		// restore saved view before binding events, so the first load already uses it
		this._restore_view_prefs();
		this.bind_events();
		this.load_list();
	}

	setup_toolbar() {
		if (frappe.model.can_create('Sales Order')) {
			this.page.set_primary_action(
				__('New E-Com Order'),
				() => frappe.set_route('ecom-sales-order-entry'),
				'fa fa-plus'
			);
		}
		this.page.add_inner_button(__('Refresh'), () => this.load_list());
		this.page.add_inner_button(__('Offline Orders'), () => frappe.set_route('sales-order-entry-list'));
		if (frappe.model.can_create('Sales Order')) {
			this.page.add_inner_button(__('Download Template'), () => {
				window.open('/api/method/alpinos.ecom_sales_order_import.download_ecom_import_template');
			}, __('Import'));
			this.page.add_inner_button(__('Import Excel'), () => this.open_import_dialog(), __('Import'));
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
		this.btn_export_invoices = this.page.add_inner_button(__('Export Invoices'), () =>
			this.export_selected_invoices()
		);
		if (this.btn_export_invoices) this.btn_export_invoices.hide();
		this.btn_download_pdf = this.page.add_inner_button(__('Download PDFs'), () =>
			this.download_selected_pdfs()
		);
		if (this.btn_download_pdf) this.btn_download_pdf.hide();
		// merged PDF: SO1, Invoice1, SO2, Invoice2, ...
		this.btn_order_invoice = this.page.add_inner_button(__('Order + Invoice'), () =>
			this.download_orders_with_invoices()
		);
		if (this.btn_order_invoice) this.btn_order_invoice.hide();
		// Change & Cancellation Requests (spec 7.11): approved cancellations awaiting the order's cancellation
		if (window.alpinos && alpinos.order_requests && alpinos.order_requests.can_view_pending('Sales Order')) {
			this.page.add_inner_button(__('Pending Cancellation'), () =>
				alpinos.order_requests.open_pending_cancellations('Sales Order')
			);
		}
		this._can_resync = ['Accounts User', 'Accounts Manager', 'System Manager']
			.some((r) => (frappe.user_roles || []).includes(r));
		if (this._can_resync) {
			this.btn_resync_invoices = this.page.add_inner_button(__('Resync Invoice'), () =>
				this.resync_selected_invoices()
			);
			if (this.btn_resync_invoices) this.btn_resync_invoices.hide();
		}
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
				// keep the selection ticked, for Export Invoices
			},
		});
	}

	open_import_dialog() {
		const me = this;
		const d = new frappe.ui.Dialog({
			title: __('Import E-Com Sales Orders'),
			fields: [
				{
					fieldtype: 'HTML',
					options: `<p class="text-muted">${__(
						'One row per SKU line; rows are grouped into an order by PO Number. Use Download Template for the columns. Each order is validated and created individually — failures are reported and skip only that order.'
					)}</p>`,
				},
				{ fieldtype: 'Attach', fieldname: 'file', label: __('Excel / CSV File'), reqd: 1 },
			],
			primary_action_label: __('Import'),
			primary_action(v) {
				if (!v.file) return;
				frappe.call({
					method: 'alpinos.ecom_sales_order_import.import_ecom_sales_orders',
					args: { file_url: v.file },
					freeze: true,
					freeze_message: __('Importing orders...'),
					callback(r) {
						const m = r.message || {};
						d.hide();
						me.show_import_summary(m);
						me.load_list();
					},
				});
			},
		});
		d.show();
	}

	show_import_summary(m) {
		const created = m.created || [];
		const errors = m.errors || [];
		const esc = (s) => frappe.utils.escape_html(String(s == null ? '' : s));
		let html = `<p><b>${created.length}</b> ${__('order(s) created')}, <b>${errors.length}</b> ${__('failed')} (${__('of')} ${cint(m.total_orders)}).</p>`;
		if (created.length) {
			html += '<ul>' + created.map((c) => `<li>${esc(c.po_number)} → <b>${esc(c.sales_order)}</b></li>`).join('') + '</ul>';
		}
		if (errors.length) {
			html += `<p class="text-danger"><b>${__('Errors')}:</b></p><ul>` +
				errors.map((e) => `<li>${esc(e.po_number)} (${esc(e.customer)}): ${esc(e.error)}</li>`).join('') + '</ul>';
		}
		frappe.msgprint({ title: __('Import Result'), message: html, indicator: errors.length ? 'orange' : 'green' });
	}

	setup_filters() {
		const w = this.wrapper;
		this._filters.search = frappe.ui.form.make_control({
			df: { fieldtype: 'Data', fieldname: 'search', label: __('Search (ID, customer)') },
			parent: w.find('.fld-search'), render_input: true,
		});
		this._filters.po_no = frappe.ui.form.make_control({
			df: { fieldtype: 'Data', fieldname: 'po_no', label: __('PO No.') },
			parent: w.find('.fld-po-no'), render_input: true,
		});
		this._filters.status = frappe.ui.form.make_control({
			df: { fieldtype: 'Select', fieldname: 'status', label: __('Status'), options: ESO_STATUS_OPTIONS },
			parent: w.find('.fld-status'), render_input: true,
		});
		this._filters.company = frappe.ui.form.make_control({
			df: { fieldtype: 'Link', fieldname: 'company', label: __('Company'), options: 'Company' },
			parent: w.find('.fld-company'), render_input: true,
		});
		this._filters.workflow_status = frappe.ui.form.make_control({
			df: { fieldtype: 'Select', fieldname: 'workflow_status', label: __('Workflow Status'), options: ESO_WF_STATUS_OPTIONS },
			parent: w.find('.fld-workflow-status'), render_input: true,
		});
		this._filters.customer = frappe.ui.form.make_control({
			df: { fieldtype: 'Link', fieldname: 'customer', label: __('Customer'), options: 'Customer' },
			parent: w.find('.fld-customer'), render_input: true,
		});
		this._filters.from_date = frappe.ui.form.make_control({
			df: { fieldtype: 'Date', fieldname: 'from_date', label: __('From date') },
			parent: w.find('.fld-from-date'), render_input: true,
		});
		this._filters.to_date = frappe.ui.form.make_control({
			df: { fieldtype: 'Date', fieldname: 'to_date', label: __('To date') },
			parent: w.find('.fld-to-date'), render_input: true,
		});
		// Changes(HP) #108
		this._filters.only_invoice = frappe.ui.form.make_control({
			df: { fieldtype: 'Select', fieldname: 'only_invoice', label: __('Only Invoice'), options: '\nYes\nNo' },
			parent: w.find('.fld-only-invoice'), render_input: true,
		});
	}

	bind_events() {
		this.wrapper.find('.btn-eso-list-apply').on('click', () => { this.start = 0; this.load_list(); });
		this.wrapper.find('.btn-eso-list-clear').on('click', () => {
			Object.values(this._filters).forEach((f) => f && f.set_value(''));
			this.start = 0; this.load_list();
		});
		this.wrapper.find('.btn-eso-list-prev').on('click', () => {
			this.start = Math.max(0, this.start - this.page_length); this.load_list();
		});
		this.wrapper.find('.btn-eso-list-next').on('click', () => {
			if (this._last_meta.has_more) { this.start += this.page_length; this.load_list(); }
		});
		this.wrapper.find('.eso-page-length').on('change', (e) => {
			this.page_length = cint($(e.currentTarget).val()) || 20;
			this.start = 0;
			this.load_list();
		});
		this.wrapper.on('change', '.eso-list-select-all', (e) => {
			const checked = $(e.target).prop('checked');
			this.wrapper.find('.eso-list-row-select').prop('checked', checked);
			this.update_selection();
		});
		this.wrapper.on('change', '.eso-list-row-select', () => this.update_selection());
		this.wrapper.on('click', '.eso-list-row', (e) => {
			if ($(e.target).closest('a,button,input[type="checkbox"]').length) return;
			const name = $(e.currentTarget).data('name');
			// shared Sales Order view — same workflow action bar as offline
			if (name) frappe.set_route('sales-order-entry-view', name);
		});
		this.wrapper.on('click', '.eso-list-link-btn', (e) => {
			e.stopPropagation();
			const $btn = $(e.currentTarget);
			const so = $btn.data('so');
			const route = $btn.data('route');
			if (so) frappe.route_options = { sales_order: String(so) };
			if (Array.isArray(route)) frappe.set_route(...route);
		});
		// downloads the already-fetched invoice PDF (no resync); marks it downloaded so bulk export skips it.
		// An order with an invoice per part (Changes(HP) #51) opens the list of its invoices instead.
		this.wrapper.on('click', '.eso-list-si-btn', (e) => alpinos.order_invoice_click(e));
		// touch fallback: title= tooltips are unreachable on touch
		this.wrapper.on('click', '.eso-asn', (e) => {
			e.stopPropagation();
			const tip = $(e.currentTarget).attr('title') || '';
			if (!tip) return;
			const esc = (s) => frappe.utils.escape_html(s);
			frappe.msgprint({
				title: __('ASN Details'),
				message: tip.split('\n').map(esc).join('<br>'),
			});
		});
		this.wrapper.on('click', '.eso-sort-th', (e) => {
			const field = $(e.currentTarget).data('sort');
			if (this._sort.field === field) {
				this._sort.dir = this._sort.dir === 'asc' ? 'desc' : 'asc';
			} else {
				this._sort.field = field;
				this._sort.dir = 'asc';
			}
			this.start = 0;
			this.render_header();
			this.load_list();
		});
		// filters apply as the user types/picks (debounced); Apply button stays for an explicit trigger
		const apply = frappe.utils.debounce(() => { this.start = 0; this.load_list(); }, 350);
		Object.values(this._filters).forEach((f) => {
			if (f && f.$input) f.$input.on('input change awesomplete-selectcomplete', apply);
		});
	}

	// persists filters/sort/page size (not the start offset) via the shared list_prefs helper
	_save_view_prefs() {
		if (!window.alpinos || !alpinos.list_prefs) return;
		const f = this._filters;
		const val = (c) => (c && c.get_value && c.get_value()) || '';
		alpinos.list_prefs.save(ESO_LIST_ROUTE, {
			filters: {
				search: val(f.search),
				po_no: val(f.po_no),
				status: val(f.status),
				company: val(f.company),
				workflow_status: val(f.workflow_status),
				customer: val(f.customer),
				from_date: val(f.from_date),
				to_date: val(f.to_date),
			},
			sort_field: this._sort.field || '',
			sort_dir: this._sort.dir || 'desc',
			page_length: this.page_length,
		});
	}

	// values are validated before use so unknown/renamed keys can't break the page; offset not restored, always page 1
	_restore_view_prefs() {
		if (!window.alpinos || !alpinos.list_prefs) return;
		const saved = alpinos.list_prefs.load(ESO_LIST_ROUTE) || {};
		if (!Object.keys(saved).length) return;
		const filters = (saved.filters && typeof saved.filters === 'object') ? saved.filters : {};
		Object.keys(this._filters).forEach((k) => {
			const c = this._filters[k];
			const v = filters[k];
			// set_input, not set_value — synchronous, fires no change events
			if (c && c.set_input && typeof v === 'string' && v !== '') c.set_input(v);
		});
		const sortable = this._columns.filter((c) => c.sort).map((c) => c.sort);
		if (typeof saved.sort_field === 'string' && sortable.includes(saved.sort_field)) {
			this._sort.field = saved.sort_field;
			this._sort.dir = saved.sort_dir === 'asc' ? 'asc' : 'desc';
			this.render_header();
		}
		const pl = cint(saved.page_length);
		if (ESO_PAGE_LENGTHS.includes(pl)) {
			this.page_length = pl;
			this.wrapper.find('.eso-page-length').val(String(pl));
		}
	}

	_args() {
		const f = this._filters;
		return {
			start: this.start,
			page_length: this.page_length,
			channel: 'E-com',
			search: f.search.get_value() || '',
			po_no: f.po_no.get_value() || '',
			status: f.status.get_value() || '',
			company: f.company.get_value() || '',
			workflow_status: f.workflow_status.get_value() || '',
			customer: f.customer.get_value() || '',
			from_date: f.from_date.get_value() || '',
			to_date: f.to_date.get_value() || '',
			only_invoice: (f.only_invoice && f.only_invoice.get_value()) || '',
			sort_field: this._sort.field || '',
			sort_dir: this._sort.dir || 'desc',
		};
	}

	load_list() {
		const me = this;
		// every reload path funnels through here — single save point for prefs
		this._save_view_prefs();
		frappe.call({
			method: 'alpinos.sales_order_api.get_sales_order_entry_list',
			args: me._args(),
			freeze: true, freeze_message: __('Loading...'),
			callback(r) {
				if (r.exc) return;
				const msg = r.message || {};
				me._last_meta = {
					has_more: cint(msg.has_more), start: cint(msg.start), page_length: cint(msg.page_length),
				};
				me.render_rows(msg.data || []);
				me.update_pager();
			},
		});
	}

	render_header() {
		// colgroup so the header row and the data rows share one column grid
		const table = this.wrapper.find('.eso-list-table');
		let cg = table.children('colgroup');
		if (!cg.length) { cg = $('<colgroup></colgroup>'); table.prepend(cg); }
		cg.empty().append(`<col style="width:${ESO_SELECT_COL_WIDTH}px">`);
		this._columns.forEach((c) => cg.append(`<col style="width:${c.width}px">`));
		// Inline, as alpinos_pages.css's .alp-scroll--wide min-width outranks the page's own rule.
		table.css('min-width', `${this._columns.reduce((sum, c) => sum + c.width, ESO_SELECT_COL_WIDTH)}px`);

		const tr = this.wrapper.find('.eso-list-table thead tr').empty();
		tr.append('<th style="text-align:center;"><input type="checkbox" class="eso-list-select-all"></th>');
		this._columns.forEach((c) => {
			if (!c.sort) {
				tr.append(`<th class="${c.cls || ''}">${__(c.label)}</th>`);
				return;
			}
			const active = this._sort.field === c.sort;
			// The label may wrap between its words (never clipped); the no-break space keeps the
			// arrow on the label's last line.
			const arrow = active ? (this._sort.dir === 'asc' ? '\u00a0▲' : '\u00a0▼') : '\u00a0⇅';
			tr.append(
				`<th class="${c.cls || ''} eso-sort-th" data-sort="${c.sort}" ` +
				`style="cursor:pointer; user-select:none;" title="${__('Click to sort')}">` +
				`${__(c.label)}<span class="text-muted" style="font-size:10px; opacity:${active ? 1 : 0.4};">${arrow}</span></th>`
			);
		});
	}

	render_rows(rows) {
		const tb = this.wrapper.find('.eso-list-table tbody').empty();
		if (!rows.length) {
			tb.append(`<tr><td colspan="${this._columns.length + 1}" class="text-muted text-center">${__('No E-Com Sales Orders found')}</td></tr>`);
			return;
		}
		const esc = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
		const helpers = {
			esc,
			date: (v) => (v && frappe.datetime.str_to_user(String(v))) || '—',
			money: (d) => format_currency(d.grand_total || 0, d.currency),
			wf: (d) => {
				const wf = d.custom_workflow_status || '';
				const c = ESO_WF_COLORS[wf] || 'gray';
				return wf ? `<span class="indicator-pill ${c}">${esc(wf)}</span>` : '—';
			},
			links: (d) => {
				const btns = [];
				const mk = (label, route, title) =>
					`<button type="button" class="btn btn-xs btn-default eso-list-link-btn" data-route='${esc(JSON.stringify(route))}' title="${esc(title)}">${label}</button>`;
				// PL / DN open the list filtered to this Sales Order
				const mkList = (label, listRoute, title) =>
					`<button type="button" class="btn btn-xs btn-default eso-list-link-btn" data-route='${esc(JSON.stringify([listRoute]))}' data-so="${esc(d.name)}" title="${esc(title)}">${label}</button>`;
				if (d.pick_list && frappe.model.can_read('Pick List')) btns.push(mkList('PL', 'pick_list_list', __('Pick Lists for {0}', [d.name])));
				if (d.delivery_note && frappe.model.can_read('Delivery Note')) btns.push(mkList('DN', 'delivery_note_entry_list', __('Delivery Notes for {0}', [d.name])));
				if (d.sales_invoice && frappe.model.can_read('Sales Invoice')) btns.push(mk('INV', ['Form', 'Sales Invoice', d.sales_invoice], d.sales_invoice));
				// Changes(HP) #51: "SI (2)" when the order has an invoice per part; it opens the list
				const si = alpinos.order_invoice_button(d, 'eso-list-si-btn');
				if (si) btns.push(si);
				return btns.join(' ') || '—';
			},
			asn: (d) => {
				// from the SO's Post Dispatch records; full breakdown on hover/tap
				const list = Array.isArray(d.asn_details) ? d.asn_details : [];
				if (!list.length) return '—';
				const line = (a) => {
					const parts = [a.asn_id || '(no ASN ID)'];
					if (a.asn_status) parts.push(a.asn_status);
					if (a.asn_date) parts.push(frappe.datetime.str_to_user(a.asn_date));
					if (a.delivery_note) parts.push('DN ' + a.delivery_note);
					return parts.join(' — ');
				};
				const tip = list.map(line).join('\n');
				const first = list[0];
				const head = esc(first.asn_id || first.asn_status || 'ASN');
				const label = list.length > 1 ? `${head} +${list.length - 1}` : head;
				return `<span class="eso-asn" title="${esc(tip)}" style="cursor: pointer; border-bottom: 1px dotted var(--text-muted);">${label}</span>`;
			},
		};
		rows.forEach((d) => {
			const cells = this._columns.map((c) => `<td class="${c.cls || ''}"${c.nowrap ? ' style="white-space:nowrap"' : ''}>${c.render(d, helpers)}</td>`).join('');
			tb.append(`<tr class="eso-list-row" data-name="${esc(d.name)}" style="cursor:pointer;"><td style="text-align:center;"><input type="checkbox" class="eso-list-row-select" data-name="${esc(d.name)}"></td>${cells}</tr>`);
		});
		// spec 9.4: rows whose documents may not be downloaded now (server flag downloads_blocked)
		if (window.alpinos && alpinos.order_requests) alpinos.order_requests.note_download_rows(tb, rows, '.eso-list-row-select');
		this.wrapper.find('.eso-list-select-all').prop('checked', false);
		this.update_selection();
	}

	update_pager() {
		const n = this.wrapper.find('.eso-list-table tbody tr.eso-list-row').length;
		if (!n) {
			this.wrapper.find('.eso-list-count').text(__('No rows on this page'));
		} else {
			const from = this._last_meta.start + 1;
			const to = this._last_meta.start + n;
			this.wrapper.find('.eso-list-count').text(__('Showing {0}–{1}', [from, to]));
		}
		this.wrapper.find('.btn-eso-list-prev').prop('disabled', this.start <= 0);
		this.wrapper.find('.btn-eso-list-next').prop('disabled', !this._last_meta.has_more);
	}

	_selected_names() {
		const names = [];
		this.wrapper.find('.eso-list-row-select:checked').each((i, el) => names.push($(el).data('name')));
		return names;
	}

	update_selection() {
		const all = this.wrapper.find('.eso-list-row-select');
		const checked = this.wrapper.find('.eso-list-row-select:checked');
		this.wrapper.find('.eso-list-select-all').prop('checked', all.length > 0 && checked.length === all.length);
		if (checked.length > 0) {
			if (this.btn_export_invoices) this.btn_export_invoices.show();
			if (this.btn_download_pdf) this.btn_download_pdf.show();
			if (this.btn_order_invoice) this.btn_order_invoice.show();
			if (this.btn_resync_invoices) this.btn_resync_invoices.show();
			if (this.page.set_indicator) this.page.set_indicator(__('{0} selected', [checked.length]), 'orange');
		} else {
			if (this.btn_export_invoices) this.btn_export_invoices.hide();
			if (this.btn_download_pdf) this.btn_download_pdf.hide();
			if (this.btn_order_invoice) this.btn_order_invoice.hide();
			if (this.btn_resync_invoices) this.btn_resync_invoices.hide();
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
		// warn when some selected orders have no fetched invoice yet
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
		// pre-check so "none have an invoice" shows a clean message, not a server error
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
}
