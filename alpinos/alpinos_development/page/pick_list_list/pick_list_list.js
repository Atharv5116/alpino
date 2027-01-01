frappe.pages['pick_list_list'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __('Alpino Pick Lists'),
		single_column: true,
	});
	page.main.html(frappe.render_template('pick_list_list'));
	wrapper.page_instance = new PickListListPage(page);
};

var PickListListPage = class {
	constructor(page) {
		this.page = page;
		this.wrapper = $(page.main);
		// 100 rows by default (Changes(HP) 16 Nov); a size picked from the list is remembered
		this.page_length = 100;
		this.start = 0;
		this._prefs_route = 'pick_list_list';
		this._last_meta = { has_more: 0 };
		this._filter_fields = {};
		this.so_filter = '';
		this._sort = { field: '', dir: 'desc' };
		this._suspend_auto = false;
		this.setup_toolbar();
		this.setup_filters();
		// an SO deep-link scopes to a CLEAN view (drops stale filters); otherwise restore saved filters — never both
		if (!this._consume_so_route()) this._restore_view_prefs();
		this.bind_events();
		this.load_list();
	}

	_consume_so_route() {
		// reads (and clears) an SO deep-link from route_options, scoping the list to just that SO.
		// Returns true when a link was consumed. Safe to call on every page show.
		const so = (frappe.route_options && frappe.route_options.sales_order) || '';
		if (frappe.route_options) delete frappe.route_options.sales_order;
		if (!so) return false;
		this.so_filter = so;
		this._suspend_auto = true;   // programmatic sets must not trigger auto-apply loads
		const set_sync = (c, v) => {
			if (!c) return;
			if (typeof c.set_input === 'function') c.set_input(v);
			else c.set_value(v);
		};
		set_sync(this._filter_fields.search, '');
		set_sync(this._filter_fields.status, '');
		set_sync(this._filter_fields.company, '');
		set_sync(this._filter_fields.delivery_note, '');
		set_sync(this._filter_fields.sales_order, so);
		this._suspend_auto = false;
		this.start = 0;
		this._render_so_banner();
		return true;
	}

	_render_so_banner() {
		let $b = this.wrapper.find('.pl-so-filter-banner');
		if (!this.so_filter) { $b.remove(); return; }
		if (!$b.length) {
			$b = $('<div class="pl-so-filter-banner" style="margin-bottom:12px; padding:8px 12px; border-radius:6px; background:var(--bg-color,#f4f5f6); border:1px solid var(--border-color,#d1d8dd); display:flex; align-items:center; gap:10px;"></div>');
			this.wrapper.find('.pl-list-container').prepend($b);
		}
		$b.html('<span>Showing Pick Lists for Sales Order <strong>' + frappe.utils.escape_html(this.so_filter) + '</strong></span>');
		$('<button type="button" class="btn btn-xs btn-default">Show all</button>')
			.appendTo($b)
			.on('click', () => {
				this.so_filter = '';
				this._suspend_auto = true;
				const c = this._filter_fields.sales_order;
				if (c) (typeof c.set_input === 'function' ? c.set_input('') : c.set_value(''));
				this._suspend_auto = false;
				this.start = 0;
				this._render_so_banner();
				this.load_list();
			});
	}

	setup_toolbar() {
		this.page.add_inner_button(__('Refresh'), () => this.load_list());
		this.btn_bulk_edit = this.page.add_inner_button(__('Edit'), () => this.bulk_edit_fields());
		if (this.btn_bulk_edit) this.btn_bulk_edit.hide();
		this.btn_download_stickers = this.page.add_inner_button(__('Download Stickers'), () =>
			this.download_stickers()
		);
		if (this.btn_download_stickers) this.btn_download_stickers.hide();
		this.btn_download_pdf = this.page.add_inner_button(__('Download PDF'), () =>
			this.download_pdfs()
		);
		if (this.btn_download_pdf) this.btn_download_pdf.hide();
		// Changes(HP) #59: warehouse bulk actions. Hidden unless the user holds a
		// warehouse role, so the rest of the team never sees a button the server refuses.
		this._can_bulk =
			frappe.user.has_role('Warehouse Admin') ||
			frappe.user.has_role('Warehouse Manager') ||
			frappe.user.has_role('System Manager');
		if (this._can_bulk) {
			this.btn_bulk_submit = this.page.add_inner_button(__('Submit Selected'), () =>
				this.bulk_submit()
			);
			if (this.btn_bulk_submit) this.btn_bulk_submit.hide();
			this.btn_bulk_dn = this.page.add_inner_button(__('Create Delivery Notes'), () =>
				this.bulk_create_delivery_notes()
			);
			if (this.btn_bulk_dn) this.btn_bulk_dn.hide();
		}
		// Change & Cancellation Requests (spec 7.11): approved cancellations awaiting Warehouse
		if (window.alpinos && alpinos.order_requests && alpinos.order_requests.can_view_pending('Pick List')) {
			this.page.add_inner_button(__('Pending Cancellation'), () =>
				alpinos.order_requests.open_pending_cancellations('Pick List')
			);
		}
	}

	_bulk_result_message(res, noun) {
		// One line per outcome. A skip is not a failure and reads differently, because in a
		// batch of forty "not ready yet" and "broken" are different news.
		const esc = frappe.utils.escape_html;
		const parts = [`<p><b>${esc(String(res.counts.done))}</b> ${esc(noun)}.</p>`];
		if ((res.skipped || []).length) {
			parts.push(
				`<p><b>${res.skipped.length}</b> ${__('skipped')}:</p><ul>` +
					res.skipped
						.map((r) => `<li>${esc(r.name)} — ${esc(r.reason)}</li>`)
						.join('') +
					'</ul>'
			);
		}
		if ((res.failed || []).length) {
			parts.push(
				`<p style="color:var(--text-danger,#c0392b);"><b>${res.failed.length}</b> ${__('failed')}:</p><ul>` +
					res.failed.map((r) => `<li>${esc(r.name)} — ${esc(r.error)}</li>`).join('') +
					'</ul>'
			);
		}
		return parts.join('');
	}

	bulk_submit() {
		const pick_lists = this._selected_names();
		if (!pick_lists.length) {
			frappe.msgprint(__('Please select at least one Pick List.'));
			return;
		}
		frappe.confirm(
			__('Submit {0} Pick List(s)? Submitting cannot be undone.', [pick_lists.length]),
			() => {
				frappe.dom.freeze(__('Submitting…'));
				frappe.call({
					method: 'alpinos.bulk_dispatch.bulk_submit_pick_lists',
					args: { pick_lists },
					always: () => frappe.dom.unfreeze(),
					callback: (r) => {
						if (!r.message) return;
						frappe.msgprint({
							title: __('Bulk Submit'),
							message: this._bulk_result_message(r.message, __('submitted')),
							indicator: r.message.counts.failed ? 'red' : 'green',
						});
						this.load_list();
					},
				});
			}
		);
	}

	bulk_create_delivery_notes() {
		const pick_lists = this._selected_names();
		if (!pick_lists.length) {
			frappe.msgprint(__('Please select at least one Pick List.'));
			return;
		}
		frappe.dom.freeze(__('Creating Delivery Notes…'));
		frappe.call({
			method: 'alpinos.bulk_dispatch.bulk_create_delivery_notes',
			args: { pick_lists },
			always: () => frappe.dom.unfreeze(),
			callback: (r) => {
				if (!r.message) return;
				frappe.msgprint({
					title: __('Create Delivery Notes'),
					message: this._bulk_result_message(r.message, __('Draft Delivery Note(s) created')),
					indicator: r.message.counts.failed ? 'red' : 'green',
				});
				this.load_list();
			},
		});
	}

	_selected_names() {
		const names = [];
		this.wrapper.find('.pl-list-row-select:checked').each((i, el) => {
			names.push($(el).data('name'));
		});
		return names;
	}

	download_stickers() {
		const pick_lists = this._selected_names();
		if (!pick_lists.length) {
			frappe.msgprint(__('Please select at least one Pick List.'));
			return;
		}
		const url =
			'/api/method/alpinos.pick_list_api.generate_pick_list_stickers_bulk?pick_lists=' +
			encodeURIComponent(JSON.stringify(pick_lists));
		const w = window.open(frappe.urllib.get_full_url(url), '_blank');
		if (!w) frappe.msgprint(__('Please allow pop-ups to download the stickers PDF.'));
	}

	download_pdfs() {
		const pick_lists = this._selected_names();
		if (!pick_lists.length) {
			frappe.msgprint(__('Please select at least one Pick List.'));
			return;
		}
		const url =
			'/api/method/alpinos.pick_list_api.download_pick_list_pdfs_zip?pick_lists=' +
			encodeURIComponent(JSON.stringify(pick_lists));
		const w = window.open(frappe.urllib.get_full_url(url), '_blank');
		if (!w) frappe.msgprint(__('Please allow pop-ups to download the PDF ZIP.'));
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
		this._filter_fields.status = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Select',
				fieldname: 'status',
				label: __('Workflow Status'),
				options: '\nDraft\nPicking Pending\nPicking In Progress\nSticker Pending\nSubmission Pending\nReady To Dispatch\nPartial Ready To Dispatch\nForced Ready To Dispatch\nDispatched\nCancelled',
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
		this._filter_fields.sales_order = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Link',
				fieldname: 'sales_order',
				label: __('Sales Order'),
				options: 'Sales Order',
			},
			parent: w.find('.fld-sales_order'),
			render_input: true,
		});
		this._filter_fields.delivery_note = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Link',
				fieldname: 'delivery_note',
				label: __('Delivery Note'),
				options: 'Delivery Note',
			},
			parent: w.find('.fld-delivery_note'),
			render_input: true,
		});
		// SO scoping is applied by _consume_so_route() so it also works on re-entry via on_page_show
	}

	bind_events() {
		this.wrapper.find('.btn-pl-list-apply').on('click', () => {
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		});
		this.wrapper.find('.btn-pl-list-clear').on('click', () => {
			this._suspend_auto = true;
			Object.values(this._filter_fields).forEach((f) => f && f.set_value(''));
			this._suspend_auto = false;
			this.so_filter = '';
			this._render_so_banner();
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		});

		// any filter change reloads immediately; guarded by _suspend_auto so programmatic sets don't loop
		const auto = () => {
			if (this._suspend_auto) return;
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		};
		['status', 'company', 'sales_order', 'delivery_note'].forEach((k) => {
			const c = this._filter_fields[k];
			if (c && c.$input) c.$input.on('change awesomplete-selectcomplete', auto);
		});
		const s = this._filter_fields.search;
		if (s && s.$input) {
			s.$input.on('keydown', (e) => { if (e.which === 13) auto(); });
			s.$input.on('input', frappe.utils.debounce(auto, 400));
		}
		this.wrapper.find('.pl-list-page-size').on('change', (e) => {
			const v = cint($(e.currentTarget).val());
			this.page_length = [20, 50, 100].includes(v) ? v : 100;
			$(e.currentTarget).val(String(this.page_length));
			this.start = 0;
			this._save_view_prefs();
			this.load_list();
		});
		// Changes(HP) #111: a header click sorts every record on the server, from page 1
		this.wrapper.on('click', '.pl-sort-th', (e) => {
			const field = $(e.currentTarget).data('sort');
			if (!field) return;
			this._sort = this._sort.field === field
				? { field, dir: this._sort.dir === 'asc' ? 'desc' : 'asc' }
				: { field, dir: 'asc' };
			this.start = 0;
			this.load_list();
		});
		this.wrapper.on('click', '.pl-list-row', (e) => {
			if ($(e.target).closest('a,button,input[type="checkbox"]').length) return;
			const name = $(e.currentTarget).data('name');
			if (!name) return;
			frappe.set_route('pick_list_entry', name);
		});
		// one SO per Pick List, so open the SO detail view directly rather than a filtered list
		this.wrapper.on('click', '.pl-so-link', (e) => {
			e.preventDefault();
			e.stopPropagation();
			const so = $(e.currentTarget).data('so');
			if (so) frappe.set_route('sales-order-entry-view', String(so));
		});
		this.wrapper.on('change', '.pl-list-select-all', (e) => {
			const checked = $(e.target).prop('checked');
			this.wrapper.find('.pl-list-row-select').prop('checked', checked);
			this.update_selection();
		});
		this.wrapper.on('change', '.pl-list-row-select', () => {
			this.update_selection();
		});
	}

	_save_view_prefs() {
		if (!(window.alpinos && alpinos.list_prefs)) return;
		const f = this._filter_fields;
		alpinos.list_prefs.save(this._prefs_route, {
			search: (f.search && f.search.get_value()) || '',
			status: (f.status && f.status.get_value()) || '',
			company: (f.company && f.company.get_value()) || '',
			page_length: this.page_length,
			page_length_v: 2,
		});
	}

	// runs before the first load_list(); every value is validated so a stale/renamed key can't
	// break the page; pagination offset is never restored — the list always opens on page 1
	_restore_view_prefs() {
		if (!(window.alpinos && alpinos.list_prefs)) return;
		let saved = {};
		try {
			saved = alpinos.list_prefs.load(this._prefs_route) || {};
		} catch (e) {
			saved = {};
		}
		const f = this._filter_fields;
		// set_input applies synchronously so the first load_list() sees it; set_value is promise-based
		const set_sync = (c, v) => {
			if (!c) return;
			if (typeof c.set_input === 'function') c.set_input(v);
			else c.set_value(v);
		};
		try {
			if (typeof saved.search === 'string') {
				set_sync(f.search, saved.search);
			}
			const status_options = ['', 'Draft', 'Picking Pending', 'Picking In Progress', 'Sticker Pending', 'Submission Pending', 'Ready To Dispatch', 'Partial Ready To Dispatch', 'Forced Ready To Dispatch', 'Dispatched', 'Cancelled'];
			if (typeof saved.status === 'string' && status_options.includes(saved.status)) {
				set_sync(f.status, saved.status);
			}
			if (typeof saved.company === 'string') {
				set_sync(f.company, saved.company);
			}
			// a size saved before 100 became the default (always 20 then) is not restored
			const pl = cint(saved.page_length);
			if (cint(saved.page_length_v) === 2 && [20, 50, 100].includes(pl)) {
				this.page_length = pl;
			}
		} catch (e) {
			// a malformed saved state must never block the page
		}
		this.wrapper.find('.pl-list-page-size').val(String(this.page_length));
	}

	_args() {
		const f = this._filter_fields;
		return {
			start: this.start,
			page_length: this.page_length,
			search: f.search.get_value() || '',
			status: f.status.get_value() || '',
			company: f.company.get_value() || '',
			sales_order: (f.sales_order && f.sales_order.get_value()) || '',
			delivery_note: (f.delivery_note && f.delivery_note.get_value()) || '',
			sort_field: this._sort.field || '',
			sort_dir: this._sort.dir || '',
		};
	}

	load_list() {
		const me = this;
		me.wrapper.find('.pl-list-select-all').prop('checked', false);
		if (me.btn_bulk_edit) me.btn_bulk_edit.hide();
		if (me.btn_download_stickers) me.btn_download_stickers.hide();
		if (me.btn_download_pdf) me.btn_download_pdf.hide();
		if (me.page && me.page.clear_indicator) me.page.clear_indicator();

		frappe.call({
			method: 'alpinos.alpinos_development.page.pick_list_entry.pick_list_entry.get_pick_list_entry_list',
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
		const tb = this.wrapper.find('.pl-list-table tbody').empty();
		if (!rows.length) {
			tb.append(
				`<tr><td colspan="15" class="text-muted text-center">${__('No Pick Lists found')}</td></tr>`
			);
			return;
		}
		const PL_WF_COLORS = {
			'Draft': 'red',
			'Picking Pending': 'orange',
			'Picking In Progress': 'blue',
			'Sticker Pending': 'yellow',
			'Submission Pending': 'orange',
			'Ready To Dispatch': 'blue',
			'Dispatched': 'green',
			'Cancelled': 'red',
		};
		const esc = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
		const dash = (v) => (v == null || v === '' ? '—' : esc(v));
		const only_date = (v) => (v ? String(v).substring(0, 10) : '—');
		rows.forEach((d) => {
			let status_color = 'blue';
			if (d.status === 'Draft') status_color = 'red';
			else if (d.status === 'Completed' || d.status === 'Submitted') status_color = 'green';

			const wf = d.custom_workflow_status || '';
			const wfCell = wf
				? `<span class="indicator-pill ${PL_WF_COLORS[wf] || 'gray'}">${esc(wf)}</span>`
				: '—';

			tb.append(`<tr class="pl-list-row" data-name="${esc(d.name)}" style="cursor:pointer;">
				<td style="text-align: center;"><input type="checkbox" class="pl-list-row-select" data-name="${esc(d.name)}"></td>
				<td><strong>${esc(d.name)}</strong></td>
				<td>${d.custom_sales_order_id ? '<button type="button" class="btn btn-xs btn-default pl-so-link" data-so="' + esc(d.custom_sales_order_id) + '" title="' + __('Open Sales Order') + '">' + esc(d.custom_sales_order_id) + '</button>' : '—'}</td>
				<td>${dash(d.custom_customer_name)}</td>
				<td>${dash(d.buyer_id)}</td>
				<td>${dash(d.custom_po_no)}</td>
				<td>${only_date(d.custom_order_date)}</td>
				<td>${only_date(d.custom_dispatch_date)}</td>
				<td>${dash(d.company)}</td>
				<td>${dash(d.custom_transporter)}</td>
				<td>${dash(d.custom_assigned_to)}</td>
				<td style="text-align:right;">${d.custom_total_box == null ? '—' : esc(d.custom_total_box)}</td>
				<td>${wfCell}</td>
				<td>${dash(d.custom_invoice_no)}</td>
				<td><span class="indicator-pill ${status_color}">${esc(d.status)}</span></td>
			</tr>`);
		});
		// spec 9.4: rows whose documents may not be downloaded now (server flag downloads_blocked)
		if (window.alpinos && alpinos.order_requests) alpinos.order_requests.note_download_rows(tb, rows, '.pl-list-row-select');
	}

	update_pager() {
		// Changes(HP) #111: total, page numbers, first / last, go to page
		alpinos.pager.render(this.wrapper.find('.pl-pager'), {
			start: this._last_meta.start,
			page_length: this._last_meta.page_length || this.page_length,
			total: this._last_meta.total,
		}, (new_start) => {
			this.start = new_start;
			this.load_list();
		});
		this.wrapper.find('.pl-sort-th .pl-sort-mark').remove();
		if (this._sort.field) {
			this.wrapper.find(`.pl-sort-th[data-sort="${this._sort.field}"]`)
				.append(`<span class="pl-sort-mark">${this._sort.dir === 'asc' ? '▲' : '▼'}</span>`);
		}
	}


	update_selection() {
		const checked_boxes = this.wrapper.find('.pl-list-row-select:checked');
		const checked_count = checked_boxes.length;
		
		const all_boxes = this.wrapper.find('.pl-list-row-select');
		if (all_boxes.length && checked_count === all_boxes.length) {
			this.wrapper.find('.pl-list-select-all').prop('checked', true);
		} else {
			this.wrapper.find('.pl-list-select-all').prop('checked', false);
		}

		if (checked_count > 0) {
			if (this.btn_bulk_edit) this.btn_bulk_edit.show();
			if (this.btn_download_stickers) this.btn_download_stickers.show();
			if (this.btn_download_pdf) this.btn_download_pdf.show();
			if (this.btn_bulk_submit) this.btn_bulk_submit.show();
			if (this.btn_bulk_dn) this.btn_bulk_dn.show();
			if (this.page && this.page.set_indicator) {
				this.page.set_indicator(__('{0} selected', [checked_count]), 'orange');
			}
		} else {
			if (this.btn_bulk_edit) this.btn_bulk_edit.hide();
			if (this.btn_download_stickers) this.btn_download_stickers.hide();
			if (this.btn_download_pdf) this.btn_download_pdf.hide();
			if (this.btn_bulk_submit) this.btn_bulk_submit.hide();
			if (this.btn_bulk_dn) this.btn_bulk_dn.hide();
			if (this.page && this.page.clear_indicator) this.page.clear_indicator();
		}
		// spec 9.4: a selection of only restricted Pick Lists cannot be downloaded
		if (window.alpinos && alpinos.order_requests) {
			alpinos.order_requests.sync_bulk_downloads(checked_boxes, [this.btn_download_pdf]);
		}
	}

	bulk_edit_fields() {
		const checked_boxes = this.wrapper.find('.pl-list-row-select:checked');
		const pick_lists = [];
		checked_boxes.each((i, el) => {
			pick_lists.push($(el).data('name'));
		});

		if (!pick_lists.length) {
			frappe.msgprint(__('Please select at least one Pick List.'));
			return;
		}

		const me = this;
		let dialog = new frappe.ui.Dialog({
			title: __('Bulk Edit Fields'),
			fields: [
				{
					fieldname: 'field',
					fieldtype: 'Select',
					label: __('Select Field'),
					options: [
						{ value: 'custom_transporter', label: __('Transporter') },
						{ value: 'custom_qc_attended_by', label: __('QC Attended By') },
						{ value: 'custom_dispatch_date', label: __('Dispatch Date') }
					],
					reqd: 1,
					onchange: function() {
						let val = dialog.get_value('field');
						const value_field = {
							custom_transporter: 'transporter_value',
							custom_qc_attended_by: 'qc_value',
							custom_dispatch_date: 'dispatch_value'
						};
						['transporter_value', 'qc_value', 'dispatch_value'].forEach((f) => {
							const active = value_field[val] === f;
							dialog.set_df_property(f, 'hidden', active ? 0 : 1);
							dialog.set_df_property(f, 'reqd', active ? 1 : 0);
						});
					}
				},
				{
					fieldname: 'transporter_value',
					fieldtype: 'Data',
					label: __('New Transporter Value'),
					hidden: 1
				},
				{
					fieldname: 'qc_value',
					fieldtype: 'Link',
					options: 'User',
					label: __('New QC Attended By Value'),
					hidden: 1,
					get_query: function() {
						return {
							filters: {
								enabled: 1,
								user_type: 'System User'
							}
						};
					}
				},
				{
					fieldname: 'dispatch_value',
					fieldtype: 'Date',
					label: __('New Dispatch Date'),
					default: frappe.datetime.get_today(),
					hidden: 1
				}
			],
			primary_action_label: __('Update'),
			primary_action: function(values) {
				let fieldname = values.field;
				let val = fieldname === 'custom_transporter' ? values.transporter_value
					: fieldname === 'custom_dispatch_date' ? values.dispatch_value
					: values.qc_value;
				
				frappe.call({
					method: 'alpinos.pick_list_api.bulk_edit_pick_lists',
					args: {
						pick_lists: pick_lists,
						fieldname: fieldname,
						value: val
					},
					freeze: true,
					freeze_message: __('Updating Pick Lists...'),
					callback: (r) => {
						if (!r.exc) {
							frappe.show_alert({
								message: __('Updated {0} Pick List(s)', [pick_lists.length]),
								indicator: 'green'
							});
							me.wrapper.find('.pl-list-select-all').prop('checked', false);
							me.load_list();
							dialog.hide();
						}
					}
				});
			}
		});

		dialog.fields_dict.field.df.onchange();
		dialog.show();
	}
}

frappe.pages['pick_list_list'].on_page_show = function (wrapper) {
	const p = wrapper.page_instance;
	if (!p) return;
	// instance is cached across navigations: apply SO scope if we arrived via a "PL" button,
	// otherwise a plain re-show just reloads with the current filters
	p._consume_so_route();
	p.start = 0;
	p.load_list();
	// the Raven link /app/pick-list?pending_cancellation=1 opens the Pending Cancellation view
	if (window.alpinos && alpinos.order_requests) alpinos.order_requests.consume_pending_route('Pick List');
};