frappe.pages['delivery_note_entry'] = frappe.pages['delivery_note_entry'] || {};

frappe.pages['delivery_note_entry'].on_page_load = function(wrapper) {
	var page = frappe.ui.make_app_page({
		parent: wrapper,
		title: 'Alpino Delivery Note Entry',
		single_column: true
	});
	wrapper.page_instance = page;

	page.main.html(frappe.render_template('delivery_note_entry'));

	page.main.find('#btn-dn-back').on('click', function() {
		window.history.back();
	});
	page.main.find('#btn-dn-list').on('click', function() {
		frappe.set_route('delivery_note_entry_list');
	});
	page.main.find('#btn-dn-print').on('click', function() {
		if (page.dn_name) {
			frappe.set_route('print', 'Delivery Note', page.dn_name);
		}
	});
	page.main.find('#btn-dn-save').on('click', function() {
		page.save_dn(false);
	});
	// created hidden; apply_mode shows it for submitted DNs with cancel rights.
	// Cancelling reverts the linked Pick List / Sales Order via the workflow engine.
	page.btn_cancel_dn = page.add_inner_button(__('Cancel Delivery Note'), function() {
		frappe.confirm(__('Cancel Delivery Note {0}?', [page.dn_name]), function() {
			frappe.call({
				method: 'alpinos.workflow_engine.cancel_document',
				args: { doctype: 'Delivery Note', name: page.dn_name },
				freeze: true,
				freeze_message: __('Cancelling...'),
				callback: function(r) {
					if (r.exc) return;
					frappe.show_alert({ message: __('Delivery Note cancelled'), indicator: 'red' });
					page.load_data(page.dn_name);
				}
			});
		});
	});
	if (page.btn_cancel_dn) page.btn_cancel_dn.hide();

	// Edit after submission — Transporter & Dispatch Date propagate back to the
	// Pick List even when submitted, and changes are audited.
	// Same audit trail as the Pick List page — Transporter / LR No. / Dispatch Date
	// edits are logged by after_submit_sync and shown here.
	page.btn_change_log = page.add_inner_button(__('Change Log'), function() {
		alpinos_show_change_log('Delivery Note', page.dn_name);
	});
	page.btn_edit_after_submit = page.add_inner_button(__('Edit Transporter / LR / Dispatch'), function() {
		frappe.db.get_value('Delivery Note', page.dn_name,
			['custom_transporter_name', 'custom_lr_gr_no', 'custom_dispatch_date']).then((r) => {
			const cur = (r && r.message) || {};
			// Change & Cancellation Requests: on a controlled Delivery Note only the LR No. is direct
			const locked = page._ocr_locked ? 1 : 0;
			const locked_note = locked ? __('Changed through Raise Request, Change Request.') : '';
			const d = new frappe.ui.Dialog({
				title: __('Edit After Submission'),
				fields: [
					{ fieldtype: 'Data', fieldname: 'custom_transporter_name', label: __('Transporter'), default: cur.custom_transporter_name || '', read_only: locked, description: locked_note },
					{ fieldtype: 'Data', fieldname: 'custom_lr_gr_no', label: __('LR No.'), default: cur.custom_lr_gr_no || '' },
					{ fieldtype: 'Date', fieldname: 'custom_dispatch_date', label: __('Dispatch Date'), default: cur.custom_dispatch_date || '', read_only: locked, description: locked_note },
				],
				primary_action_label: __('Update'),
				primary_action(v) {
					frappe.call({
						method: 'alpinos.after_submit_sync.update_after_submit_fields',
						args: { doctype: 'Delivery Note', name: page.dn_name, values: locked ? { custom_lr_gr_no: v.custom_lr_gr_no } : v },
						freeze: true,
						callback: (res) => {
							if (res.exc) return;
							d.hide();
							frappe.show_alert({ message: __('Updated. Transporter/Dispatch propagated to the Pick List and logged.'), indicator: 'green' }, 6);
							page.load_data(page.dn_name);
						},
					});
				},
			});
			d.show();
		});
	});
	if (page.btn_edit_after_submit) page.btn_edit_after_submit.hide();

	page.main.find('#btn-dn-submit').on('click', function() {
		frappe.confirm(__('Submit this Delivery Note? This cannot be undone.'), function() {
			page.save_dn(true);
		});
	});
	page.main.find('#btn-dn-dispatch-to-add').on('click', function() {
		page.add_dispatch_to_row('');
	});

	page.load_data = function(dn_name) {
		frappe.call({
			method: 'alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry.get_delivery_note_data',
			args: { name: dn_name },
			callback: function(r) {
				if (r.message) {
					page.render_data(r.message);
				} else {
					page.main.html('<h3 class="text-muted text-center" style="margin-top: 50px;">Delivery Note not found.</h3>');
				}
			}
		});
	};

	page.render_data = function(data) {
		page.dn_name = data.name;
		page.docstatus = data.docstatus;
		page.original_item_names = (data.items || []).map(function(i) { return i.name; });

		var $main = page.main;
		$main.find('[data-fieldname="posting_date"]').val(data.posting_date || '');
		$main.find('[data-fieldname="custom_sales_order_id"]').val(data.custom_sales_order_id || '');
		$main.find('[data-fieldname="custom_invoice_no"]').val(data.custom_invoice_no || '');
		$main.find('[data-fieldname="pick_list_name"]').val(data.pick_list_name || '');
		$main.find('[data-fieldname="custom_lr_gr_no"]').val(data.custom_lr_gr_no || '');
		// Changes(HP) #52: a barcode scanner is a keyboard -- it types the number then sends
		// Enter, and some models wrap the payload in control characters. Swallow the Enter so
		// the page does not act on it, and clean what lands in the field. The same cleaning
		// runs on the server, which is what covers the bulk update and the LR Excel.
		(function setup_lr_scanning() {
			const $lr = $main.find('[data-fieldname="custom_lr_gr_no"]');
			if (!$lr.length || $lr.data('scan-ready')) return;
			$lr.data('scan-ready', 1);
			$lr.attr('placeholder', __('Type or scan the LR number'));
			$lr.attr('autocomplete', 'off');
			const clean = (v) =>
				String(v || '')
					// eslint-disable-next-line no-control-regex
					.replace(/[\x00-\x1f\x7f\u200b-\u200f\ufeff]/g, '')
					.replace(/\s+/g, ' ')
					.trim();
			$lr.on('keydown', (e) => {
				if (e.key === 'Enter') {
					e.preventDefault();
					$lr.val(clean($lr.val())).trigger('change');
					$lr.blur();
				}
			});
			$lr.on('paste input', () => {
				setTimeout(() => $lr.val(clean($lr.val())), 0);
			});
		})();
		$main.find('[data-fieldname="custom_dispatch_from"]').val(data.custom_dispatch_from || '');
		// Changes(HP) #64: "Name (Buyer ID)"
		alpinos.buyer_id.fill($main.find('[data-fieldname="custom_dn_so_customer_name"]'), data.custom_dn_so_customer_name || '', data.custom_sales_order_id);
		$main.find('[data-fieldname="custom_transporter_name"]').val(data.custom_transporter_name || '');
		$main.find('[data-fieldname="vehicle_no"]').val(data.vehicle_no || '');
		$main.find('[data-fieldname="custom_dispatch_date"]').val(data.custom_dispatch_date_value || '');
		$main.find('[data-fieldname="created_by"]').val(data.owner_full_name || data.owner || '');
		page.populate_assigned_to_select(data.custom_assigned_to || '');

		$main.find('.total-value[data-fieldname="custom_total_boxes"]').text(data.custom_total_boxes || 0);
		$main.find('.total-value[data-fieldname="custom_dn_order_gross_weight"]').text(data.custom_dn_order_gross_weight || 0);
		$main.find('.total-value[data-fieldname="custom_total_units_dn"]').text(data.custom_total_units_dn || 0);

		var draft = data.docstatus === 0;
		var $tbody = $main.find('#dn-items-body').empty();
		(data.items || []).forEach(function(item, idx) {
			var mfg = item.custom_mfg_date || '';
			var exp = item.custom_expiry_date || '';
			if (mfg && mfg.length > 10) mfg = mfg.substring(0, 10);
			if (exp && exp.length > 10) exp = exp.substring(0, 10);
			var qty_cell = draft
				? `<input type="number" min="0" step="any" class="form-control input-xs dn-item-qty" data-row-name="${frappe.utils.escape_html(item.name || '')}" value="${item.qty || 0}" style="text-align:center; padding:2px 4px; height:28px;">`
				: (item.qty || 0);
			var action_cell = draft
				? `<td class="dn-col-action"><button type="button" class="btn btn-xs btn-danger dn-item-remove" data-row-name="${frappe.utils.escape_html(item.name || '')}" title="Remove">&times;</button></td>`
				: '<td class="dn-col-action" style="display:none;"></td>';
			// Prefer the real Batch master link; fall back to the picker's free-text code.
			var batch_display = item.batch_no || item.custom_batch_code || '';
			// Server makes remark mandatory when qty is reduced below the Pick List qty on submit.
			var remark_cell = draft
				? `<input type="text" class="form-control input-xs dn-item-remark" data-row-name="${frappe.utils.escape_html(item.name || '')}" value="${frappe.utils.escape_html(item.custom_remark || '')}" style="padding:2px 4px; height:28px; min-width:110px;">`
				: frappe.utils.escape_html(item.custom_remark || '');
			$tbody.append(`
				<tr data-row-name="${frappe.utils.escape_html(item.name || '')}">
					<td>${idx + 1}</td>
					<td>${frappe.utils.escape_html(item.item_code || '')}</td>
					<td style="text-align: left;">${frappe.utils.escape_html(item.item_name || '')}</td>
					<td>${qty_cell}</td>
					<td>${item.custom_box || 0}</td>
					<td>${frappe.utils.escape_html(batch_display)}</td>
					<td>${mfg}</td>
					<td>${exp}</td>
					<td>${remark_cell}</td>
					${action_cell}
				</tr>
			`);
		});
		if (!data.items || data.items.length === 0) {
			$tbody.append('<tr><td colspan="10" class="text-muted text-center">No items</td></tr>');
		}

		$main.find('th.dn-col-action').toggle(draft);

		$main.find('.dn-item-remove').off('click').on('click', function() {
			var $btn = $(this);
			frappe.confirm(__('Remove this item from the Delivery Note?'), function() {
				$btn.closest('tr').remove();
			});
		});

		page.render_dispatch_to(data.custom_dispatch_to || []);

		page.apply_mode();
	};
	// Changes(HP) #71: someone who may only read a Delivery Note (a Sales Officer) sees it view-only
	const _render_data_full = page.render_data;
	page.render_data = function(data) {
		const out = _render_data_full.apply(this, arguments);
		alpinos.view_only.apply(page, 'Delivery Note', { keep: ['#btn-dn-print', '#btn-dn-list', '#btn-dn-back'] });
		return out;
	};

	// Change & Cancellation Requests: lock message, open requests, Raise Request, Change Logs.
	const _render_data_view = page.render_data;
	page.render_data = function(data) {
		const out = _render_data_view.apply(this, arguments);
		page.mount_order_requests(data);
		return out;
	};
	page.mount_order_requests = function(data) {
		if (!(window.alpinos && alpinos.order_requests && alpinos.order_requests.mount)) return;
		const name = data && data.name;
		if (!name) {
			alpinos.order_requests.clear(page);
			page._ocr_ctx = null;
			return;
		}
		page._ocr_data = data;
		// the last known context of this Delivery Note applies at once, the fresh one when it arrives
		if (page._ocr_ctx && page._ocr_ctx_name === name) page.apply_request_lock(page._ocr_ctx);
		alpinos.order_requests.protect_masked(page.main);
		alpinos.order_requests.mount(page, 'Delivery Note', name, {
			reload: () => page.load_data(name),
			on_context: (ctx) => {
				if (page.dn_name !== name) return;
				page._ocr_ctx = ctx;
				page._ocr_ctx_name = name;
				page.apply_request_lock(ctx);
			},
			change_mode: page.change_mode(name),
			// spec 9.4: the Delivery Note print / PDF
			download_buttons: () => [page.main.find('#btn-dn-print')],
		});
	};

	// Change Request mode (spec 6.2-6.6): Transporter, Dispatch Date and each product's Quantity
	// become editable and a product can be marked for removal. The linked Pick List follows on
	// approval; the server's preview shows both documents.
	page.change_mode = function(name) {
		return {
			note: () => __('A quantity change or removal is applied to the linked Pick List too. A removed product cannot be restored from a Delivery Note.'),
			enter: () => page.cr_enter(name),
			collect: () => page.cr_collect(),
			leave: () => page.load_data(name),
		};
	};
	page.cr_enter = function(name) {
		const NSo = alpinos.order_requests;
		const data = page._ocr_data;
		if (!data || data.name !== name || page.dn_name !== name) {
			return Promise.reject({ message: __('Open the Delivery Note again and retry.') });
		}
		NSo.cr_edit(page.main.find('[data-fieldname="custom_transporter_name"]'),
			{ f: 'custom_transporter_name', type: 'Data', cur: data.custom_transporter_name || '' });
		NSo.cr_edit(page.main.find('[data-fieldname="custom_dispatch_date"]'),
			{ f: 'custom_dispatch_date', type: 'Date', cur: data.custom_dispatch_date_value || '' });
		const by_name = {};
		(data.items || []).forEach((it) => { by_name[it.name] = it; });
		page.main.find('th.dn-col-action').show();
		page.main.find('#dn-items-body tr[data-row-name]').each(function() {
			const tr = $(this);
			const it = by_name[tr.attr('data-row-name')];
			if (!it) return;
			const $qty = tr.find('.dn-item-qty');
			if ($qty.length) NSo.cr_edit($qty, { f: 'qty', type: 'Float', cur: flt(it.qty), row: it.name });
			else tr.children('td').eq(3).html(NSo.cr_input({ f: 'qty', type: 'Float', cur: it.qty, row: it.name, width: 80 }));
			tr.find('td.dn-col-action').show().addClass('ocr-cr-keep')
				.append(`<button type="button" class="btn btn-xs btn-default ocr-cr-btn ocr-cr-remove">${__('Remove')}</button>`);
		});
		page.main.find('#dn-items-body').off('.ocrcr').on('click.ocrcr', '.ocr-cr-remove', function() {
			const tr = $(this).closest('tr');
			const on = !tr.hasClass('ocr-cr-removed');
			tr.toggleClass('ocr-cr-removed', on);
			tr.find('.ocr-cr-in').prop('disabled', on);
			$(this).text(on ? __('Undo Remove') : __('Remove'));
		});
		return Promise.resolve();
	};
	page.cr_collect = function() {
		const c = alpinos.order_requests.cr_collect(page.main);
		const header = {};
		['custom_transporter_name', 'custom_dispatch_date'].forEach((f) => {
			if (f in c.header) header[f] = c.header[f];
		});
		const items = [];
		page.main.find('#dn-items-body tr[data-row-name]').each(function() {
			const tr = $(this);
			const name = tr.attr('data-row-name');
			if (tr.hasClass('ocr-cr-removed')) {
				items.push({ name, remove: 1 });
				return;
			}
			const ch = c.rows[name];
			if (ch && 'qty' in ch) items.push({ name, qty: ch.qty });
		});
		return { header, items };
	};
	// A controlled Delivery Note is changed or cancelled only through a request. The LR No. stays
	// directly editable except while an approved cancellation awaits execution (spec 6.3, 9.3).
	page.apply_request_lock = function(ctx) {
		page._ocr_locked = !!(ctx && ctx.stage && ctx.stage !== 'Existing Workflow');
		page._ocr_lr_blocked = !!(ctx && ctx.stage === 'Cancellation Awaiting Execution');
		if (!page._ocr_locked) return;
		const msg = __('This order is locked because the Accounts Format Report has been downloaded. Kindly raise a Change or Cancellation Request.');
		if (page.btn_cancel_dn) page.btn_cancel_dn.hide();
		if (page.btn_edit_after_submit && page._ocr_lr_blocked) page.btn_edit_after_submit.hide();
		['custom_transporter_name', 'custom_dispatch_date'].forEach((fn) => {
			page.main.find(`[data-fieldname="${fn}"]`).prop('readonly', true).attr('title', msg);
		});
		if (page._ocr_lr_blocked) page.main.find('[data-fieldname="custom_lr_gr_no"]').prop('readonly', true);
		page.main.find('.dn-item-qty').prop('readonly', true).attr('title', msg);
		page.main.find('.dn-item-remove').hide();
	};

	page.render_dispatch_to = function(rows) {
		var $wrap = page.main.find('#dn-dispatch-to-rows').empty();
		if (!rows.length) {
			$wrap.append('<div class="text-muted" style="font-size:12px; margin-bottom:8px;">No Dispatch To address yet — click "+ Add row" to add one.</div>');
		}
		rows.forEach(function(r) {
			page.add_dispatch_to_row(r.dispatch_to_address || '');
		});
	};

	page.add_dispatch_to_row = function(text) {
		var draft = page.docstatus === 0;
		var $wrap = page.main.find('#dn-dispatch-to-rows');
		// drop the empty-state hint if present
		$wrap.find('.text-muted').remove();
		var $row = $(`
			<div class="dn-dispatch-to-row" style="display:flex; gap:6px; margin-bottom:6px; align-items:flex-start;">
				<textarea class="form-control dn-dispatch-to-input" rows="2" style="flex:1; resize:vertical;"></textarea>
				<button type="button" class="btn btn-xs btn-danger dn-dispatch-to-remove" title="Remove" style="display:${draft ? '' : 'none'};">&times;</button>
			</div>
		`);
		$row.find('textarea').val(text || '').prop('readonly', !draft);
		$row.find('.dn-dispatch-to-remove').on('click', function() {
			$row.remove();
			if (!$wrap.find('.dn-dispatch-to-row').length) {
				$wrap.append('<div class="text-muted" style="font-size:12px; margin-bottom:8px;">No Dispatch To address yet — click "+ Add row" to add one.</div>');
			}
		});
		$wrap.append($row);
	};

	page.apply_mode = function() {
		var $main = page.main;
		var draft = page.docstatus === 0;
		var submitted = page.docstatus === 1;
		var cancelled = page.docstatus === 2;

		// Transporter is seeded from the Pick List on DN create but stays editable in
		// Draft; a change propagates back and is logged on both docs. vehicle_no
		// (Picklist PO No.) stays read-only, synced from the Pick List.
		// Changes(HP) #43: Dispatch Date is editable in Draft too; after submit it is changed
		// through Edit Transporter / LR / Dispatch.
		var editable_fields = [
			'custom_lr_gr_no',
			'custom_dispatch_from',
			'custom_transporter_name',
			'custom_dispatch_date',
		];
		editable_fields.forEach(function(fn) {
			var $el = $main.find('[data-fieldname="' + fn + '"]');
			if (draft) {
				$el.prop('readonly', false).prop('disabled', false);
			} else {
				$el.prop('readonly', true);
				if ($el.is('select') || $el.is('textarea')) {
					$el.prop('disabled', true);
				}
			}
		});

		$main.find('#btn-dn-save').toggle(draft);
		$main.find('#btn-dn-submit').toggle(draft);
		$main.find('#btn-dn-print').toggle(submitted);
		// Cancel: submitted docs only, with cancel rights (server re-checks the permission).
		if (page.btn_cancel_dn) {
			var can_cancel_dn = frappe.model.can_cancel && frappe.model.can_cancel('Delivery Note');
			if (submitted && can_cancel_dn) page.btn_cancel_dn.show();
			else page.btn_cancel_dn.hide();
		}
		if (page.btn_edit_after_submit) {
			if (submitted) page.btn_edit_after_submit.show();
			else page.btn_edit_after_submit.hide();
		}
		$main.find('#btn-dn-dispatch-to-add').toggle(draft);
		$main.find('.dn-dispatch-to-input').prop('readonly', !draft);
		$main.find('.dn-dispatch-to-remove').toggle(draft);

		// Quantity is editable only for authorized roles.
		var _roles = frappe.user_roles || [];
		var _AUTHORIZED_QTY_ROLES = ['Warehouse Admin', 'Warehouse Manager', 'System Manager', 'PL Manager'];
		var _canEditQty = _roles.some(function (r) {
			return _AUTHORIZED_QTY_ROLES.indexOf(r) !== -1;
		});
		if (draft && !_canEditQty) {
			$main.find('.dn-item-qty').prop('readonly', true);
		}

		// DN Users can only enter the LR/AWB and submit — no Dispatch From/To or assignment edits.
		var _isDNUser = _roles.indexOf('DN User') !== -1 && !_canEditQty;
		if (_isDNUser) {
			$main.find('.dn-item-remove').hide();
			$main.find('.dn-dispatch-to-input').prop('readonly', true);
			$main.find('#btn-dn-dispatch-to-add').hide();
			$main.find('.dn-dispatch-to-remove').hide();
			$main.find('[data-fieldname="custom_dispatch_from"]').prop('readonly', true);
			$main.find('[data-fieldname="custom_assigned_to"]').prop('disabled', true);
		}

		// Colors come from the page <style> classes (theme-aware via Frappe vars), not
		// inline hexes, so dark mode works.
		var $banner = $main.find('#dn-status-banner');
		$banner.removeClass('dn-banner-submitted dn-banner-cancelled');
		if (submitted) {
			$banner.addClass('dn-banner-submitted').text('Submitted — read only').show();
		} else if (cancelled) {
			$banner.addClass('dn-banner-cancelled').text('Cancelled').show();
		} else {
			$banner.hide();
		}
	};

	page.collect_header = function() {
		// vehicle_no is synced from the Pick List and read-only; Transporter IS
		// editable in Draft, so it's collected here and saved back.
		var $main = page.main;
		return {
			custom_lr_gr_no: ($main.find('[data-fieldname="custom_lr_gr_no"]').val() || '').trim() || null,
			custom_dispatch_from: ($main.find('[data-fieldname="custom_dispatch_from"]').val() || '').trim() || null,
			custom_assigned_to: $main.find('[data-fieldname="custom_assigned_to"]').val() || null,
			custom_transporter_name: ($main.find('[data-fieldname="custom_transporter_name"]').val() || '').trim() || null,
			custom_dispatch_date: $main.find('[data-fieldname="custom_dispatch_date"]').val() || null,
		};
	};

	// Auto-saves on change so the value sticks even when the DN is submitted
	// (custom field is allow_on_submit=1).
	page.populate_assigned_to_select = function(current_value) {
		var $select = page.main.find('[data-fieldname="custom_assigned_to"]');
		if ($select.data('alpinos-populated')) {
			$select.val(current_value || '');
			return;
		}
		frappe.call({
			// DN User / DN Manager holders only; current assignee is kept even
			// without a matching role so legacy values still display.
			method: 'alpinos.workflow_role_access.get_dn_assignable_users',
			args: {
				include_users: [current_value].filter(Boolean)
			},
			callback: function(r) {
				if (!r.message) return;
				$select.empty().append('<option value=""></option>');
				r.message.forEach(function(u) {
					$select.append('<option value="' + frappe.utils.escape_html(u) + '">' + frappe.utils.escape_html(u) + '</option>');
				});
				$select.val(current_value || '');
				$select.data('alpinos-populated', true);
				$select.off('change.alpinosAssign').on('change.alpinosAssign', function() {
					if (!page.dn_name) return;
					var val = $(this).val() || '';
					frappe.call({
						method: 'alpinos.delivery_note_api.update_delivery_note_assignment',
						args: { delivery_note: page.dn_name, assigned_to: val },
						callback: function() {
							frappe.show_alert({ message: __('Assigned To updated'), indicator: 'green' }, 3);
						}
					});
				});
			}
		});
	};

	page.collect_items = function() {
		var rows = [];
		page.main.find('#dn-items-body tr[data-row-name]').each(function() {
			var $tr = $(this);
			var name = $tr.attr('data-row-name');
			if (!name) return;
			var $qty = $tr.find('.dn-item-qty');
			var $remark = $tr.find('.dn-item-remark');
			rows.push({
				name: name,
				qty: $qty.length ? $qty.val() : undefined,
				custom_remark: $remark.length ? $remark.val() : undefined,
			});
		});
		// removed rows: diff against original
		var visible = new Set(rows.map(function(r) { return r.name; }));
		(page.original_item_names || []).forEach(function(n) {
			if (!visible.has(n)) rows.push({ name: n, delete: true });
		});
		return rows;
	};

	page.collect_dispatch_to = function() {
		var rows = [];
		page.main.find('.dn-dispatch-to-input').each(function() {
			var text = ($(this).val() || '').trim();
			if (text) rows.push({ dispatch_to_address: text });
		});
		return rows;
	};

	page.validate_before_submit = function(header, dispatch_to) {
		// vehicle_no and custom_transporter_name are server-synced from Pick List and
		// not collected client-side; server validate still enforces them.
		var missing = [];
		if (!header.custom_dispatch_from) missing.push('Dispatch From');
		if (!header.custom_lr_gr_no) missing.push('LR No.');
		if (!dispatch_to || !dispatch_to.length) missing.push('At least one Dispatch To row');
		page.main.find('.dn-item-qty').each(function() {
			var v = parseFloat($(this).val());
			if (!v || v <= 0) {
				missing.push('Quantity in row ' + ($(this).closest('tr').index() + 1));
			}
		});
		return missing;
	};

	page.save_dn = function(do_submit) {
		if (!page.dn_name) return;
		var header = page.collect_header();
		var items = page.collect_items();
		var dispatch_to = page.collect_dispatch_to();
		if (do_submit) {
			var missing = page.validate_before_submit(header, dispatch_to);
			if (missing.length) {
				frappe.msgprint({
					title: __('Required fields missing'),
					message: missing.map(function(m) { return '• ' + m; }).join('<br>'),
					indicator: 'red',
				});
				return;
			}
		}
		var method = do_submit
			? 'alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry.submit_delivery_note'
			: 'alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry.save_delivery_note_data';
		frappe.call({
			method: method,
			args: {
				name: page.dn_name,
				header: JSON.stringify(header),
				items: JSON.stringify(items),
				dispatch_to: JSON.stringify(dispatch_to),
			},
			freeze: true,
			freeze_message: do_submit ? __('Submitting...') : __('Saving...'),
			callback: function(r) {
				if (r.exc) return;
				frappe.show_alert({
					message: do_submit ? __('Delivery Note submitted') : __('Saved'),
					indicator: 'green'
				});
				page.load_data(page.dn_name);
			}
		});
	};
};

frappe.pages['delivery_note_entry'].on_page_show = function(wrapper) {
	if (!wrapper.page_instance) return;
	var dn_name = frappe.get_route()[1];
	if (!dn_name) {
		wrapper.page_instance.main.html('<h3 class="text-muted text-center" style="margin-top: 50px;">No Delivery Note specified.</h3>');
		return;
	}
	wrapper.page_instance.set_title('Alpino Delivery Note - ' + dn_name);
	wrapper.page_instance.load_data(dn_name);
};
