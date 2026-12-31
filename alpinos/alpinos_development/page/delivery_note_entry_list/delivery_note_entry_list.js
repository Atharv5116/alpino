// Every filter on the page, in one list: the controls, the saved view and the server args
// all read it, so a new filter is added in one place (Changes(HP) #47). `var`, because the
// page script is re-evaluated on navigation and a re-declared const blanks the page.
var FILTER_KEYS = [
	'search',
	'sales_order',
	'invoice_no',
	'lr_no',
	'dispatch_from',
	'dispatch_to',
	'customer',
	'status',
	'company',
];

frappe.pages['delivery_note_entry_list'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __('Alpino Delivery Notes'),
		single_column: true,
	});
	page.main.html(frappe.render_template('delivery_note_entry_list'));
	wrapper.page_instance = new DeliveryNoteListPage(page);
};

var DeliveryNoteListPage = class {
	constructor(page) {
		this.page = page;
		this.wrapper = $(page.main);
		// 100 rows by default (Changes(HP) 16 Nov); a size picked from the list is remembered
		this.page_length = 100;
		this.start = 0;
		this._prefs_route = 'delivery_note_entry_list';
		this._last_meta = { has_more: 0 };
		this._filter_fields = {};
		// Opened from a Sales Order's "DN" button -> shows every DN of that SO.
		this.so_filter = (frappe.route_options && frappe.route_options.sales_order) || '';
		if (frappe.route_options) delete frappe.route_options.sales_order;
		this.setup_toolbar();
		this.setup_filters();
		this.bind_events();
		this._restore_view_prefs();
		this._render_so_banner();
		this.load_list();
	}

	_render_so_banner() {
		let $b = this.wrapper.find('.dnl-so-filter-banner');
		if (!this.so_filter) { $b.remove(); return; }
		if (!$b.length) {
			$b = $('<div class="dnl-so-filter-banner" style="margin-bottom:12px; padding:8px 12px; border-radius:6px; background:var(--bg-color,#f4f5f6); border:1px solid var(--border-color,#d1d8dd); display:flex; align-items:center; gap:10px;"></div>');
			this.wrapper.find('.dnl-container').prepend($b);
		}
		$b.html('<span>Showing Delivery Notes for Sales Order <strong>' + frappe.utils.escape_html(this.so_filter) + '</strong></span>');
		$('<button type="button" class="btn btn-xs btn-default">Show all</button>')
			.appendTo($b)
			.on('click', () => { this.so_filter = ''; this.start = 0; this._render_so_banner(); this.load_list(); });
	}

	setup_toolbar() {
		this.page.add_inner_button(__('Refresh'), () => this.load_list());
		// Warehouse Admin / Manager only.
		const isWarehouse = ['Warehouse Admin', 'Warehouse Manager', 'System Manager']
			.some((r) => frappe.user.has_role(r));
		if (isWarehouse) {
			this.page.add_inner_button(__('Download LR Excel'), () => this.download_lr_excel(), __('LR'));
			this.page.add_inner_button(__('Upload LR Excel'), () => this.upload_lr_excel(), __('LR'));
		}
	}

	_selected_names() {
		const names = [];
		this.wrapper.find('.dnl-row-select:checked').each((i, el) => {
			names.push($(el).data('name'));
		});
		return names;
	}

	// Ticked rows win; with nothing ticked this stays the old behaviour —
	// every draft Delivery Note dispatching today.
	download_lr_excel() {
		const base =
			'/api/method/alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry.download_lr_excel';
		const names = this._selected_names();
		const url = names.length
			? base + '?delivery_notes=' + encodeURIComponent(JSON.stringify(names))
			: base;
		const w = window.open(frappe.urllib.get_full_url(url), '_blank');
		if (!w) frappe.msgprint(__('Please allow pop-ups to download the LR Excel.'));
	}

	upload_lr_excel() {
		const me = this;
		new frappe.ui.FileUploader({
			allow_multiple: false,
			restrictions: { allowed_file_types: ['.xlsx', '.xls'] },
			on_success: (file_doc) => {
				// A big sheet runs as a background job: its result comes back as this event
				// (and a bell notification), so the request no longer hits the 120 s limit.
				frappe.realtime.off('lr_upload_done');
				frappe.realtime.on('lr_upload_done', (m) => {
					me._show_lr_result(m || {});
					me.load_list();
				});
				frappe.dom.freeze(__('Updating LR numbers & submitting...'));
				frappe.call({
					method: 'alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry.upload_lr_excel',
					args: { file_url: file_doc.file_url },
					always: () => frappe.dom.unfreeze(),
					callback: (r) => {
						if (r.exc || !r.message) return;
						const m = r.message;
						if (m.mode === 'queued' || m.mode === 'running') {
							frappe.msgprint({ title: __('LR Update'), message: frappe.utils.escape_html(m.message || ''), indicator: 'blue' });
							return;
						}
						me._show_lr_result(m);
						me.load_list();
					},
				});
			},
		});
	}

	_show_lr_result(m) {
		let html = '<p><b>' + frappe.utils.escape_html(m.message || '') + '</b></p>';
		if ((m.failed || []).length) {
			html += '<table class="table table-bordered" style="font-size:12px;"><thead><tr>' +
				'<th>Row</th><th>Sales Order</th><th>Reason</th></tr></thead><tbody>';
			m.failed.forEach((f) => {
				html += '<tr><td>' + f.row + '</td><td>' +
					frappe.utils.escape_html(f.sales_order || '') + '</td><td>' +
					frappe.utils.escape_html(f.reason || '') + '</td></tr>';
			});
			html += '</tbody></table>';
		}
		frappe.msgprint({
			title: __('LR Update Result'),
			message: html,
			indicator: (m.failed || []).length ? 'orange' : 'green',
		});
	}

	setup_filters() {
		const w = this.wrapper;
		this._filter_fields.search = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Data',
				fieldname: 'search',
				label: __('Search (ID, Customer, Buyer ID)'),
			},
			parent: w.find('.fld-search'),
			render_input: true,
		});
		// Changes(HP) #47: the fields people search notes by, each on its own.
		this._filter_fields.sales_order = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Data',
				fieldname: 'sales_order',
				label: __('Sales Order'),
			},
			parent: w.find('.fld-sales-order'),
			render_input: true,
		});
		this._filter_fields.invoice_no = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Data',
				fieldname: 'invoice_no',
				label: __('Invoice No.'),
			},
			parent: w.find('.fld-invoice-no'),
			render_input: true,
		});
		this._filter_fields.lr_no = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Data',
				fieldname: 'lr_no',
				label: __('LR No.'),
			},
			parent: w.find('.fld-lr-no'),
			render_input: true,
		});
		this._filter_fields.dispatch_from = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Date',
				fieldname: 'dispatch_from',
				label: __('Dispatch Date - From'),
			},
			parent: w.find('.fld-dispatch-from'),
			render_input: true,
		});
		this._filter_fields.dispatch_to = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Date',
				fieldname: 'dispatch_to',
				label: __('Dispatch Date - To'),
			},
			parent: w.find('.fld-dispatch-to'),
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
		// The Status column reads the workflow stage off the docstatus, so the filter offers
		// the same three values. ERPNext's own status (To Bill, Closed, ...) named different
		// things in the dropdown and the column, which is what Changes(HP) #47 replaces.
		this._filter_fields.status = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Select',
				fieldname: 'status',
				label: __('Workflow Status'),
				options: '\nDraft\nDispatched\nCancelled',
			},
			parent: w.find('.fld-status'),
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
	}

	bind_events() {
		this.wrapper.find('.btn-dnl-apply').on('click', () => {
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		});
		this.wrapper.find('.btn-dnl-clear').on('click', () => {
			Object.values(this._filter_fields).forEach((f) => f && f.set_value(''));
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		});
		this.wrapper.find('.dnl-page-size').on('change', (e) => {
			this.page_length = cint($(e.currentTarget).val()) || 100;
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		});
		// Changes(HP) #111: a header click sorts every record on the server, from page 1
		this.wrapper.on('click', '.dnl-sort-th', (e) => {
			const field = $(e.currentTarget).data('sort');
			if (!field) return;
			const cur = this._sort || { field: '', dir: 'desc' };
			this._sort = cur.field === field
				? { field, dir: cur.dir === 'asc' ? 'desc' : 'asc' }
				: { field, dir: 'asc' };
			this.start = 0;
			this.load_list();
		});
		this.wrapper.on('click', '.dnl-row', (e) => {
			if ($(e.target).closest('a,button,input').length) return;
			const name = $(e.currentTarget).data('name');
			if (!name) return;
			frappe.set_route('delivery_note_entry', name);
		});
		this.wrapper.on('change', '.dnl-select-all', (e) => {
			this.wrapper.find('.dnl-row-select').prop('checked', $(e.target).prop('checked'));
			this.update_selection();
		});
		this.wrapper.on('change', '.dnl-row-select', () => this.update_selection());
	}

	// Selection lives on the rows currently rendered, so it clears whenever the
	// list reloads (filter, page size, paging).
	update_selection() {
		const boxes = this.wrapper.find('.dnl-row-select');
		const checked = this.wrapper.find('.dnl-row-select:checked').length;
		this.wrapper.find('.dnl-select-all').prop('checked', !!boxes.length && checked === boxes.length);
		if (checked && this.page.set_indicator) {
			this.page.set_indicator(__('{0} selected', [checked]), 'orange');
		} else if (this.page.clear_indicator) {
			this.page.clear_indicator();
		}
	}

	// Persists filters + page size, never the pagination offset — a fresh visit starts at page 1.
	_save_view_prefs() {
		if (!(window.alpinos && alpinos.list_prefs)) return;
		const f = this._filter_fields;
		var saved = { page_length: this.page_length, page_length_v: 2 };
		FILTER_KEYS.forEach(function (k) {
			saved[k] = (f[k] && f[k].get_value()) || '';
		});
		alpinos.list_prefs.save(this._prefs_route, saved);
	}

	// Applies the saved view to instance state + UI controls before the first data load.
	_restore_view_prefs() {
		if (!(window.alpinos && alpinos.list_prefs)) return;
		const saved = alpinos.list_prefs.load(this._prefs_route);
		if (!saved || typeof saved !== 'object') return;
		const f = this._filter_fields;
		FILTER_KEYS.forEach((k) => {
			const v = saved[k];
			if (typeof v !== 'string' || !v || !f[k]) return;
			// set_input applies synchronously so the first load_list() reads the restored values.
			if (typeof f[k].set_input === 'function') {
				f[k].set_input(v);
			} else {
				f[k].set_value(v);
			}
		});
		// a size saved before 100 became the default (always 20 then) is not restored
		const pl = cint(saved.page_length);
		if (cint(saved.page_length_v) === 2 && [20, 50, 100].includes(pl)) {
			this.page_length = pl;
			this.wrapper.find('.dnl-page-size').val(String(pl));
		}
	}

	_args() {
		const f = this._filter_fields;
		var args = {
			start: this.start, page_length: this.page_length,
			sort_field: (this._sort && this._sort.field) || '', sort_dir: (this._sort && this._sort.dir) || '',
		};
		FILTER_KEYS.forEach(function (k) {
			args[k] = (f[k] && f[k].get_value()) || '';
		});
		// A Sales Order carried in from another page wins over the typed one.
		if (this.so_filter) args.sales_order = this.so_filter;
		return args;
	}

	load_list() {
		const me = this;
		frappe.call({
			method: 'alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry.get_delivery_note_list',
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
					total: cint(msg.total),
				};
				me.render_rows(msg.data || []);
				me.update_pager();
			},
		});
	}

	render_rows(rows) {
		const tb = this.wrapper.find('.dnl-table tbody').empty();
		this.wrapper.find('.dnl-select-all').prop('checked', false);
		if (!rows.length) {
			tb.append(`<tr><td colspan="15" class="text-muted text-center">${__('No Delivery Notes found')}</td></tr>`);
			this.update_selection();
			return;
		}
		const esc = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
		const dash = (v) => (v == null || v === '' ? '—' : esc(v));
		const only_date = (v) => (v ? String(v).substring(0, 10) : '—');
		rows.forEach((d) => {
			// Workflow-aligned status: Draft -> Dispatched -> Cancelled.
			let wf = 'Draft';
			let status_color = 'red';
			if (d.docstatus === 2) {
				wf = 'Cancelled';
				status_color = 'darkgrey';
			} else if (d.docstatus === 1) {
				wf = 'Dispatched';
				status_color = 'green';
			}
			const customer = d.custom_dn_so_customer_name || d.customer_name || '';
			tb.append(`<tr class="dnl-row" data-name="${esc(d.name)}" style="cursor:pointer;">
				<td style="text-align:center;"><input type="checkbox" class="dnl-row-select" data-name="${esc(d.name)}"></td>
				<td><strong>${esc(d.name)}</strong></td>
				<td><span class="indicator-pill ${status_color}">${esc(wf)}</span></td>
				<td>${dash(d.custom_sales_order_id)}</td>
				<td>${dash(customer)}</td>
				<td>${dash(d.buyer_id)}</td>
				<td>${only_date(d.posting_date)}</td>
				<td>${only_date(d.custom_dispatch_date)}</td>
				<td>${dash(d.company)}</td>
				<td>${dash(d.custom_transporter_name)}</td>
				<td>${dash(d.custom_lr_gr_no)}</td>
				<td>${dash(d.custom_invoice_no)}</td>
				<td>${dash(d.custom_assigned_to)}</td>
				<td style="text-align:right;">${d.custom_total_boxes == null ? '—' : esc(d.custom_total_boxes)}</td>
			</tr>`);
		});
	}

	update_pager() {
		// Changes(HP) #111: total, page numbers, first / last, go to page
		alpinos.pager.render(this.wrapper.find('.dnl-pager'), {
			start: this._last_meta.start,
			page_length: this._last_meta.page_length || this.page_length,
			total: this._last_meta.total,
		}, (new_start) => {
			this.start = new_start;
			this.load_list();
		});
		const sort = this._sort || {};
		this.wrapper.find('.dnl-sort-th .dnl-sort-mark').remove();
		if (sort.field) {
			this.wrapper.find(`.dnl-sort-th[data-sort="${sort.field}"]`)
				.append(`<span class="dnl-sort-mark">${sort.dir === 'asc' ? '▲' : '▼'}</span>`);
		}
	}

}

frappe.pages['delivery_note_entry_list'].on_page_show = function (wrapper) {
	if (wrapper.page_instance) {
		wrapper.page_instance.start = 0;
		wrapper.page_instance.load_list();
	}
};
