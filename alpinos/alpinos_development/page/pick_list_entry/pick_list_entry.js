frappe.pages['pick_list_entry'] = frappe.pages['pick_list_entry'] || {};

frappe.pages['pick_list_entry'].on_page_load = function(wrapper) {
	var page = frappe.ui.make_app_page({
		parent: wrapper,
		title: 'Alpino Pick List Entry',
		single_column: true
	});
	wrapper.page_instance = page;

	page.set_primary_action('Submit', () => {
		page.save_pick_list();
	});

	// only for submitted Pick Lists AND users whose role grants cancel (server enforces it too)
	page.btn_cancel_pl = page.add_inner_button(__('Cancel Pick List'), function() {
		frappe.confirm(__('Cancel Pick List {0}?', [page.pick_list_name]), function() {
			frappe.call({
				method: 'alpinos.workflow_engine.cancel_document',
				args: { doctype: 'Pick List', name: page.pick_list_name },
				freeze: true,
				freeze_message: __('Cancelling...'),
				callback: function(r) {
					if (r.exc) return;
					frappe.show_alert({ message: __('Pick List cancelled'), indicator: 'red' });
					page.load_data();
				}
			});
		});
	});
	if (page.btn_cancel_pl) page.btn_cancel_pl.hide();

	// edits after submission propagate to the linked Delivery Note(s) and are audited
	// (Field Change Log), and the Change Log button shows that trail here.
	page.btn_change_log = page.add_inner_button(__('Change Log'), function() {
		alpinos_show_change_log('Pick List', page.pick_list_name);
	});
	page.btn_edit_after_submit = page.add_inner_button(__('Edit Transporter / Dispatch'), function() {
		const d = new frappe.ui.Dialog({
			title: __('Edit After Submission'),
			fields: [
				{ fieldtype: 'Data', fieldname: 'custom_transporter', label: __('Transporter'),
				  default: page.main.find('[data-fieldname="custom_transporter"]').val() || '' },
				{ fieldtype: 'Date', fieldname: 'custom_dispatch_date', label: __('Dispatch Date'),
				  default: page.main.find('[data-fieldname="custom_dispatch_date"]').val() || '' },
			],
			primary_action_label: __('Update'),
			primary_action(v) {
				frappe.call({
					method: 'alpinos.after_submit_sync.update_after_submit_fields',
					args: { doctype: 'Pick List', name: page.pick_list_name, values: v },
					freeze: true,
					callback: (r) => {
						if (r.exc) return;
						d.hide();
						frappe.show_alert({ message: __('Updated. Changes propagated to the Delivery Note and logged.'), indicator: 'green' }, 6);
						page.load_data();
					},
				});
			},
		});
		d.show();
	});
	if (page.btn_edit_after_submit) page.btn_edit_after_submit.hide();

	try {
		let html = frappe.render_template("pick_list_entry", {});
		if (!html) {
			page.main.html("<h3>Error: Template 'pick_list_entry' could not be rendered.</h3>");
		} else {
			page.main.html(html);

			page.main.find('#btn-go-to-list').on('click', function() {
				frappe.set_route('pick_list_list');
			});

			page.main.find('#btn-print-packing').on('click', function() {
				if (!page.pick_list_name || page.pick_list_name === 'New Pick List') {
					frappe.msgprint(__('Save the Pick List first, then download the PDF.'));
					return;
				}
				// same wkhtmltopdf endpoint the Sales Order uses
				const url =
					'/api/method/frappe.utils.print_format.download_pdf?' +
					'doctype=' + encodeURIComponent('Pick List') +
					'&name=' + encodeURIComponent(page.pick_list_name) +
					'&format=' + encodeURIComponent('Pick List Packing Sheet') +
					'&no_letterhead=0';
				const w = window.open(frappe.urllib.get_full_url(url));
				if (!w) frappe.msgprint(__('Please allow pop-ups to download the PDF.'));
			});

			page.main.find('#btn-save-draft').on('click', function() {
				page.save_pick_list_as_draft();
			});

			page.main.find('#btn-save-draft-update').on('click', function() {
				page.save_pick_list_keep_draft();
			});

			page.main.find('#btn-start-picking').on('click', function() {
				if (!page.pick_list_name || page.pick_list_name === 'New Pick List') {
					frappe.msgprint(__('Save the Pick List first, then start picking.'));
					return;
				}
				frappe.call({
					method: 'alpinos.workflow_engine.start_picking',
					args: { pick_list: page.pick_list_name },
					freeze: true,
					freeze_message: __('Starting picking...'),
					callback: function(r) {
						if (r.exc) return;
						frappe.show_alert({ message: __('Picking started'), indicator: 'blue' });
						page.load_data();
					}
				});
			});

			page.main.find('#btn-stop-picking').on('click', function() {
				if (!page.pick_list_name || page.pick_list_name === 'New Pick List') return;
				frappe.call({
					method: 'alpinos.workflow_engine.stop_picking',
					args: { pick_list: page.pick_list_name },
					freeze: true,
					freeze_message: __('Stopping picking...'),
					callback: function(r) {
						if (r.exc) return;
						frappe.show_alert({ message: __('Picking stopped — ready for submission'), indicator: 'blue' });
						page.load_data();
					}
				});
			});

			page.main.find('#btn-generate-sticker').on('click', function() {
				if (!page.pick_list_name || page.pick_list_name === 'New Pick List') {
					frappe.msgprint(__('Save the Pick List first, then generate stickers.'));
					return;
				}
				const open_stickers = (paper) => {
					const url = '/api/method/alpinos.pick_list_api.generate_pick_list_stickers'
						+ '?pick_list=' + encodeURIComponent(page.pick_list_name)
						+ '&paper=' + encodeURIComponent(paper);
					window.open(url, '_blank');
				};
				const d = new frappe.ui.Dialog({
					title: __('Generate Stickers'),
					fields: [{
						fieldtype: 'HTML',
						options: `<p class="text-muted" style="margin-bottom:0;">${__(
							'Each sticker is 100 &times; 75 mm. Pick the paper you are printing on — the box comes out the same size on both.'
						)}</p>`,
					}],
					primary_action_label: __('Label Printer (100 × 75)'),
					primary_action() { d.hide(); open_stickers('label'); },
					secondary_action_label: __('A4 Sheet'),
					secondary_action() { d.hide(); open_stickers('a4'); },
				});
				d.show();
			});

			page.main.find('#btn-create-delivery-note').on('click', function() {
				if (page.existing_delivery_note) {
					frappe.set_route('delivery_note_entry', page.existing_delivery_note);
					return;
				}
				frappe.call({
					method: 'alpinos.pick_list_api.create_delivery_note_from_pick_list',
					args: {
						pick_list_name: page.pick_list_name
					},
					freeze: true,
					freeze_message: __("Creating Delivery Note..."),
					callback: function(r) {
						if (!r.exc && r.message) {
							frappe.show_alert({message: __("Delivery Note {0} created successfully", [r.message]), indicator: "green"});
							frappe.set_route('delivery_note_entry', r.message);
						}
					}
				});
			});
		}
	} catch (e) {
		page.main.html("<h3>Error rendering template: " + e.message + "</h3>");
	}

	page.load_data = function() {
		// removals kept on the page belong to the table drawn before; every load draws the table
		// again from the server, and a saved Pick List already holds its removed rows (a stale
		// list showed them twice as "Pending save" after the first submit)
		page._pending_removals = [];
		if (page.pick_list_name === 'New Pick List') {
			// route_options is wiped on reload — fall back to a sessionStorage cache keyed by the page route
			let so_name = (frappe.route_options && frappe.route_options.so_name) || null;
			const cache_key = 'alpinos_pick_list_entry_so_name';
			const rem_key = 'alpinos_pick_list_entry_remaining_only';
			// "Create PL for Remaining Qty" flag — pre-fills outstanding qty only
			let remaining_only = (frappe.route_options && frappe.route_options.remaining_only) ? 1 : 0;
			if (so_name) {
				try { sessionStorage.setItem(cache_key, so_name); sessionStorage.setItem(rem_key, String(remaining_only)); } catch (e) {}
			} else {
				try {
					so_name = sessionStorage.getItem(cache_key);
					remaining_only = cint(sessionStorage.getItem(rem_key));
				} catch (e) {}
			}
			if (!so_name) {
				page.main.html('<h3>Missing Sales Order context for New Pick List.</h3><p>Open a Sales Order and click the "Create Pick List" button to start a new Pick List Entry.</p>');
				return;
			}
			page.so_name = so_name;
			// so create/draft rebuild the mapping the same way (custom_ordered_qty snapshots the remaining qty, not full)
			page.remaining_only = remaining_only ? 1 : 0;
			frappe.call({
				method: 'alpinos.sales_order_api.get_pick_list_mapping_data',
				args: { sales_order: so_name, remaining_only: remaining_only },
				callback: function(r) {
					if (r.message) {
						page.render_data(r.message);
					}
				}
			});
		} else {
			frappe.call({
				method: 'alpinos.alpinos_development.page.pick_list_entry.pick_list_entry.get_pick_list_data',
				args: { name: page.pick_list_name },
				callback: function(r) {
					if (r.message) {
						page.render_data(r.message);
					}
				}
			});
		}
	};
	
	page.render_data = function(data) {
		page.existing_delivery_note = data.existing_delivery_note || null;
		const $dnBtn = page.main.find('#btn-create-delivery-note');
		const $draftBtn = page.main.find('#btn-save-draft');
		const $saveDraftUpdate = page.main.find('#btn-save-draft-update');
		const $stickerBtn = page.main.find('#btn-generate-sticker');
		const $startPicking = page.main.find('#btn-start-picking');
		const $stopPicking = page.main.find('#btn-stop-picking');
		const wfs = data.custom_workflow_status || '';
		// picking is "active" once started, until the picker stops (Submission Pending)
		const pickingActive = wfs === 'Picking In Progress' || wfs === 'Sticker Pending';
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
		if (wfs && page.set_indicator) {
			page.set_indicator(wfs, PL_WF_COLORS[wfs] || 'gray');
		} else if (page.clear_indicator) {
			page.clear_indicator();
		}
		// needs a persisted PL — show on saved drafts + submitted, hide on new
		if (page.pick_list_name && page.pick_list_name !== 'New Pick List') {
			$stickerBtn.show();
		} else {
			$stickerBtn.hide();
		}
		const isSavedDraft =
			data.docstatus === 0 && page.pick_list_name && page.pick_list_name !== 'New Pick List';
		if (isSavedDraft && !cint(data.custom_picking_started)) {
			$startPicking.show();
		} else {
			$startPicking.hide();
		}
		// appears once picking reaches the sticker-generation point
		if (isSavedDraft && wfs === 'Sticker Pending') {
			$stopPicking.show();
		} else {
			$stopPicking.hide();
		}
		if (page.btn_cancel_pl) {
			const can_cancel = frappe.model.can_cancel && frappe.model.can_cancel('Pick List');
			if (data.docstatus === 1 && can_cancel) page.btn_cancel_pl.show();
			else page.btn_cancel_pl.hide();
		}
		if (page.btn_edit_after_submit) {
			if (data.docstatus === 1) page.btn_edit_after_submit.show();
			else page.btn_edit_after_submit.hide();
		}
		if (data.docstatus === 1) {
			page.clear_primary_action();
			$draftBtn.hide();
			$saveDraftUpdate.hide();
			if (page.existing_delivery_note) {
				$dnBtn.text('View Delivery Note').show();
			} else {
				$dnBtn.text('Create Delivery Note').show();
			}
		} else if (cint(data.docstatus) === 2) {
			// cancelled: history only (Change & Cancellation spec 9.9)
			page.clear_primary_action();
			$draftBtn.hide();
			$saveDraftUpdate.hide();
			$dnBtn.hide();
		} else {
			$dnBtn.hide();
			// during picking (Start Picking done, Stop Picking not yet) Submit is hidden until Submission Pending
			if (pickingActive) {
				page.clear_primary_action();
			} else {
				// re-set Submit — it's cleared when navigating to a submitted PL, and on_page_load only fires once per page instance
				page.set_primary_action('Submit', () => { page.save_pick_list(); });
			}
			// new PL -> "Save as Draft" (creates the doc); saved draft -> "Save" (updates without submitting)
			if (page.pick_list_name === 'New Pick List') {
				$draftBtn.show();
				$saveDraftUpdate.hide();
			} else {
				$draftBtn.hide();
				$saveDraftUpdate.show();
			}
		}

		page.main.find('[data-fieldname="custom_actual_box"]').val(data.custom_actual_box);
		page.main.find('[data-fieldname="custom_sample_box"]').val(data.custom_sample_box);
		page.main.find('[data-fieldname="custom_sample_weight"]').val(data.custom_sample_weight);
		page.main.find('[data-fieldname="custom_total_box"]').val(data.custom_total_box);
		page.main.find('[data-fieldname="custom_gross_weight"]').val(data.custom_gross_weight);
		page.main.find('[data-fieldname="custom_total_unit"]').val(data.custom_total_unit);
		page.main.find('[data-fieldname="custom_po_no"]').val(data.custom_po_no);
		page.main.find('[data-fieldname="custom_transporter"]').val(data.custom_transporter);
		page.main.find('[data-fieldname="custom_gate"]').val(data.custom_gate || '');
		page.main.find('[data-fieldname="created_by"]').val(data.owner_full_name || data.owner || frappe.session.user_fullname || frappe.session.user);
		// Changes(HP) #64: "Name (Buyer ID)"
		alpinos.buyer_id.fill(page.main.find('[data-fieldname="custom_customer_name"]'), data.custom_customer_name, data.custom_sales_order_id);
		page.main.find('[data-fieldname="custom_party_code"]').val(data.custom_party_code);
		page.main.find('[data-fieldname="custom_order_date"]').val(data.custom_order_date);
		page.main.find('[data-fieldname="custom_sales_order_id"]').val(data.custom_sales_order_id);
		page.main.find('[data-fieldname="custom_assigned_to"]').val(data.custom_assigned_to || '');
		let dispatch_date_val = data.custom_dispatch_date || '';
		if (dispatch_date_val) {
			page.main.find('[data-fieldname="custom_dispatch_date"]').val(dispatch_date_val);
		} else {
			frappe.call({
				method: 'alpinos.dispatch_date_utils.get_default_dispatch_date',
				callback: function(r) {
					if (r.message) {
						page.main.find('[data-fieldname="custom_dispatch_date"]').val(r.message.date);
					}
				}
			});
		}

		// edit-permission gating
		const _roles = frappe.user_roles || [];
		const _isPLUser = _roles.includes('PL User') &&
			!_roles.some((r) => ['Warehouse Admin', 'Warehouse Manager', 'System Manager', 'DN Manager'].includes(r));
		const pickingStarted = cint(data.custom_picking_started);
		const isSubmitted = cint(data.docstatus) > 0; // submitted or cancelled: not editable
		// editable only when not submitted AND (not a PL User, or the PL User has clicked Start Picking)
		const itemsLocked = isSubmitted || (_isPLUser && !pickingStarted);

		const lockHeader = isSubmitted || _isPLUser;
		['custom_po_no', 'custom_transporter', 'custom_gate'].forEach((fn) => {
			page.main.find(`[data-fieldname="${fn}"]`).prop('readonly', lockHeader);
		});
		// set both ways: the page is reused, so a Draft opened after this one must be open again
		['custom_actual_box', 'custom_sample_box', 'custom_dispatch_date'].forEach((fn) => {
			page.main.find(`[data-fieldname="${fn}"]`).prop('readonly', isSubmitted);
		});
		page.main.find('[data-fieldname="custom_assigned_to"]').prop('disabled', isSubmitted);
		page.main.find('[data-fieldname="custom_qc_attended_by"]').prop('disabled', isSubmitted);

		let container = page.main.find('#tables-container');
		container.empty();

		// Changes(HP) #55: the FSN rides under the SKU, but only for Flipkart -- every other
		// customer type would just be reading a number that means nothing to them.
		const this_is_flipkart = cint(data.is_flipkart);

		let groups = {
			"Items": [],
			"Scheme Table": [],
			"Marketing Freebies": [],
			"Additional Units": []
		};
		
		(data.locations || []).forEach(row => {
			let src = row.custom_source_table || "Items";
			if (!groups[src]) groups[src] = [];
			groups[src].push(row);
		});
		
		const create_table = (title, rows) => {
			if (!rows || rows.length === 0) return;
			
			let html = `
				<div class="table-section-title">${title}</div>
				<div class="sku-table-wrapper alp-scroll alp-scroll--wide">
				<table class="sku-table" data-table-name="${title}">
					<thead>
						<tr>
							<th>SR.</th>
							<th class="col-sku">SKU</th>
							<th>SKU NO</th>
							<th class="col-qty">ORDERED QTY</th>
							<th class="col-qty">PICKED QTY</th>
							<th class="col-box">BOX</th>
							<th>BATCH CODE</th>
							<th title="Batch / MRP the stock is taken from">BATCH / MRP</th>
							<th>MFG</th>
							<th>EXP</th>
							<th>REMARK</th>
							<th>ACTIONS</th>
						</tr>
					</thead>
					<tbody>
			`;
			
			rows.forEach((row, idx) => {
			let src = row.custom_source_table || "Items";
			
			let batch_readonly = itemsLocked ? 'readonly' : '';
			let input_disabled = itemsLocked ? 'disabled' : '';
			// non-batch-tracked items carry the code as free text (custom_batch_code) instead of a Batch master link
			let batch_lock = itemsLocked ? 'readonly tabindex="-1"' : '';

			// exploded bundle component: tinted and tagged with its combo SKU; a component can be partially picked
			let is_bundle_comp = !!row.custom_bundle_parent;

			let box_val = "";
			if (title === "Items") {
				box_val = (row.custom_box !== undefined && row.custom_box !== null) ? flt(row.custom_box, 2) : 0;
			} else {
				box_val = (row.custom_box !== undefined && row.custom_box !== null && flt(row.custom_box) !== 0) ? flt(row.custom_box, 2) : "";
			}
			// box is editable in decimals across every table, locked only when items are locked
			let box_readonly = !itemsLocked ? '' : 'readonly tabindex="-1"';

			let row_html = `
				<tr data-name="${row.name}" data-mrp-batch="${frappe.utils.escape_html(row.mrp_batch || '')}" data-order-mrp="${flt(row.order_mrp)}" data-warehouse="${frappe.utils.escape_html(row.warehouse || '')}" data-so-item="${frappe.utils.escape_html(row.sales_order_item || '')}" data-conversion-factor="${row.custom_conversion_factor || 1}" data-weight-per-box="${row.custom_weight_per_box || 0}" data-shelf-life="${row.shelf_life_in_days || 0}"${is_bundle_comp ? ' style="background:rgba(124,58,237,0.08);"' : ''}>
					<td>${idx + 1}</td>
					<td class="col-sku" data-item-code="${row.item_code}">${row.item_code}${is_bundle_comp ? `<div style="font-size:11px;color:#8b5cf6;">&#8627; ${frappe.utils.escape_html(row.custom_bundle_parent)}</div>` : ''}${this_is_flipkart && row.custom_fsn_no ? `<div class="sku-fsn">(FSN - ${frappe.utils.escape_html(row.custom_fsn_no)})</div>` : ''}${!is_bundle_comp && flt(row.order_mrp) > 0 ? `<div class="sku-order-mrp" style="font-size:11px;font-weight:600;">${__('MRP')}: ${format_currency(row.order_mrp)}</div>` : ''}</td>
					<td>${row.custom_sku_no || '-'}</td>
					<td class="ordered-qty-cell">${row.custom_ordered_qty !== undefined && row.custom_ordered_qty !== null ? row.custom_ordered_qty : (row.qty || 0)}</td>
					<td><input type="number" class="form-control input-sm qty-input" value="${row.qty !== undefined && row.qty !== null ? row.qty : ''}" min="0" ${input_disabled}/></td>
					<td><input type="number" class="form-control input-sm box-input" value="${box_val}" step="0.01" min="0" ${input_disabled} ${box_readonly}/></td>
					<td>
						<input type="text" class="form-control input-sm batch-input" list="batch-list" value="${row.custom_batch_code || row.batch_no || ''}" ${batch_lock}>
					</td>
					<td class="lot-cell" data-lot-title="${frappe.utils.escape_html(row.lot_title || '')}" data-lot-mrp="${flt(row.lot_mrp)}" data-lot-batch="${frappe.utils.escape_html(row.lot_batch || '')}"${itemsLocked ? ' data-locked="1"' : ''}></td>
					<td><input type="date" class="form-control input-sm mfg-input" value="${row.custom_mfg_date || ''}" min="2000-01-01" max="9999-12-31" ${batch_lock}></td>
					<td><input type="date" class="form-control input-sm exp-input" value="${row.custom_expiry_date || ''}" min="2000-01-01" max="9999-12-31" ${batch_lock}></td>
					<td><input type="text" class="form-control input-sm remark-input" value="${row.custom_remark || ''}" ${batch_readonly}></td>
					<td class="row-actions-cell">
						${!cint(data.docstatus) ? `
							<button type="button" class="alpinos-row-icon-btn row-split-btn" aria-label="Split row" title="Split this row across multiple batches">
								<i class="fa fa-code-fork"></i>
							</button>
							<button type="button" class="alpinos-row-icon-btn alpinos-row-icon-danger row-remove-btn" aria-label="Remove row" title="Remove this row (audit reason required)">
								<i class="fa fa-trash"></i>
							</button>
						` : ''}
					</td>
				</tr>
			`;
			html += row_html;
		});	
			html += `</tbody></table></div>`;
			container.append(html);
		};
		
		create_table("Items", groups["Items"]);
		create_table("Marketing Freebies", groups["Marketing Freebies"]);
		create_table("Scheme Table", groups["Scheme Table"]);
		create_table("Additional Units", groups["Additional Units"]);
		container.find('.sku-table tbody tr').each(function () { page.paint_lot($(this)); });

		// one row per component, each combo shaded distinctly; read-only reference showing how
		// the exploded component qtys above pack back into combos (shades work in both themes)
		const COMBO_SHADES = [
			'rgba(59,130,246,0.10)',
			'rgba(249,115,22,0.10)',
			'rgba(34,197,94,0.10)',
			'rgba(236,72,153,0.10)',
			'rgba(100,116,139,0.12)',
		];
		const create_combo_table = (combos) => {
			if (!combos || !combos.length) return;
			let html = `
				<div class="table-section-title">Combos</div>
				<div class="sku-table-wrapper alp-scroll alp-scroll--wide">
				<table class="sku-table" data-table-name="Combos">
					<thead>
						<tr>
							<th>SR.</th>
							<th>COMBO SKU</th>
							<th>ORDERED QTY</th>
							<th>COMPONENT SKU</th>
							<th>COMPONENT</th>
							<th>BASE QTY</th>
							<th>TOTAL QTY</th>
						</tr>
					</thead>
					<tbody>
			`;
			let sr = 0;
			combos.forEach((combo, ci) => {
				let comps = combo.components || [];
				if (!comps.length) return;
				let shade = COMBO_SHADES[ci % COMBO_SHADES.length];
				comps.forEach((c, j) => {
					sr++;
					html += `<tr style="background:${shade};">`;
					html += `<td>${sr}</td>`;
					if (j === 0) {
						html += `<td rowspan="${comps.length}" style="vertical-align:middle;font-weight:600;">${frappe.utils.escape_html(combo.combo_sku || '')}<div style="font-weight:400;color:var(--text-muted, #6b7280);font-size:11px;">${frappe.utils.escape_html(combo.combo_name || '')}</div></td>`;
						html += `<td rowspan="${comps.length}" style="vertical-align:middle;">${flt(combo.ordered_qty || 0)}</td>`;
					}
					html += `<td data-item-code="${c.item_code}">${frappe.utils.escape_html(c.item_code || '')}</td>`;
					html += `<td style="text-align:left;">${frappe.utils.escape_html(c.item_name || '')}</td>`;
					html += `<td>${flt(c.base_qty || 0)}</td>`;
					html += `<td style="font-weight:600;">${flt(c.total_qty || 0)}</td>`;
					html += `</tr>`;
				});
			});
			html += `</tbody></table></div>`;
			container.append(html);
		};
		create_combo_table(data.combos);

		// from the linked Sales Order (E-com & MT) — read-only
		const render_sticker_attachments = (stickers) => {
			const $box = page.main.find('#pl-sticker-attachments');
			const $body = $box.find('.pl-sticker-body').empty();
			if (!stickers || !stickers.length) {
				$box.hide();
				return;
			}
			const esc = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
			stickers.forEach((s) => {
				$body.append(`<tr>
					<td><a href="${esc(s.attachment)}" target="_blank">${esc(s.file_name || s.attachment)}</a></td>
					<td>${esc(s.remarks || '')}</td>
				</tr>`);
			});
			$box.show();
		};
		render_sticker_attachments(data.custom_sticker_attachments);

		// server-persisted rows for saved PLs, plus pending client-side removals on a new (unsaved) PL
		page.render_removed_items = function() {
			let removed = (data.custom_removed_items || []).slice();
			(page._pending_removals || []).forEach(r => removed.push({
				item_code: r.item_code,
				item_name: r.item_name,
				removed_qty: r.removed_qty,
				removed_box: r.removed_box,
				batch_no: r.batch_no,
				reason: r.reason,
				removed_by: frappe.session.user,
				removed_on: 'Pending save',
				is_pending: true,
			}));
			let $existing = container.find('#removed-items-section');
			if (!removed.length) {
				$existing.remove();
				return;
			}
			let rows_html = removed.map((r, idx) => `
				<tr data-removed="${r.is_pending ? '' : frappe.utils.escape_html(r.name || '')}" ${r.is_pending ? 'style="background:rgba(245,158,11,0.14);"' : (cint(r.restored) ? 'style="opacity:0.55;"' : '')}>
					<td>${idx + 1}</td>
					<td>${frappe.utils.escape_html(r.item_code || '')}${cint(r.restored) ? ` <span class="indicator-pill green" title="${frappe.utils.escape_html(__('Restored by {0} on {1}', [r.restored_by || '', r.restored_on || '']))}">${__('Restored')}</span>` : ''}</td>
					<td>${frappe.utils.escape_html(r.item_name || '')}</td>
					<td>${flt(r.removed_qty || 0)}</td>
					<td>${cint(r.removed_box || 0)}</td>
					<td>${frappe.utils.escape_html(r.batch_no || '')}</td>
					<td style="text-align:left;">${frappe.utils.escape_html(r.reason || '')}</td>
					<td>${frappe.utils.escape_html(r.removed_by || '')}</td>
					<td>${frappe.utils.escape_html(String(r.removed_on || ''))}</td>
				</tr>
			`).join('');
			// Changes(HP) #109: removed rows can be put back while the Pick List is a Draft
			const is_draft = !data.name || data.name === 'New Pick List' || cint(data.docstatus) === 0;
			const restorable = removed.filter((r) => !cint(r.restored)).length;
			const restore_btn = (is_draft && restorable && frappe.model.can_write('Pick List'))
				? `<button type="button" class="btn btn-xs btn-default btn-restore-removed" style="margin-left:8px;">${__('Restore Removed Items')}</button>`
				: '';
			let html = `
				<div id="removed-items-section">
					<div class="table-section-title">Removed Items${restore_btn}</div>
					<div class="sku-table-wrapper alp-scroll alp-scroll--wide">
					<table class="sku-table">
						<thead>
							<tr>
								<th>SR.</th>
								<th>SKU</th>
								<th>ITEM NAME</th>
								<th>QTY</th>
								<th>BOX</th>
								<th>BATCH</th>
								<th>REASON</th>
								<th>REMOVED BY</th>
								<th>REMOVED ON</th>
							</tr>
						</thead>
						<tbody>${rows_html}</tbody>
					</table>
					</div>
				</div>
			`;
			if ($existing.length) {
				$existing.replaceWith(html);
			} else {
				container.append(html);
			}
			container.find('#removed-items-section .btn-restore-removed').on('click', () => page.restore_removed_dialog());
		};

		// Changes(HP) #109: choose removed rows and put them back. On a saved Draft the server
		// rebuilds them from the Sales Order line (alpinos.pick_list_api.restore_pick_list_rows);
		// on a new, unsaved Pick List the removed rows are simply put back where they were.
		page.restore_removed_dialog = function() {
			const unsaved = !data.name || data.name === 'New Pick List' || page.pick_list_name === 'New Pick List';
			const show = (rows) => {
				if (!rows.length) {
					frappe.msgprint(__('There is nothing left to restore.'));
					return;
				}
				const esc = frappe.utils.escape_html;
				const d = new frappe.ui.Dialog({
					title: __('Restore Removed Items'),
					size: 'large',
					fields: [{ fieldtype: 'HTML', fieldname: 'rows' }],
					primary_action_label: __('Restore Selected'),
					primary_action() {
						const picked = d.$wrapper.find('.restore-pick:checked').map((i, el) => $(el).data('key')).get();
						if (!picked.length) {
							frappe.msgprint(__('Select at least one item.'));
							return;
						}
						d.hide();
						if (unsaved) {
							page.restore_pending(picked);
							return;
						}
						frappe.call({
							method: 'alpinos.pick_list_api.restore_pick_list_rows',
							args: { pick_list: data.name, removed_rows: picked },
							freeze: true,
							freeze_message: __('Restoring...'),
							callback: (r) => {
								if (r.exc || !r.message) return;
								const m = r.message;
								let msg = m.restored.length ? __('Restored: {0}', [m.restored.join(', ')]) : '';
								if (m.skipped.length) msg += (msg ? '<br>' : '') + __('Not restored: {0}', [m.skipped.join('; ')]);
								frappe.msgprint({ title: __('Restore Removed Items'), message: msg, indicator: m.skipped.length ? 'orange' : 'green' });
								page.load_data();
							},
						});
					},
				});
				d.fields_dict.rows.$wrapper.html(`
					<table class="table table-sm table-bordered">
						<thead><tr>
							<th style="width:32px;"><input type="checkbox" class="restore-all"></th>
							<th>${__('SKU')}</th><th>${__('Item Name')}</th><th>${__('MRP')}</th><th>${__('Removed Qty')}</th>
						</tr></thead>
						<tbody>${rows.map((r) => `<tr>
							<td><input type="checkbox" class="restore-pick" data-key="${esc(r.key)}"></td>
							<td>${esc(r.item_code)}</td><td>${esc(r.item_name || '')}</td>
							<td>${r.mrp ? format_currency(r.mrp) : '—'}</td><td>${flt(r.removed_qty)}</td>
						</tr>`).join('')}</tbody>
					</table>`);
				d.$wrapper.find('.restore-all').on('change', (e) => d.$wrapper.find('.restore-pick').prop('checked', $(e.target).prop('checked')));
				d.show();
			};
			if (unsaved) {
				show((page._pending_removals || []).map((r, i) => ({
					key: String(i), item_code: r.item_code, item_name: r.item_name, mrp: r.mrp, removed_qty: r.removed_qty,
				})));
			} else {
				frappe.xcall('alpinos.pick_list_api.get_restorable_rows', { pick_list: data.name })
					.then((rows) => show((rows || []).map((r) => Object.assign({ key: r.name }, r))));
			}
		};

		// a new, unsaved Pick List: the removed rows go back into the table as they were
		page.restore_pending = function(keys) {
			const idx = keys.map((k) => cint(k)).sort((a, b) => b - a);
			idx.forEach((i) => {
				const r = (page._pending_removals || [])[i];
				if (!r) return;
				if (r._tr && r._tbody) r._tbody.append(r._tr);
				page._pending_removals.splice(i, 1);
			});
			page.recalculate_totals();
			page.render_removed_items();
			frappe.show_alert({ message: __('{0} item(s) restored.', [idx.length]), indicator: 'green' }, 4);
		};
		page.render_removed_items();

		page.recalculate_totals = function() {
			let actual_box = 0;
			let sample_box = 0;
			let sample_weight = 0;
			let gross_weight = 0;
			let total_unit = 0;

			page.main.find('.sku-table tbody tr').each(function() {
				let tr = $(this);
				let table_name = tr.closest('table').attr('data-table-name');
				
				let qty = flt(tr.find('.qty-input').val());
				let factor = flt(tr.attr('data-conversion-factor')) || 1;
				let weight_per_box = flt(tr.attr('data-weight-per-box')) || 0;
				let box = flt(tr.find('.box-input').val());

				// Actual Box = Items table; Sample Box = the three sample tables; Total = actual + sample
				if (table_name === "Items") {
					actual_box += box;
					gross_weight += box * weight_per_box;
				} else {
					sample_box += box;
					sample_weight += box * weight_per_box;
				}

				total_unit += qty;
			});

			page.main.find('[data-fieldname="custom_actual_box"]').val(flt(actual_box, 2));
			// unless the user manually overrode the total — then keep their entered value
			if (page._sample_box_manual) {
				sample_box = flt(page.main.find('[data-fieldname="custom_sample_box"]').val() || 0);
			} else {
				page.main.find('[data-fieldname="custom_sample_box"]').val(flt(sample_box, 2));
			}
			page.main.find('[data-fieldname="custom_sample_weight"]').val(flt(sample_weight, 2));
			page.main.find('[data-fieldname="custom_total_box"]').val(flt(actual_box + sample_box, 2));
			page.main.find('[data-fieldname="custom_gross_weight"]').val(flt(gross_weight, 2));
			page.main.find('[data-fieldname="custom_total_unit"]').val(flt(total_unit, 2));
		};

		// delegated (container.on with a selector) so handlers also fire on rows added by Split —
		// direct .find().on() only catches rows that exist at render time
		container.off('.alpinosRowEvents');

		container.on('input.alpinosRowEvents change.alpinosRowEvents', '.qty-input', function() {
			let tr = $(this).closest('tr');
			let ordered = flt(tr.find('.ordered-qty-cell').text());
			let picked = flt($(this).val());

			if (picked < 0) {
				picked = 0;
				$(this).val(0);
			}
			if (picked > ordered) {
				frappe.msgprint(__("Picked Qty cannot be greater than Ordered Qty"));
				picked = ordered;
				$(this).val(ordered);
			}

			let table_name = tr.closest('table').attr('data-table-name');
			if (table_name === "Items") {
				let factor = flt(tr.attr('data-conversion-factor')) || 1;
				let box = flt(picked / factor, 2);
				tr.find('.box-input').val(box);
			}

			page.recalculate_totals();
		});

		container.on('input.alpinosRowEvents change.alpinosRowEvents', '.box-input', function() {
			// a sample-table row change re-derives the Sample Box total, dropping any override
			let tbl = $(this).closest('table').attr('data-table-name');
			if (tbl && tbl !== 'Items') page._sample_box_manual = false;
			page.recalculate_totals();
		});

		// Cap year at 4 digits on any date input to avoid bogus values like 275760.
		container.on('input.alpinosRowEvents change.alpinosRowEvents', '.mfg-input, .exp-input', function() {
			let val = $(this).val();
			if (val) {
				let parts = val.split('-');
				if (parts.length === 3 && parts[0].length > 4) {
					parts[0] = parts[0].substring(0, 4);
					$(this).val(parts.join('-'));
				}
			}
		});

		// a native <input type="date"> reports a valid value even for a half-typed year ("20" -> 0020);
		// only react once the year is a full 4 digits
		const yearComplete = (d) => parseInt(String(d || '').split('-')[0], 10) >= 1000;

		container.on('change.alpinosRowEvents', '.exp-input', function() {
			let tr = $(this).closest('tr');
			let mfg = tr.find('.mfg-input').val();
			let exp = $(this).val();
			if (!yearComplete(exp) || (mfg && !yearComplete(mfg))) return; // still typing
			if (mfg && exp && exp < mfg) {
				frappe.msgprint(__('Expiry Date cannot be earlier than Manufacturing Date.'));
				$(this).val('');
			}
		});

		// validates EXP relationship, then auto-fills EXP from Item.shelf_life_in_days when EXP is blank
		container.on('change.alpinosRowEvents', '.mfg-input', function() {
			let tr = $(this).closest('tr');
			let mfg = $(this).val();
			let exp_input = tr.find('.exp-input');
			let exp = exp_input.val();
			if (!yearComplete(mfg)) return; // still typing the year — don't validate/auto-fill yet
			if (mfg && exp && yearComplete(exp) && exp < mfg) {
				frappe.msgprint(__('Expiry Date cannot be earlier than Manufacturing Date. Clearing expiry; re-enter it.'));
				exp_input.val('');
				exp = '';
			}
			let shelf = cint(tr.attr('data-shelf-life')) || 0;
			if (mfg && shelf && !exp) {
				let d = frappe.datetime.str_to_obj(mfg);
				if (d) {
					d.setDate(d.getDate() + shelf);
					exp_input.val(frappe.datetime.obj_to_str(d).split(' ')[0]);
				}
			}
		});

		page.main.find('[data-fieldname="custom_actual_box"], [data-fieldname="custom_sample_box"]').off('input change').on('input change', function() {
			// editing Sample Box directly marks it a manual override so the row-sum recompute won't wipe it
			if ($(this).attr('data-fieldname') === 'custom_sample_box') page._sample_box_manual = true;
			let actual = flt(page.main.find('[data-fieldname="custom_actual_box"]').val() || 0);
			let sample = flt(page.main.find('[data-fieldname="custom_sample_box"]').val() || 0);
			page.main.find('[data-fieldname="custom_total_box"]').val(flt(actual + sample, 2));
		});

		// Batch / MRP (alpinos.mrp_batch): pick the lot the stock is taken from.
		container.on('click.alpinosRowEvents', '.lot-cell .lot-pick', function (e) {
			e.preventDefault();
			page.pick_lot($(this).closest('tr'), data);
		});

		// delegated so split rows fire it too
		container.on('change.alpinosRowEvents', '.batch-input', function() {
			let val = $(this).val();
			let tr = $(this).closest('tr');
			// A typed batch that is not the chosen lot's: the lot is chosen again, by this batch.
			let $lot = tr.find('.lot-cell');
			if (tr.attr('data-mrp-batch') && ($lot.attr('data-lot-batch') || '').toLowerCase() !== (val || '').trim().toLowerCase()) {
				tr.attr('data-mrp-batch', '');
				$lot.attr({ 'data-lot-title': '', 'data-lot-mrp': 0, 'data-lot-batch': '' });
				page.paint_lot(tr);
			}
			let item_code = tr.find('[data-item-code]').attr('data-item-code');

			if (val) {
				frappe.call({
					method: 'alpinos.alpinos_development.page.pick_list_entry.pick_list_entry.get_batch_details',
					args: { batch_no: val, item_code: item_code },
					callback: function(res) {
						// free-text codes with no Batch master return {} — leave any manually entered MFG/Expiry untouched
						if (res.message && (res.message.manufacturing_date || res.message.expiry_date)) {
							let mfg = res.message.manufacturing_date ? frappe.datetime.str_to_obj(res.message.manufacturing_date) : null;
							let exp = res.message.expiry_date ? frappe.datetime.str_to_obj(res.message.expiry_date) : null;

							if (mfg) tr.find('.mfg-input').val(frappe.datetime.obj_to_str(mfg));
							if (exp) tr.find('.exp-input').val(frappe.datetime.obj_to_str(exp));

							// customer-type expiry warning — soft alert only
							let sales_order = page.main.find('[data-fieldname="custom_sales_order_id"]').val()
								|| (data && data.custom_sales_order_id);
							let dispatch_date = page.main.find('[data-fieldname="custom_dispatch_date"]').val()
								|| (data && data.custom_dispatch_date);
							if (res.message.expiry_date && sales_order) {
								frappe.call({
									method: 'alpinos.expiry_validation.check_row_expiry_warning',
									args: {
										expiry_date: res.message.expiry_date,
										sales_order: sales_order,
										dispatch_date: dispatch_date || null,
									},
								}).then((r2) => {
									let m = r2.message || {};
									if (!m.ok && m.message) {
										let label = tr.find('[data-item-code]').text() || item_code;
										frappe.show_alert({ message: `${label}: ${m.message}`, indicator: 'orange' }, 7);
									}
								});
							}
						}
					}
				});
			}
		});

		// Batch suggestions follow the row (Multiple MRP FRD 7.2): the batches of its SKU, and
		// only those at the order MRP when the SKU is in the Item MRP table.
		container.off('focus.alpinosBatchList').on('focus.alpinosBatchList', '.batch-input', function() {
			const tr = $(this).closest('tr');
			const item_code = tr.find('[data-item-code]').attr('data-item-code');
			const list = page.main.find('#batch-list');
			if (!item_code) return;
			frappe.call({
				method: 'alpinos.mrp_batch_hooks.get_batch_code_options',
				args: {
					item_code,
					warehouse: tr.attr('data-warehouse') || (data && data.locations && (data.locations[0] || {}).warehouse) || null,
					pick_list: data && data.name,
					sales_order_item: tr.attr('data-so-item') || null,
				},
			}).then((res) => {
				list.empty();
				(res.message || []).forEach((b) => list.append($('<option>').attr('value', b)));
			});
		});

		// only the warehouse/sales workflow team (Pick List permission matrix), plus any already-saved assignee
		frappe.call({
			method: 'alpinos.workflow_role_access.get_workflow_team_users',
			args: {
				doctype: 'Pick List',
				include_users: [data.custom_assigned_to, data.custom_qc_attended_by].filter(Boolean)
			},
			callback: function(res) {
				if(res.message) {
					let qc_select = page.main.find('[data-fieldname="custom_qc_attended_by"]');
					qc_select.empty();
					qc_select.append(`<option value=""></option>`);
					res.message.forEach(u => {
						qc_select.append(`<option value="${u}">${u}</option>`);
					});
					let qc_val = data.custom_qc_attended_by || data.custom_assigned_to || frappe.session.user;
					if (qc_val) {
						qc_select.val(qc_val);
					}

					let assigned_select = page.main.find('[data-fieldname="custom_assigned_to"]');
					assigned_select.empty();
					assigned_select.append(`<option value=""></option>`);
					res.message.forEach(u => {
						assigned_select.append(`<option value="${u}">${u}</option>`);
					});
					if (data.custom_assigned_to) {
						assigned_select.val(data.custom_assigned_to);
					}

					// read-only for PL Users — only the warehouse can (re)assign a picker
					const _roles = frappe.user_roles || [];
					const _canAssign = _roles.some((r) =>
						['Warehouse Admin', 'Warehouse Manager', 'System Manager', 'DN Manager'].includes(r)
					);
					if (_roles.includes('PL User') && !_canAssign) {
						assigned_select.prop('disabled', true);
					}

					// on change: sync QC Attended By if blank, and persist immediately (custom field is allow_on_submit=1)
					assigned_select.off('change.alpinosAssign').on('change.alpinosAssign', function() {
						let assigned = $(this).val();
						let qc_current = qc_select.val();
						if (assigned && !qc_current) {
							qc_select.val(assigned);
						}
						if (page.pick_list_name && page.pick_list_name !== 'New Pick List') {
							frappe.call({
								method: 'alpinos.pick_list_api.update_pick_list_assignment',
								args: { pick_list: page.pick_list_name, assigned_to: assigned || '' },
								callback: function() {
									frappe.show_alert({ message: __('Assigned To updated'), indicator: 'green' }, 3);
								}
							});
						}
					});
				}
			}
		});

		// on an unsaved "New Pick List" we mutate the in-memory grid directly — extra/removed rows ride
		// along to the server on final Submit / Save as Draft. On an existing draft we hit the server
		// endpoints directly and reload the page.
		const is_unsaved_new_pl = () => !data.name || data.name === 'New Pick List' || page.pick_list_name === 'New Pick List';

		container.off('click.alpinosRowActions').on('click.alpinosRowActions', '.row-remove-btn', function() {
			let tr = $(this).closest('tr');
			let row_name = tr.attr('data-name');
			let item_code = tr.find('[data-item-code]').attr('data-item-code');
			// the third cell is SKU NO, not the item name
			const loc = (data.locations || []).find((l) => l.name === row_name);
			let item_name_cell = (loc && loc.item_name) || '';
			frappe.prompt(
				[{ fieldname: 'reason', fieldtype: 'Small Text', label: 'Reason for Removal', reqd: 1 }],
				(values) => {
					if (is_unsaved_new_pl()) {
						// client-side: record audit + drop row from DOM
						page._pending_removals = page._pending_removals || [];
						page._pending_removals.push({
							row_name: row_name,
							item_code: item_code,
							item_name: item_name_cell,
							removed_qty: flt(tr.find('.qty-input').val()),
							removed_box: cint(tr.find('.box-input').val()),
							batch_no: tr.find('.batch-input').val() || null,
							reason: values.reason,
							// Changes(HP) #109: kept, so the row can be put back unchanged
							_tbody: tr.parent(),
							_tr: tr,
						});
						tr.detach();
						page.recalculate_totals();
						if (page.render_removed_items) page.render_removed_items();
						frappe.show_alert({ message: `Row removed (${item_code}).`, indicator: 'orange' }, 4);
						return;
					}
					frappe.call({
						method: 'alpinos.pick_list_api.remove_pick_list_row_with_reason',
						args: { pick_list: data.name, row_name: row_name, reason: values.reason },
						freeze: true,
						freeze_message: 'Removing row...',
					}).then((r) => {
						if (r.message) {
							frappe.show_alert({ message: `Row removed (${item_code}).`, indicator: 'orange' }, 4);
							page.load_data();
						}
					});
				},
				`Remove Row ${item_code}`,
				'Confirm'
			);
		});

		container.on('click.alpinosRowActions', '.row-split-btn', function() {
			let tr = $(this).closest('tr');
			let row_name = tr.attr('data-name');
			let item_code = tr.find('[data-item-code]').attr('data-item-code');
			let current_box = cint(tr.find('.box-input').val());
			if (current_box <= 1) {
				frappe.msgprint(__('Row must have at least 2 boxes to split.'));
				return;
			}
			frappe.prompt(
				[{ fieldname: 'split_box', fieldtype: 'Int', label: `Boxes to split (current: ${current_box})`, reqd: 1 }],
				(values) => {
					let split_box = cint(values.split_box);
					if (split_box <= 0 || split_box >= current_box) {
						frappe.msgprint(__(`Split box must be between 1 and ${current_box - 1}.`));
						return;
					}
					if (is_unsaved_new_pl()) {
						// client-side split: clone the source row, decrement original; new row gets a
						// client-generated name so the save flow knows it's extra
						let factor = flt(tr.attr('data-conversion-factor')) || 1;
						let new_qty = flt(split_box * factor, 2);
						let remaining_box = current_box - split_box;
						let remaining_qty = flt(remaining_box * factor, 2);
						let weight_per_box = tr.attr('data-weight-per-box') || 0;
						let shelf_life = tr.attr('data-shelf-life') || 0;
						let source_idx = tr.index() + 2; // SR. is 1-based; clone gets +1
						let clone_name = 'client-split-' + Date.now() + '-' + Math.floor(Math.random() * 1000);
						let item_name_text = tr.find('td').eq(2).text();
						let sku_no_text = tr.find('td').eq(2).text();
						let ordered_qty_text = tr.find('.ordered-qty-cell').text();
						let table_name = tr.closest('table').attr('data-table-name');
						let new_row_html = `
							<tr data-name="${clone_name}" data-conversion-factor="${factor}" data-weight-per-box="${weight_per_box}" data-shelf-life="${shelf_life}" data-client-extra="1" data-source-row="${row_name}" data-warehouse="${tr.attr('data-warehouse') || ''}" data-so-item="${tr.attr('data-so-item') || ''}" data-order-mrp="${tr.attr('data-order-mrp') || 0}">
								<td>${source_idx}</td>
								<td data-item-code="${item_code}">${item_code}</td>
								<td>${sku_no_text}</td>
								<td class="ordered-qty-cell">${ordered_qty_text}</td>
								<td><input type="number" class="form-control input-sm qty-input" value="${new_qty}" min="0"/></td>
								<td><input type="number" class="form-control input-sm box-input" value="${split_box}" step="0.01" min="0"/></td>
								<td><input type="text" class="form-control input-sm batch-input" list="batch-list" value=""></td>
								<td class="lot-cell"></td>
								<td><input type="date" class="form-control input-sm mfg-input" value="" max="9999-12-31"></td>
								<td><input type="date" class="form-control input-sm exp-input" value="" max="9999-12-31"></td>
								<td><input type="text" class="form-control input-sm remark-input" value="[split]"></td>
								<td class="row-actions-cell">
									<button type="button" class="alpinos-row-icon-btn row-split-btn" aria-label="Split row" title="Split this row across multiple batches"><i class="fa fa-code-fork"></i></button>
									<button type="button" class="alpinos-row-icon-btn alpinos-row-icon-danger row-remove-btn" aria-label="Remove row" title="Remove this row (audit reason required)"><i class="fa fa-trash"></i></button>
								</td>
							</tr>
						`;
						tr.after(new_row_html);
						page.paint_lot(tr.next());
						tr.find('.box-input').val(remaining_box);
						tr.find('.qty-input').val(remaining_qty);
						page.recalculate_totals();
						frappe.show_alert({ message: `Row split (${item_code}): ${split_box} boxes moved.`, indicator: 'green' }, 4);
						return;
					}
					frappe.call({
						method: 'alpinos.pick_list_api.split_pick_list_row',
						args: { pick_list: data.name, row_name: row_name, split_box: split_box },
						freeze: true,
						freeze_message: 'Splitting row...',
					}).then((r) => {
						if (r.message) {
							frappe.show_alert({ message: `Row split (${item_code}): ${split_box} boxes moved.`, indicator: 'green' }, 4);
							page.load_data();
						}
					});
				},
				`Split Row ${item_code}`,
				'Split'
			);
		});

		// preserve a manual Sample Box override saved on the doc (its value differs from the row-derived sum)
		let _stored_sample = flt(page.main.find('[data-fieldname="custom_sample_box"]').val() || 0);
		page._sample_box_manual = false;
		page.recalculate_totals();
		let _computed_sample = flt(page.main.find('[data-fieldname="custom_sample_box"]').val() || 0);
		if (page.pick_list_name && page.pick_list_name !== 'New Pick List'
			&& Math.abs(_stored_sample - _computed_sample) > 0.001) {
			page._sample_box_manual = true;
			page.main.find('[data-fieldname="custom_sample_box"]').val(flt(_stored_sample, 2));
			let _actual = flt(page.main.find('[data-fieldname="custom_actual_box"]').val() || 0);
			page.main.find('[data-fieldname="custom_total_box"]').val(flt(_actual + _stored_sample, 2));
		}
	};
	
	// Changes(HP) #71: someone who may only read a Pick List (a Sales Officer) sees it view-only
	const _render_data_full = page.render_data;
	page.render_data = function(data) {
		const out = _render_data_full.apply(this, arguments);
		alpinos.view_only.apply(page, 'Pick List', { keep: ['#btn-print-packing', '#btn-go-to-list'] });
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
		const name = page.pick_list_name;
		if (!name || name === 'New Pick List' || !data || data.name !== name) {
			alpinos.order_requests.clear(page);
			page._ocr_ctx = null;
			return;
		}
		page._ocr_data = data;
		// the last known context of this Pick List applies at once, the fresh one when it arrives
		if (page._ocr_ctx && page._ocr_ctx_name === name) page.apply_request_lock(page._ocr_ctx);
		alpinos.order_requests.mount(page, 'Pick List', name, {
			reload: () => page.load_data(),
			on_context: (ctx) => {
				if (page.pick_list_name !== name) return;
				page._ocr_ctx = ctx;
				page._ocr_ctx_name = name;
				page.apply_request_lock(ctx);
			},
			change_mode: page.change_mode(name),
			// spec 9.4: the Pick List PDF (stickers are not a document download)
			download_buttons: () => [page.main.find('#btn-print-packing')],
		});
	};

	// Change Request mode (spec 5.2-5.8): PO No., Transporter, Gate, Dispatch Date, Pick Qty and
	// Box become editable, each product can be marked for removal and a product removed earlier
	// can be restored. The page's own Box and totals calculation keeps running; the server's
	// preview gives the values that count.
	page.change_mode = function(name) {
		return {
			note: () => __('A changed Pick Qty recalculates the Box; a Box changed by hand keeps the Pick Qty. Removed products can be restored under Removed Items.'),
			enter: () => page.cr_enter(name),
			collect: () => page.cr_collect(),
			leave: () => page.load_data(),
		};
	};
	page.cr_rows = function() {
		return page.main.find('#tables-container .sku-table[data-table-name]')
			.not('[data-table-name="Combos"]').find('tbody tr[data-name]');
	};
	page.cr_enter = function(name) {
		const NSo = alpinos.order_requests;
		const data = page._ocr_data;
		if (!data || data.name !== name || page.pick_list_name !== name) {
			return Promise.reject({ message: __('Open the Pick List again and retry.') });
		}
		const esc = frappe.utils.escape_html;
		[['custom_po_no', 'Data'], ['custom_transporter', 'Data'], ['custom_gate', 'Data'], ['custom_dispatch_date', 'Date']].forEach(([f, type]) => {
			const cur = type === 'Date' ? String(data[f] || '').slice(0, 10) : (data[f] || '');
			NSo.cr_edit(page.main.find(`[data-fieldname="${f}"]`), { f, type, cur });
		});
		const by_name = {};
		(data.locations || []).forEach((r) => { by_name[r.name] = r; });
		page.cr_rows().each(function() {
			const tr = $(this);
			const row = by_name[tr.attr('data-name')];
			if (!row) return;
			NSo.cr_edit(tr.find('.qty-input'), { f: 'qty', type: 'Float', cur: flt(row.qty), row: row.name });
			NSo.cr_edit(tr.find('.box-input'), { f: 'custom_box', type: 'Float', cur: flt(row.custom_box), row: row.name });
			tr.find('.row-actions-cell').addClass('ocr-cr-keep')
				.append(`<button type="button" class="btn btn-xs btn-default ocr-cr-btn ocr-cr-remove">${__('Remove')}</button>`);
		});
		// spec 5.7.2: products removed earlier from this Pick List, restored with a Pick Qty
		const removed = data.custom_removed_items || [];
		const $sec = page.main.find('#removed-items-section');
		if ($sec.length && removed.some((r) => r.name && !cint(r.restored))) {
			$sec.find('thead tr').append(`<th>${__('RESTORE')}</th>`);
			// each row by its own removed-row ID: the Item Display Configuration (Changes(HP) #39)
			// re-sorts this read-only table by Item Sequence, so a row's position is not its index
			// (STO-PICK-2026-00222: HO-DC-2000 got CM-LE-250's Restore and quantity)
			const by_id = {};
			removed.forEach((r) => { if (r.name) by_id[r.name] = r; });
			$sec.find('tbody tr').each(function() {
				const r = by_id[$(this).attr('data-removed') || ''];
				$(this).append(r && r.name && !cint(r.restored)
					? `<td class="ocr-cr-keep" style="white-space:nowrap;">
						<label style="margin:0 6px 0 0;"><input type="checkbox" class="ocr-cr-restore" data-removed="${esc(r.name)}"> ${__('Restore')}</label>
						<input type="number" step="any" min="0" class="form-control input-xs ocr-cr-restore-qty" value="${flt(r.removed_qty)}"
							disabled style="display:inline-block; width:90px;" title="${esc(__('Pick Qty'))}">
					</td>`
					: '<td></td>');
			});
		}
		const $c = page.main.find('#tables-container').off('.ocrcr');
		// a Box typed by hand is sent; a Box the page recalculated from the Pick Qty is left to the server
		$c.on('input.ocrcr', '.box-input.ocr-cr-in', function() {
			$(this).attr('data-ocr-touched', '1');
		});
		$c.on('input.ocrcr', '.qty-input.ocr-cr-in', function() {
			const tr = $(this).closest('tr');
			if (tr.closest('table').attr('data-table-name') === 'Items') tr.find('.box-input').removeAttr('data-ocr-touched');
		});
		$c.on('click.ocrcr', '.ocr-cr-remove', function() {
			const tr = $(this).closest('tr');
			const on = !tr.hasClass('ocr-cr-removed');
			const $q = tr.find('.qty-input');
			const $b = tr.find('.box-input');
			if (on) {
				tr.attr({ 'data-ocr-q': $q.val(), 'data-ocr-b': $b.val() });
				$q.val(0);
				$b.val(0);
			} else {
				$q.val(tr.attr('data-ocr-q'));
				$b.val(tr.attr('data-ocr-b'));
			}
			tr.toggleClass('ocr-cr-removed', on);
			$q.prop('disabled', on);
			$b.prop('disabled', on);
			$(this).text(on ? __('Undo Remove') : __('Remove'));
			page.recalculate_totals();
		});
		$c.on('change.ocrcr', '.ocr-cr-restore', function() {
			$(this).closest('tr').find('.ocr-cr-restore-qty').prop('disabled', !$(this).prop('checked'));
		});
		return Promise.resolve();
	};
	page.cr_collect = function() {
		const c = alpinos.order_requests.cr_collect(page.main);
		const items = [];
		page.cr_rows().each(function() {
			const tr = $(this);
			const name = tr.attr('data-name');
			if (tr.hasClass('ocr-cr-removed')) {
				items.push({ name, remove: 1 });
				return;
			}
			const ch = Object.assign({}, c.rows[name] || {});
			if ('custom_box' in ch && !tr.find('.box-input').attr('data-ocr-touched')) delete ch.custom_box;
			if (Object.keys(ch).length) items.push(Object.assign({ name }, ch));
		});
		const restore = [];
		let bad = '';
		page.main.find('#removed-items-section .ocr-cr-restore:checked').each(function() {
			const tr = $(this).closest('tr');
			const qty = flt(tr.find('.ocr-cr-restore-qty').val());
			if (qty <= 0 && !bad) bad = tr.children('td').eq(1).text().trim();
			restore.push({ removed_row: $(this).attr('data-removed'), qty });
		});
		if (bad) return { error: __('Enter a valid Pick Qty for the restored product {0}.', [bad]) };
		return { header: c.header, items, restore };
	};
	// A controlled Pick List is changed or cancelled only through a request (Batch Code stays
	// directly editable, spec 5.9); the server refuses the direct edits anyway.
	page.apply_request_lock = function(ctx) {
		if (!ctx || !ctx.stage || ctx.stage === 'Existing Workflow') return;
		const msg = __('This order is locked because the Accounts Format Report has been downloaded. Kindly raise a Change or Cancellation Request.');
		if (page.btn_cancel_pl) page.btn_cancel_pl.hide();
		if (page.btn_edit_after_submit) page.btn_edit_after_submit.hide();
		['custom_po_no', 'custom_transporter', 'custom_gate', 'custom_dispatch_date'].forEach((fn) => {
			page.main.find(`[data-fieldname="${fn}"]`).prop('readonly', true).attr('title', msg);
		});
		const $tables = page.main.find('#tables-container');
		$tables.find('.qty-input, .box-input').prop('readonly', true).attr({ tabindex: '-1', title: msg });
		$tables.find('.row-remove-btn, .row-split-btn').hide();
		page.main.find('#removed-items-section .btn-restore-removed').hide();
	};

	/** The row's Batch / MRP, flagged red when its MRP is not the order line's. */
	page.paint_lot = function (tr) {
		const $cell = tr.find('.lot-cell');
		if (!$cell.length) return;
		const lot = tr.attr('data-mrp-batch');
		const title = $cell.attr('data-lot-title') || lot || '';
		const lot_mrp = flt($cell.attr('data-lot-mrp'));
		const order_mrp = flt(tr.attr('data-order-mrp'));
		const mismatch = lot && order_mrp && lot_mrp && Math.abs(lot_mrp - order_mrp) >= 0.01;
		const locked = $cell.attr('data-locked') === '1';
		// No lot on a submitted row is stock from before lots were kept; on a draft it is chosen at submit.
		const label = lot ? frappe.utils.escape_html(title)
			: `<span class="text-muted">${locked ? __('No Batch / MRP') : __('Auto')}</span>`;
		const flag = mismatch
			? `<div style="color: var(--red-600); font-size: 11px;">${__('Order MRP {0}', [format_currency(order_mrp)])}</div>`
			: '';
		$cell.html(
			locked
				? `${label}${flag}`
				: `<a href="#" class="lot-pick" title="${__('Choose the Batch / MRP')}">${label}</a>${flag}`
		);
	};

	/** Lots of the row's item with free stock in its warehouse, the order's MRP marked. */
	page.pick_lot = function (tr, data) {
		const item_code = tr.find('[data-item-code]').attr('data-item-code');
		const warehouse = tr.attr('data-warehouse') || (data && data.locations && (data.locations[0] || {}).warehouse);
		if (!item_code || !warehouse) {
			frappe.msgprint(__('Save the Pick List first: the Batch / MRP is chosen for the warehouse the row picks from.'));
			return;
		}
		frappe.call({
			method: 'alpinos.mrp_batch_hooks.get_lot_options',
			args: { item_code, warehouse, pick_list: data && data.name, sales_order_item: tr.attr('data-so-item') || null },
		}).then((r) => {
			const m = r.message || {};
			const lots = m.lots || [];
			const qty = flt(tr.find('.qty-input').val());
			const auto_label = cint(m.strict)
				? __('Auto: batches at the order MRP, earliest expiry first')
				: __('Auto: the order MRP first, then the earliest expiry');
			const options = [{ value: '', label: auto_label }].concat(lots.map((l) => ({
				value: l.lot,
				label: `${l.title || l.lot} · ${__('free')} ${flt(l.qty)}${l.expiry_date ? ' · ' + __('exp') + ' ' + frappe.datetime.str_to_user(l.expiry_date) : ''}${l.mrp_matches ? '' : ' · ' + __('not the order MRP')}`,
			})));
			const d = new frappe.ui.Dialog({
				title: __('Batch / MRP for {0}', [item_code]),
				fields: [
					{ fieldtype: 'HTML', options: `<p class="text-muted">${__('Order MRP: {0}. Picking {1}. Stock with no Batch / MRP: {2}.', [
						m.order_mrp ? format_currency(m.order_mrp) : __('not set'), qty, flt(m.unassigned)])}</p>` },
					{ fieldname: 'lot', fieldtype: 'Select', label: __('Batch / MRP'), options, default: tr.attr('data-mrp-batch') || '' },
				],
				primary_action_label: __('Use'),
				primary_action(v) {
					const chosen = lots.find((l) => l.lot === v.lot);
					if (chosen && flt(chosen.qty) + 1e-6 < qty) {
						frappe.msgprint(__('{0} has only {1} free. Pick less from it, or leave the row on Auto to take the rest from other Batch / MRP at submit.', [chosen.title || chosen.lot, flt(chosen.qty)]));
						return;
					}
					const $cell = tr.find('.lot-cell');
					tr.attr('data-mrp-batch', chosen ? chosen.lot : '');
					$cell.attr({
						'data-lot-title': chosen ? (chosen.title || chosen.lot) : '',
						'data-lot-mrp': chosen ? flt(chosen.mrp) : 0,
						'data-lot-batch': chosen ? (chosen.batch_no || '') : '',
					});
					if (chosen) {
						// The lot is what is picked, so its batch and dates are what the row shows.
						tr.find('.batch-input').val(chosen.batch_no || '');
						if (chosen.manufacturing_date) tr.find('.mfg-input').val(chosen.manufacturing_date);
						if (chosen.expiry_date) tr.find('.exp-input').val(chosen.expiry_date);
					}
					page.paint_lot(tr);
					d.hide();
				},
			});
			d.show();
		});
	};

	page.save_pick_list = function() {
		let header_data = {
			custom_actual_box: page.main.find('[data-fieldname="custom_actual_box"]').val(),
			custom_sample_box: page.main.find('[data-fieldname="custom_sample_box"]').val(),
			custom_sample_weight: page.main.find('[data-fieldname="custom_sample_weight"]').val(),
			custom_total_box: page.main.find('[data-fieldname="custom_total_box"]').val(),
			custom_gross_weight: page.main.find('[data-fieldname="custom_gross_weight"]').val(),
			custom_total_unit: page.main.find('[data-fieldname="custom_total_unit"]').val(),
			custom_po_no: page.main.find('[data-fieldname="custom_po_no"]').val(),
			custom_transporter: page.main.find('[data-fieldname="custom_transporter"]').val(),
			custom_gate: page.main.find('[data-fieldname="custom_gate"]').val() || null,
			custom_qc_attended_by: page.main.find('[data-fieldname="custom_qc_attended_by"]').val(),
			custom_assigned_to: page.main.find('[data-fieldname="custom_assigned_to"]').val() || null,
			custom_dispatch_date: page.main.find('[data-fieldname="custom_dispatch_date"]').val() || null,
		};

		let items = [];
		let validation_error = false;
		let is_short_pick = false;
		page.main.find('.sku-table tbody tr').each(function() {
			let tr = $(this);
			let table_name = tr.closest('table').attr('data-table-name');
			// Combos is a read-only reference table (shares .sku-table styling) — never collect its rows
			if (table_name === 'Combos') return;
			let qty_val = flt(tr.find('.qty-input').val());
			let ordered_qty = flt(tr.find('.ordered-qty-cell').text());
			let item_code = tr.find('[data-item-code]').attr('data-item-code');

			if (qty_val > ordered_qty) {
				frappe.msgprint(__("Row for item {0}: Picked Qty ({1}) cannot be greater than Ordered Qty ({2})", [item_code, qty_val, ordered_qty]));
				validation_error = true;
				return false; // Break loop
			}
			// a real order line short pick means the shortfall needs a decision
			if (ordered_qty > 0 && qty_val < ordered_qty) is_short_pick = true;

			items.push({
				name: tr.attr('data-name'),
				item_code: item_code,
				qty: qty_val,
				custom_sample_quantity: 0,
				custom_box: tr.find('.box-input').val(),
				custom_batch_code: tr.find('.batch-input').val(),
				mrp_batch: tr.attr('data-mrp-batch') || '',
				batch_no: "", // standard batch_no stays empty — we're not creating real batches
				custom_mfg_date: tr.find('.mfg-input').val(),
				custom_expiry_date: tr.find('.exp-input').val(),
				custom_source_table: table_name,
				custom_remark: tr.find('.remark-input').val() || "",
				is_client_extra: tr.attr('data-client-extra') === '1' ? 1 : 0,
				source_row: tr.attr('data-source-row') || null
			});
		});

		if (validation_error) {
			return;
		}

		// the kept table rows (Changes(HP) #109) are not sent to the server
		let removed_rows = (page._pending_removals || []).map(({ _tr, _tbody, ...r }) => r);
		// a removed SKU also leaves the order short for this round
		if (removed_rows && removed_rows.length) is_short_pick = true;

		const doSubmit = (extra) => {
			extra = extra || {};
			if (page.pick_list_name === 'New Pick List') {
				frappe.call({
					method: 'alpinos.alpinos_development.page.pick_list_entry.pick_list_entry.create_and_submit_pick_list',
					args: {
						so_name: page.so_name,
						header: header_data,
						items: items,
						removed_rows: removed_rows,
						short_pick_action: extra.short_pick_action || null,
						short_pick_reason: extra.short_pick_reason || null,
						future_dispatch_date: extra.future_dispatch_date || null,
						remaining_only: page.remaining_only || 0
					},
					freeze: true,
					callback: function(r) {
						if(!r.exc && r.message) {
							frappe.show_alert({message: "Pick List Created and Submitted Successfully", indicator: "green"});
							frappe.set_route('pick_list_list');
						}
					}
				});
			} else {
				frappe.call({
					method: 'alpinos.alpinos_development.page.pick_list_entry.pick_list_entry.save_pick_list_data',
					args: {
						name: page.pick_list_name,
						header: header_data,
						items: items,
						short_pick_action: extra.short_pick_action || null,
						short_pick_reason: extra.short_pick_reason || null,
						future_dispatch_date: extra.future_dispatch_date || null
					},
					freeze: true,
					callback: function(r) {
						if(!r.exc) {
							frappe.show_alert({message: "Pick List Submitted Successfully", indicator: "green"});
							frappe.set_route('pick_list_list');
						}
					}
				});
			}
		};

		const proceed = () => {
			if (is_short_pick) {
				page.resolve_partial_allowed(function(partialAllowed) {
					page.show_short_pick_modal(partialAllowed, doSubmit);
				});
			} else {
				doSubmit({});
			}
		};
		page._dispatch_date_gate(header_data, is_short_pick, proceed);
	};

	// if the Dispatch Date isn't today, offer to update it, then confirm submission — a short pick
	// has its own "Submit Pick List" modal, so the generic confirm is skipped in that case
	page._dispatch_date_gate = function(header_data, is_short_pick, proceed) {
		const today = frappe.datetime.get_today();
		const current = String(header_data.custom_dispatch_date || '').split(' ')[0];

		const confirm_submit = () => {
			if (is_short_pick) { proceed(); return; }
			frappe.confirm(__('Do you want to submit the Pick List?'), proceed);
		};

		if (current && current !== today) {
			const d = new frappe.ui.Dialog({
				title: __('Dispatch Date'),
				fields: [{
					fieldtype: 'HTML',
					options: `<p>${__('Dispatch Date is <b>{0}</b>. Do you want to update it to today (<b>{1}</b>)?',
						[frappe.datetime.str_to_user(current), frappe.datetime.str_to_user(today)])}</p>`
				}],
				primary_action_label: __('Update to Today'),
				primary_action() {
					d.hide();
					header_data.custom_dispatch_date = today;
					page.main.find('[data-fieldname="custom_dispatch_date"]').val(today);
					frappe.show_alert({
						message: __('Dispatch Date updated to {0}.', [frappe.datetime.str_to_user(today)]),
						indicator: 'green'
					});
					confirm_submit();
				},
				secondary_action_label: __('Keep Same'),
				secondary_action() { d.hide(); confirm_submit(); }
			});
			d.show();
		} else {
			confirm_submit();
		}
	};

	// drives the short-pick modal's option set
	page.resolve_partial_allowed = function(cb) {
		const done = (so) => {
			if (!so) return cb(0);
			page.so_name = so;
			frappe.db.get_value('Sales Order', so, 'custom_partial_order_allowed').then((r) => {
				cb(cint((r.message || {}).custom_partial_order_allowed));
			});
		};
		if (page.so_name) {
			done(page.so_name);
		} else if (page.pick_list_name && page.pick_list_name !== 'New Pick List') {
			frappe.db.get_value('Pick List', page.pick_list_name, 'custom_sales_order_id').then((r) => {
				done((r.message || {}).custom_sales_order_id);
			});
		} else {
			cb(0);
		}
	};

	page.show_short_pick_modal = function(partialAllowed, onConfirm) {
		const actions = ['Forced Close'];
		if (cint(partialAllowed)) actions.unshift('Partial');
		const d = new frappe.ui.Dialog({
			title: __('Short Pick — Choose Action'),
			fields: [
				{
					fieldtype: 'HTML',
					options: `<p>${__('Picked qty is less than ordered. Choose how to handle the shortfall.')}</p>`
				},
				{
					fieldtype: 'Select',
					fieldname: 'reason',
					label: __('Reason for Short Picking'),
					options: ['Damage', 'Stock Shortage', 'Expiry', 'Others'].join('\n'),
					reqd: 1
				},
				{
					fieldtype: 'Select',
					fieldname: 'action',
					label: __('Action'),
					options: actions.join('\n'),
					default: actions[0],
					reqd: 1
				},
				{
					fieldtype: 'Date',
					fieldname: 'future_dispatch_date',
					label: __('Future Dispatch Date (remaining qty)'),
					depends_on: "eval:doc.action=='Partial'",
					mandatory_depends_on: "eval:doc.action=='Partial'"
				},
				{
					fieldtype: 'HTML',
					options: `<p class="text-danger small">${__('Forced Close permanently closes the order at the dispatched qty — no further Pick List / Delivery Note can be created.')}</p>`
				}
			],
			primary_action_label: __('Submit Pick List'),
			primary_action(v) {
				if (v.action === 'Partial' && !v.future_dispatch_date) {
					frappe.msgprint(__('Set a Future Dispatch Date for the remaining qty.'));
					return;
				}
				if (v.action === 'Forced Close') {
					d.hide();
					frappe.confirm(
						__('Force Close permanently abandons the remaining qty. Continue?'),
						() => onConfirm({ short_pick_action: v.action, short_pick_reason: v.reason })
					);
					return;
				}
				d.hide();
				onConfirm({
					short_pick_action: v.action,
					short_pick_reason: v.reason,
					future_dispatch_date: v.future_dispatch_date
				});
			}
		});
		d.show();
	};

	// same header/items collection as Submit, but calls a server method that updates fields in place and skips doc.submit()
	page.save_pick_list_keep_draft = function() {
		if (!page.pick_list_name || page.pick_list_name === 'New Pick List') {
			frappe.msgprint(__('No draft to save yet — use "Save as Draft" instead.'));
			return;
		}
		let header_data = {
			custom_actual_box: page.main.find('[data-fieldname="custom_actual_box"]').val(),
			custom_sample_box: page.main.find('[data-fieldname="custom_sample_box"]').val(),
			custom_sample_weight: page.main.find('[data-fieldname="custom_sample_weight"]').val(),
			custom_total_box: page.main.find('[data-fieldname="custom_total_box"]').val(),
			custom_gross_weight: page.main.find('[data-fieldname="custom_gross_weight"]').val(),
			custom_total_unit: page.main.find('[data-fieldname="custom_total_unit"]').val(),
			custom_po_no: page.main.find('[data-fieldname="custom_po_no"]').val(),
			custom_transporter: page.main.find('[data-fieldname="custom_transporter"]').val(),
			custom_gate: page.main.find('[data-fieldname="custom_gate"]').val() || null,
			custom_qc_attended_by: page.main.find('[data-fieldname="custom_qc_attended_by"]').val(),
			custom_assigned_to: page.main.find('[data-fieldname="custom_assigned_to"]').val() || null,
			custom_dispatch_date: page.main.find('[data-fieldname="custom_dispatch_date"]').val() || null,
		};
		let items = [];
		page.main.find('.sku-table tbody tr').each(function() {
			let tr = $(this);
			items.push({
				name: tr.attr('data-name'),
				item_code: tr.find('[data-item-code]').attr('data-item-code'),
				qty: flt(tr.find('.qty-input').val()),
				custom_box: tr.find('.box-input').val(),
				custom_batch_code: tr.find('.batch-input').val(),
				mrp_batch: tr.attr('data-mrp-batch') || '',
				batch_no: "",
				custom_mfg_date: tr.find('.mfg-input').val(),
				custom_expiry_date: tr.find('.exp-input').val(),
				custom_remark: tr.find('.remark-input').val() || "",
			});
		});
		frappe.call({
			method: 'alpinos.alpinos_development.page.pick_list_entry.pick_list_entry.save_pick_list_keep_draft',
			args: { name: page.pick_list_name, header: header_data, items: items },
			freeze: true,
			freeze_message: __('Saving...'),
			callback: function(r) {
				if (!r.exc) {
					frappe.show_alert({ message: __('Saved'), indicator: 'green' }, 3);
					page.load_data();
				}
			}
		});
	};

	// docstatus=0 so the user can split/remove rows before final submit; after save we
	// navigate to the new draft URL so per-row action buttons become available
	page.save_pick_list_as_draft = function() {
		if (page.pick_list_name !== 'New Pick List') {
			frappe.show_alert({ message: __('Already saved.'), indicator: 'orange' });
			return;
		}
		if (!page.so_name) {
			frappe.msgprint(__('Sales Order context is missing — open this page from a Sales Order.'));
			return;
		}
		let header_data = {
			custom_actual_box: page.main.find('[data-fieldname="custom_actual_box"]').val(),
			custom_sample_box: page.main.find('[data-fieldname="custom_sample_box"]').val(),
			custom_sample_weight: page.main.find('[data-fieldname="custom_sample_weight"]').val(),
			custom_total_box: page.main.find('[data-fieldname="custom_total_box"]').val(),
			custom_gross_weight: page.main.find('[data-fieldname="custom_gross_weight"]').val(),
			custom_total_unit: page.main.find('[data-fieldname="custom_total_unit"]').val(),
			custom_po_no: page.main.find('[data-fieldname="custom_po_no"]').val(),
			custom_transporter: page.main.find('[data-fieldname="custom_transporter"]').val(),
			custom_gate: page.main.find('[data-fieldname="custom_gate"]').val() || null,
			custom_qc_attended_by: page.main.find('[data-fieldname="custom_qc_attended_by"]').val(),
			custom_assigned_to: page.main.find('[data-fieldname="custom_assigned_to"]').val() || null,
			custom_dispatch_date: page.main.find('[data-fieldname="custom_dispatch_date"]').val() || null,
		};
		let items = [];
		page.main.find('.sku-table tbody tr').each(function() {
			let tr = $(this);
			let table_name = tr.closest('table').attr('data-table-name');
			items.push({
				name: tr.attr('data-name'),
				item_code: tr.find('[data-item-code]').attr('data-item-code'),
				qty: flt(tr.find('.qty-input').val()),
				custom_sample_quantity: 0,
				custom_box: tr.find('.box-input').val(),
				custom_batch_code: tr.find('.batch-input').val(),
				mrp_batch: tr.attr('data-mrp-batch') || '',
				batch_no: "",
				custom_mfg_date: tr.find('.mfg-input').val(),
				custom_expiry_date: tr.find('.exp-input').val(),
				custom_source_table: table_name,
				custom_remark: tr.find('.remark-input').val() || "",
				is_client_extra: tr.attr('data-client-extra') === '1' ? 1 : 0,
				source_row: tr.attr('data-source-row') || null
			});
		});
		// the kept table rows (Changes(HP) #109) are not sent to the server
		let removed_rows = (page._pending_removals || []).map(({ _tr, _tbody, ...r }) => r);
		frappe.call({
			method: 'alpinos.alpinos_development.page.pick_list_entry.pick_list_entry.create_pick_list_as_draft',
			args: { so_name: page.so_name, header: header_data, items: items, removed_rows: removed_rows, remaining_only: page.remaining_only || 0 },
			freeze: true,
			freeze_message: __('Saving as draft...'),
			callback: function(r) {
				if (!r.exc && r.message) {
					frappe.show_alert({ message: __('Saved as draft.'), indicator: 'green' });
					frappe.set_route('pick_list_entry', r.message);
				}
			}
		});
	};
};

frappe.pages['pick_list_entry'].on_page_show = function(wrapper) {
	if (wrapper.page_instance) {
		let current_route_name = frappe.get_route()[1];
		if (!current_route_name) {
			wrapper.page_instance.main.html('<h3>No Pick List specified. Please go to a Sales Order and click "Pick List" -> "Create".</h3>');
			return;
		}
		wrapper.page_instance.pick_list_name = current_route_name;
		wrapper.page_instance.load_data();
	}
};