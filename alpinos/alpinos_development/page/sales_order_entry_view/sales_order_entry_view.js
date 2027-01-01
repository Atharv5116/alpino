// dims placeholder dashes/zeros so real figures read first — visual only, never hides a value
var ALP_DIM_RE = /^(?:—|-|0|0\.0+|₹\s*0(?:\.0+)?)$/;
function alpDimPlaceholderCells(root) {
	if (!root || !root.querySelectorAll) return;
	root.querySelectorAll('td').forEach((td) => {
		if (td.querySelector('button, input, img, a')) return;
		if (ALP_DIM_RE.test((td.textContent || '').trim())) td.classList.add('alp-dim');
	});
}

frappe.pages['sales-order-entry-view'].on_page_load = function (wrapper) {
	var page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __('Alpino Sales Order View'),
		single_column: true,
	});
	wrapper.__so_view_page = page;
	page.main.html(frappe.render_template('sales_order_entry_view'));
	wrapper.so_entry_view = new SalesOrderEntryView(page);
};

// Frappe caches custom pages, so on_page_load runs once — re-render + reload the order on
// every show or navigating back leaves a stale wrapper. setup_toolbar() is idempotent and
// the view binds no delegated container events, so nothing duplicates.
frappe.pages['sales-order-entry-view'].on_page_show = function (wrapper) {
	const page = wrapper.__so_view_page;
	if (!page) return;
	page.main.html(frappe.render_template('sales_order_entry_view'));
	wrapper.so_entry_view = new SalesOrderEntryView(page);
};

var SalesOrderEntryView = class {
	constructor(page) {
		this.page = page;
		this.wrapper = $(page.main);
		this._so_name = '';
		this.setup_toolbar();
		this.setup();
	}

	setup_toolbar() {
		// idempotent — clear existing buttons/menu first so the action bar never accumulates duplicates
		this.page.clear_inner_toolbar && this.page.clear_inner_toolbar();
		this.page.clear_menu && this.page.clear_menu();
		// Changes(HP) #68: a Sales Officer gets five plain buttons and nothing else
		this._officer = frappe.user.has_role('Sales Officer')
			&& !['Sales Manager', 'Sales Admin', 'System Manager'].some((r) => frappe.user.has_role(r));
		if (this._officer) {
			this.setup_officer_toolbar();
			return;
		}
		this.menu_print = this.page.add_menu_item(__('Print'), () => this.open_default_print_preview());
		this.menu_download_pdf = this.page.add_menu_item(__('Download PDF'), () => this.download_default_print_pdf());
		// E-com orders -> e-com list
		const goToList = () => frappe.set_route(
			this._channel === 'E-com' ? 'ecom-sales-order-entry-list' : 'sales-order-entry-list'
		);
		this.page.add_menu_item(__('Back to Sales Order List'), goToList);
		// server re-checks the role and that the order has an Invoice No, so safe to always offer
		const _acctRoles = ['Accounts User', 'Accounts Manager', 'System Manager'];
		if ((frappe.user_roles || []).some((r) => _acctRoles.indexOf(r) !== -1)) {
			this.page.add_menu_item(__('Resync Invoice PDF'), () => this.resync_invoice_pdf());
		}
		this.page.add_inner_button(__('Sales Order List'), goToList);
		this.btn_download_pdf = this.page.add_inner_button(__('Download PDF'), () => this.download_default_print_pdf(), __('PDF'));
		// fetches the customer PO PDF (named by 'PO No for PDF') from the folder in Alpino General Settings
		this.page.add_inner_button(__('Fetch PO PDF'), () => {
			const me = this;
			frappe.call({
				method: 'alpinos.po_pdf.fetch_po_pdf',
				args: { sales_order: me._so_name },
				freeze: true,
				freeze_message: __('Fetching PO PDF...'),
				callback: (r) => {
					if (r.message && r.message.file_url) {
						frappe.show_alert({ message: __('PO PDF attached: {0}', [r.message.file_name]), indicator: 'green' }, 5);
					}
				}
			});
		}, __('PDF'));
		// re-opens the entry form on the same draft (drafts only); only for users who can write Sales
		// Orders — view-only roles (Accounts User, Warehouse Manager) would otherwise see a dead-end button
		if (frappe.model.can_write('Sales Order')) {
			this.btn_edit_so = this.page.add_inner_button(__('Edit Order'), () => {
				if (this._channel === 'E-com') {
					frappe.route_options = { edit_eso: this._so_name };
					frappe.set_route('ecom-sales-order-entry');
				} else {
					frappe.route_options = { edit_so: this._so_name };
					frappe.set_route('sales-order-entry');
				}
			}, __('Order'));
			if (this.btn_edit_so) this.btn_edit_so.hide();
		}
		// saving creates a NEW order, so only offer to users who can create Sales Orders
		if (frappe.model.can_create('Sales Order')) {
			this.page.add_inner_button(__('Duplicate'), () => {
				if (this._channel === 'E-com') {
					frappe.route_options = { duplicate_eso: this._so_name };
					frappe.set_route('ecom-sales-order-entry');
				} else {
					frappe.route_options = { duplicate_so: this._so_name };
					frappe.set_route('sales-order-entry');
				}
			}, __('Order'));
		}
		// submitted orders only; server blocks with the linked Pick List / Delivery Note ID while active
		// Changes(HP) #100: a cancellation needs a reason, kept on the order (the server refuses a blank one)
		this.btn_cancel_so = this.page.add_inner_button(__('Cancel Order'), () => this.cancel_order_dialog(), __('Order'));
		if (this.btn_cancel_so) this.btn_cancel_so.hide();
		// Warehouse Admin/Manager only, early stages before a Pick List is submitted
		// Changes(HP) #21: a rejection needs a reason, which is kept on the order.
		this.btn_reject_so = this.page.add_inner_button(__('Reject Order'), () => {
			const me = this;
			const d = new frappe.ui.Dialog({
				title: __('Reject Sales Order {0}', [me._so_name]),
				fields: [
					{
						fieldname: 'reason', fieldtype: 'Small Text', label: __('Reason for Rejection'), reqd: 1,
						description: __('Saved on the Sales Order. The order is marked Rejected and cannot be reopened.'),
					},
				],
				primary_action_label: __('Reject'),
				primary_action(v) {
					const reason = (v.reason || '').trim();
					if (!reason) {
						frappe.msgprint(__('Enter the reason for rejection.'));
						return;
					}
					frappe.call({
						method: 'alpinos.workflow_engine.reject_sales_order',
						args: { sales_order: me._so_name, reason: reason },
						freeze: true,
						freeze_message: __('Rejecting...'),
						callback: (r) => {
							if (r.exc) return;
							d.hide();
							frappe.show_alert({ message: __('Sales Order rejected'), indicator: 'red' });
							me.load_order(me._so_name);
						},
					});
				},
			});
			d.show();
		}, __('Order'));
		if (this.btn_reject_so) this.btn_reject_so.hide();
		this.btn_future_dispatch = this.page.add_inner_button(
			__('Mark as Future Dispatch'),
			() => this.do_future_dispatch(),
			__('Order')
		);
		if (this.btn_future_dispatch) this.btn_future_dispatch.hide();
		this.btn_force_close = this.page.add_inner_button(
			__('Force Close Order'),
			() => this.do_force_close(),
			__('Order')
		);
		if (this.btn_force_close) this.btn_force_close.hide();
	}

	/** Changes(HP) #68: Download Sales Order, Edit, Duplicate, Sales Order List, Cancel (red). */
	setup_officer_toolbar() {
		const goToList = () => frappe.set_route(
			this._channel === 'E-com' ? 'ecom-sales-order-entry-list' : 'sales-order-entry-list'
		);
		this.menu_print = this.page.add_menu_item(__('Print'), () => this.open_default_print_preview());
		this.btn_download_pdf = this.page.add_inner_button(__('Download Sales Order'), () => this.download_default_print_pdf());
		this.btn_edit_so = this.page.add_inner_button(__('Edit'), () => {
			frappe.route_options = { edit_so: this._so_name };
			frappe.set_route('sales-order-entry');
		});
		if (this.btn_edit_so) this.btn_edit_so.hide();
		this.page.add_inner_button(__('Duplicate'), () => {
			frappe.route_options = { duplicate_so: this._so_name };
			frappe.set_route('sales-order-entry');
		});
		this.page.add_inner_button(__('Sales Order List'), goToList);
		this.btn_cancel_so = this.page.add_inner_button(__('Cancel Sales Order'), () => this.cancel_order_dialog());
		if (this.btn_cancel_so) {
			this.btn_cancel_so.removeClass('btn-default btn-secondary').addClass('btn-danger');
			this.btn_cancel_so.hide();
		}
	}

	/** Changes(HP) #67 / #100: a Draft is cancelled with the draft cancel, a submitted order
	 * with cancel_document; both need a reason. The server decides who may. */
	cancel_order_dialog() {
		const me = this;
		const draft = cint(me._docstatus) === 0;
		const d = new frappe.ui.Dialog({
			title: __('Cancel Sales Order {0}', [me._so_name]),
			fields: [{ fieldtype: 'Small Text', fieldname: 'reason', label: __('Reason for Cancellation'), reqd: 1 }],
			primary_action_label: __('Cancel Order'),
			primary_action(values) {
				const reason = (values.reason || '').trim();
				if (!reason) {
					frappe.msgprint(__('Please enter a reason for cancellation.'));
					return;
				}
				d.hide();
				frappe.call({
					method: draft ? 'alpinos.sales_order_actions.cancel_draft_sales_order' : 'alpinos.workflow_engine.cancel_document',
					args: draft
						? { sales_order: me._so_name, reason: reason }
						: { doctype: 'Sales Order', name: me._so_name, reason: reason },
					freeze: true,
					freeze_message: __('Cancelling...'),
					callback: (r) => {
						if (r.exc) return;
						frappe.show_alert({ message: __('Sales Order cancelled'), indicator: 'red' });
						me.load_order(me._so_name);
					},
				});
			},
		});
		d.show();
	}

	_has_any_role(roles) {
		const mine = frappe.user_roles || [];
		return roles.some((r) => mine.includes(r));
	}

	/** Primary "next stage" button + at most one secondary button + status badge; folds in Pick List create/continue logic. */
	update_actions() {
		this.page.clear_primary_action();
		if (this.btn_future_dispatch) this.btn_future_dispatch.hide();
		this.page.remove_inner_button(__('Create'), __('Pick List'));
		this.page.remove_inner_button(__('Edit'), __('Pick List'));
		if (!this._so_name) return;
		const me = this;
		const plStatus = new Promise((resolve) => {
			frappe.call({
				method: 'alpinos.sales_order_api.get_so_pick_list_status',
				args: { sales_order: this._so_name },
				callback: (r) => resolve(r.message || {}),
			});
		});
		Promise.all([
			frappe.db.get_value('Sales Order', this._so_name, ['custom_workflow_status', 'docstatus']),
			plStatus,
		]).then(([sv, pl]) => {
			const status = (sv && sv.message && sv.message.custom_workflow_status) || '';
			const docstatus = cint(sv && sv.message && sv.message.docstatus);
			if (me.btn_edit_so) {
				if (docstatus === 0 && status !== 'Cancelled') me.btn_edit_so.show();
				else me.btn_edit_so.hide();
			}
			me._docstatus = docstatus;
			if (me.btn_cancel_so) {
				const can_cancel = frappe.model.can_cancel && frappe.model.can_cancel('Sales Order');
				// Changes(HP) #67: a Draft can be cancelled too (assigned Sales Officer, the Buyer's
				// POCs, managers; the server decides)
				const draft_ok = docstatus === 0 && status !== 'Cancelled' && frappe.model.can_write('Sales Order');
				const submitted_ok = docstatus === 1 && status !== 'Cancelled' && can_cancel && !me._officer;
				if (draft_ok || submitted_ok) me.btn_cancel_so.show();
				else me.btn_cancel_so.hide();
			}
			const colorMap = {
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
				Rejected: 'red',
				'Only Invoice': 'purple', // Changes(HP) #108
			};
			if (status && me.page.set_indicator) {
				me.page.set_indicator(status, colorMap[status] || 'gray');
			} else if (me.page.clear_indicator) {
				me.page.clear_indicator();
			}

			// Changes(HP) #103: a Rejected or Cancelled order takes no further action except
			// Duplicate (PDF, print and the list stay, they change nothing).
			if (['Rejected', 'Cancelled'].includes(status) || docstatus === 2) {
				[me.btn_edit_so, me.btn_cancel_so, me.btn_reject_so, me.btn_force_close, me.btn_future_dispatch]
					.forEach((b) => b && b.hide());
				me.page.clear_primary_action();
				return;
			}

			const isWarehouse = me._has_any_role(['Warehouse Admin', 'Warehouse Manager', 'System Manager']);
			// E-Commerce roles are the sales side for E-com orders; server re-checks permission, this only affects visibility
			const isSales = me._has_any_role([
				'Sales Admin', 'Sales Manager', 'System Manager',
				'E-Commerce Admin', 'E-Commerce Manager', 'E-Commerce Coordinator',
			]);

			const terminal = ['Completed', 'Forced Completed', 'Cancelled'].includes(status);
			if (me.btn_force_close) {
				const can_force = isWarehouse && docstatus === 1 && !terminal &&
					!cint(pl.force_closed) && cint(pl.has_pick_list) && cint(pl.has_remaining_qty);
				if (can_force) me.btn_force_close.show();
				else me.btn_force_close.hide();
			}

			// server re-checks the stage + submitted-PL guard
			if (me.btn_reject_so) {
				const _rejectable = [
					'Warehouse Approval Pending', 'Future Dispatch', "Today's Dispatch",
					'Warehouse Approved', 'Picking In Progress', 'Sticker Pending', 'Submission Pending',
				].includes(status);
				if (isWarehouse && docstatus === 1 && _rejectable) me.btn_reject_so.show();
				else me.btn_reject_so.hide();
			}
			// Change & Cancellation Requests: the request context may have arrived first
			if (me._request_ctx_name === me._so_name) me._apply_request_lock(me._request_ctx);

			if (status === 'Draft' && isSales) {
				// Sections 7 and 11 of the 03-10-2026 changes: a Sales Officer builds the
				// order but the Buyer's Primary or Secondary POC submits it. The server
				// decides, because authority depends on the Buyer rather than the role.
				frappe.call({
					method: 'alpinos.sales_order_authority.submit_authority',
					args: { sales_order: me._so_name },
					callback(r) {
						const a = r.message || {};
						if (cint(a.can_submit)) {
							// Changes(HP) #117: same action and workflow, only the label differs for an
							// Only Invoice order (it skips the warehouse)
							const label = me._only_invoice ? __('Submit Order') : __('Send for Warehouse Approval');
							me.page.set_primary_action(label, () => me.do_submit_order());
						} else if (a.reason) {
							// Say who does submit it, rather than leaving a dead screen.
							me.page.clear_primary_action();
							me.page.set_indicator(__('Awaiting POC submission'), 'orange');
						}
					},
				});
			} else if (status === 'Warehouse Approval Pending' && isWarehouse) {
				me.page.set_primary_action(__('Approve Order'), () => me.do_approve());
			} else if (
				['Future Dispatch', "Today's Dispatch", 'Warehouse Approved'].includes(status) &&
				isWarehouse
			) {
				if (pl.has_draft) {
					me.page.set_primary_action(__('Continue Pick List'), () =>
						frappe.set_route('pick_list_entry', pl.draft_name)
					);
				} else if (!pl.has_pick_list) {
					me.page.set_primary_action(__('Create Pick List'), () => {
						// stash in the same sessionStorage key the entry page falls back to, so a re-navigation
						// (route_options dropped) never resolves a stale, previously-created Pick List's SO
						try {
							sessionStorage.setItem('alpinos_pick_list_entry_so_name', me._so_name);
							sessionStorage.setItem('alpinos_pick_list_entry_remaining_only', '0');
						} catch (e) {}
						frappe.route_options = { so_name: me._so_name };
						frappe.set_route('pick_list_entry', 'New Pick List');
					});
				}
			} else if (status === 'Dispatched' && isSales) {
				me.page.set_primary_action(__('Mark Delivered'), () => me.do_mark_delivered());
			} else if (status === 'Forced Dispatched' && isSales) {
				me.page.set_primary_action(__('Confirm Forced Delivery'), () => me.do_confirm_forced());
			} else if (
				['Partial Dispatched', 'Partial Delivery Note Created', 'Partial Ready For Dispatch'].includes(status) &&
				isWarehouse
			) {
				// continue an in-progress round, or start a Pick List for the outstanding qty
				if (pl.has_draft) {
					me.page.set_primary_action(__('Continue Pick List'), () =>
						frappe.set_route('pick_list_entry', pl.draft_name)
					);
				} else if (!cint(pl.force_closed) && cint(pl.partial_order_allowed) && cint(pl.has_remaining_qty)) {
					me.page.set_primary_action(__('Create PL for Remaining Qty'), () => {
						try {
							sessionStorage.setItem('alpinos_pick_list_entry_so_name', me._so_name);
							sessionStorage.setItem('alpinos_pick_list_entry_remaining_only', '1');
						} catch (e) {}
						frappe.route_options = { so_name: me._so_name, remaining_only: 1 };
						frappe.set_route('pick_list_entry', 'New Pick List');
					});
				}
			} else if (pl.has_draft && isWarehouse) {
				me.page.set_primary_action(__('Continue Pick List'), () =>
					frappe.set_route('pick_list_entry', pl.draft_name)
				);
			}

			if (
				me.btn_future_dispatch &&
				isWarehouse &&
				['Warehouse Approval Pending', 'Future Dispatch', "Today's Dispatch"].includes(status)
			) {
				me.btn_future_dispatch.text(
					['Future Dispatch', "Today's Dispatch"].includes(status)
						? __('Update Dispatch Date')
						: __('Mark as Future Dispatch')
				);
				me.btn_future_dispatch.show();
			}
		});
	}

	do_submit_order() {
		if (!this._so_name) return;
		const me = this;
		// Changes(HP) #117: an Only Invoice order goes to the Accounts Format Report, not to the
		// warehouse, so its confirmation does not mention warehouse approval
		const only_invoice = !!this._only_invoice;
		frappe.confirm(
			only_invoice
				? __('Submit this Sales Order? It becomes read-only after this.')
				: __('Submit this Sales Order for warehouse approval? It becomes read-only after this.'),
			() => {
				frappe.call({
					method: 'alpinos.workflow_engine.submit_sales_order',
					args: { sales_order: me._so_name },
					freeze: true,
					freeze_message: __('Submitting...'),
					callback(r) {
						if (r.exc) return;
						frappe.show_alert({
							message: only_invoice ? __('Sales Order submitted') : __('Sent for Warehouse Approval'),
							indicator: 'green',
						});
						me.load_order(me._so_name);
					},
				});
			}
		);
	}

	do_future_dispatch() {
		if (!this._so_name) return;
		const me = this;
		frappe.db
			.get_value('Sales Order', this._so_name, [
				'custom_expected_dispatch_date',
				'custom_dispatch_date',
			])
			.then((r) => {
				const m = (r && r.message) || {};
				const default_date = m.custom_expected_dispatch_date || m.custom_dispatch_date || '';
				frappe.prompt(
					[
						{
							fieldname: 'expected_date',
							fieldtype: 'Date',
							label: __('Expected Dispatch Date'),
							reqd: 1,
							default: default_date,
						},
					],
					(values) => {
						frappe.call({
							method: 'alpinos.workflow_engine.mark_future_dispatch',
							args: { sales_order: me._so_name, expected_date: values.expected_date },
							freeze: true,
							callback(rr) {
								if (rr.exc) return;
								frappe.show_alert({ message: __('Marked as Future Dispatch'), indicator: 'orange' });
								me.load_order(me._so_name);
							},
						});
					},
					__('Future Dispatch'),
					__('Confirm')
				);
			});
	}

	do_approve() {
		if (!this._so_name) return;
		const me = this;
		frappe.confirm(__('Approve this order and move it into the dispatch queue?'), () => {
			frappe.call({
				method: 'alpinos.workflow_engine.approve_sales_order',
				args: { sales_order: me._so_name },
				freeze: true,
				freeze_message: __('Approving...'),
				callback(r) {
					if (r.exc) return;
					const st = (r.message && r.message.status) || '';
					frappe.show_alert({ message: __('Order approved → {0}', [st]), indicator: 'green' });
					me.load_order(me._so_name);
				},
			});
		});
	}

	do_mark_delivered() {
		if (!this._so_name) return;
		const me = this;
		frappe.confirm(__('Confirm delivery received by customer and mark this order Completed?'), () => {
			frappe.call({
				method: 'alpinos.workflow_engine.mark_delivered',
				args: { sales_order: me._so_name },
				freeze: true,
				callback(r) {
					if (r.exc) return;
					frappe.show_alert({ message: __('Order marked Completed'), indicator: 'green' });
					me.load_order(me._so_name);
				},
			});
		});
	}

	do_force_close() {
		if (!this._so_name) return;
		const me = this;
		const d = new frappe.ui.Dialog({
			title: __('Force Close Order'),
			fields: [
				{
					fieldtype: 'HTML',
					options: `<p class="text-danger"><b>${__('Warning:')}</b> ${__(
						'This permanently closes the order at the qty already dispatched. The remaining qty is abandoned and no further Pick List / Delivery Note can be created. This cannot be undone.'
					)}</p>`,
				},
				{
					fieldtype: 'Select',
					fieldname: 'reason',
					label: __('Reason for Force Close'),
					options: ['Damage', 'Stock Shortage', 'Expiry', 'Others'].join('\n'),
					reqd: 1,
				},
			],
			primary_action_label: __('Force Close'),
			primary_action(values) {
				frappe.call({
					method: 'alpinos.forced_close.force_close_sales_order',
					args: { sales_order: me._so_name, reason: values.reason },
					freeze: true,
					freeze_message: __('Force closing...'),
					callback(r) {
						if (r.exc) return;
						d.hide();
						frappe.show_alert({ message: __('Order Force Closed'), indicator: 'red' });
						me.load_order(me._so_name);
					},
				});
			},
		});
		d.show();
	}

	do_confirm_forced() {
		if (!this._so_name) return;
		const me = this;
		frappe.confirm(__('Confirm delivery and mark this force-closed order as Forced Completed?'), () => {
			frappe.call({
				method: 'alpinos.forced_close.confirm_forced_completion',
				args: { sales_order: me._so_name },
				freeze: true,
				callback(r) {
					if (r.exc) return;
					frappe.show_alert({ message: __('Order marked Forced Completed'), indicator: 'green' });
					me.load_order(me._so_name);
				},
			});
		});
	}

	_ensure_loaded_name() {
		if (!this._so_name) {
			frappe.msgprint(__('Open a Sales Order first.'));
			return false;
		}
		if (!frappe.model.can_print('Sales Order')) {
			frappe.msgprint(__('You do not have permission to print Sales Orders.'));
			return false;
		}
		return true;
	}

	open_default_print_preview() {
		if (!this._ensure_loaded_name()) return;
		frappe.set_route('print', 'Sales Order', this._so_name);
	}

	download_default_print_pdf() {
		if (!this._ensure_loaded_name()) return;

		frappe.model.with_doctype('Sales Order', () => {
			const meta = frappe.get_meta('Sales Order');
			const format_name = (meta.default_print_format || '').trim() || 'Standard';

			const open_wk = () => {
				const url =
					'/api/method/frappe.utils.print_format.download_pdf?' +
					'doctype=' +
					encodeURIComponent('Sales Order') +
					'&name=' +
					encodeURIComponent(this._so_name) +
					'&format=' +
					encodeURIComponent(format_name) +
					'&no_letterhead=0';
				const w = window.open(frappe.urllib.get_full_url(url));
				if (!w) frappe.msgprint(__('Please allow pop-ups to download the PDF.'));
			};

			frappe.db.get_value('Print Format', format_name, 'print_format_builder_beta').then((r) => {
				const beta = r.message && r.message.print_format_builder_beta;
				if (cint(beta)) {
					const params = new URLSearchParams({
						doctype: 'Sales Order',
						name: this._so_name,
						print_format: format_name,
						letterhead: '',
					});
					const w = window.open(
						frappe.urllib.get_full_url(
							'/api/method/frappe.utils.weasyprint.download_pdf?' + params.toString()
						)
					);
					if (!w) frappe.msgprint(__('Please allow pop-ups to download the PDF.'));
				} else {
					open_wk();
				}
			});
		});
	}

	resync_invoice_pdf() {
		const me = this;
		frappe.confirm(
			__('Remove the current invoice PDF (if any) and re-fetch it from Drive by Invoice No?'),
			() => {
				frappe.call({
					method: 'alpinos.invoice_sync.resync_invoice_pdf',
					args: { sales_order: me._so_name },
					freeze: true,
					freeze_message: __('Re-syncing invoice PDF...'),
					callback: (r) => {
						const m = r.message || {};
						if (m.ok) {
							frappe.show_alert({ message: m.message || __('Invoice PDF re-synced.'), indicator: 'green' }, 6);
						} else if (m.message) {
							frappe.msgprint(m.message);
						}
					},
				});
			}
		);
	}

	setup() {
		const so_name = this._resolve_sales_order_name();
		if (!so_name) {
			this._ask_for_order();
			return;
		}
		this.load_order(so_name);
	}

	_resolve_sales_order_name() {
		const ro = frappe.route_options || {};
		let so_name = ro.sales_order || ro.name || '';
		if (!so_name && frappe.urllib && frappe.urllib.get_arg) {
			so_name = frappe.urllib.get_arg('sales_order') || '';
		}
		const r = frappe.get_route() || [];
		const slug = 'sales-order-entry-view';
		if (!so_name && r.length >= 2 && String(r[0]).toLowerCase() === slug) {
			so_name = r[1] || '';
		}
		return String(so_name || '').trim();
	}

	sync_from_route() {
		// always re-fetch — editing lands back on the SAME order name, so a "skip if unchanged"
		// guard would leave stale data on screen
		const so_name = this._resolve_sales_order_name();
		if (so_name) {
			// first open freezes; later re-shows refresh silently so navigating back doesn't flash a loading overlay
			this.load_order(so_name, { silent: !!this._loaded_once });
			this._loaded_once = true;
		}
	}

	_ask_for_order() {
		frappe.prompt(
			[
				{
					fieldname: 'sales_order',
					label: __('Sales Order'),
					fieldtype: 'Link',
					options: 'Sales Order',
					reqd: 1,
				},
			],
			(v) => this.load_order(v.sales_order),
			__('Open Sales Order View'),
			__('Open')
		);
	}

	load_order(name, opts = {}) {
		this._so_name = name;
		frappe.call({
			method: 'alpinos.sales_order_api.get_sales_order_entry_view_payload',
			args: { sales_order: name },
			freeze: !opts.silent,
			freeze_message: __('Loading Sales Order...'),
			callback: (r) => {
				if (r.exc) {
					frappe.msgprint({ title: __('Error'), indicator: 'red', message: r.exc });
					return;
				}
				if (!r.message) {
					frappe.msgprint(__('Could not load Sales Order data.'));
					return;
				}
				// #26 Order Id first so it stays visible beside the status badge (long title truncated it away)
				this.page.set_title(name);
				// drives where Edit/Duplicate route (offline vs e-com entry)
				this._channel = r.message.channel || '';
				this.render(r.message);
				alpDimPlaceholderCells(this.wrapper && this.wrapper[0]);
				this._mount_order_requests(name);
			},
		});
	}

	/** Change & Cancellation Requests: lock message, open requests, Raise Request, Change Logs. */
	_mount_order_requests(name) {
		if (!(window.alpinos && alpinos.order_requests && alpinos.order_requests.mount)) return;
		if (this._request_ctx_name !== name) this._request_ctx = null;
		alpinos.order_requests.mount(this.page, 'Sales Order', name, {
			$container: this.wrapper,
			reload: () => this.load_order(name, { silent: true }),
			on_context: (ctx) => {
				this._request_ctx = ctx;
				this._request_ctx_name = name;
				this._apply_request_lock(ctx);
			},
			change_mode: this._change_mode(name),
			// spec 9.4: Sales Order PDF and Print (the customer's PO PDF stays available)
			download_buttons: () => [
				this.btn_download_pdf,
				this.menu_print,
				this.menu_download_pdf,
				alpinos.order_requests.menu_links(this.page, [`${__('PDF')} > ${__('Download PDF')}`, __('Download Sales Order')]),
			],
		});
	}

	/** Change Request mode (spec 4.2, 4.3): Shipping Address, Customer's Purchase Order, Cash
	 * Discount % and, per order item, Flat Discount %, Selling Price, Additional Discount % and
	 * Offer Discount % become inputs. Everything else of the view stays as it is; the calculated
	 * values come from the server's preview. */
	_change_mode(name) {
		const NSo = alpinos.order_requests;
		return {
			note: () => __('Change either Flat Discount % or Selling Price on a row; the other one is recalculated.'),
			enter: () => NSo.load_doc('Sales Order', name).then((doc) => this._cr_enter(name, doc)),
			collect: () => {
				const c = NSo.cr_collect(this.wrapper);
				const items = Object.keys(c.rows).map((row) => Object.assign({ name: row }, c.rows[row]));
				return { header: c.header, items };
			},
			leave: () => this.load_order(name, { silent: true }),
		};
	}

	_cr_enter(name, doc) {
		const NSo = alpinos.order_requests;
		const w = this.wrapper;
		if (this._so_name !== name) {
			return Promise.reject({ message: __('Open the Sales Order again and retry.') });
		}
		// the view's rows are the order's items in the same order
		const items = doc.items || [];
		const $rows = w.find('.v-items tbody tr[data-idx]');
		const same_rows = $rows.length === items.length
			&& $rows.toArray().every((tr, i) => String($(tr).attr('data-item') || '') === String(items[i].item_code || ''));
		if (!same_rows) {
			return Promise.reject({ message: __('This Sales Order has changed since the page was opened. Reload the page and try again.') });
		}

		w.find('.v-po-no').html(NSo.cr_input({ f: 'po_no', type: 'Data', cur: doc.po_no || '', width: 180 }));

		// the existing address choices of the order's customer
		const ship_cur = doc.shipping_address_name || '';
		const $ship = w.find('.v-shipping');
		const ship_label = $ship.text().trim() || ship_cur;
		$ship.html(NSo.cr_select({ f: 'shipping_address_name', cur: ship_cur, options: [{ value: ship_cur, label: ship_label }] }));
		NSo.shipping_options(doc).then((opts) => {
			const $sel = w.find('select.ocr-cr-in[data-f="shipping_address_name"]');
			if (!$sel.length) return;
			const keep = $sel.val();
			if (!opts.some((o) => o.value === ship_cur)) opts.unshift({ value: ship_cur, label: ship_label });
			$sel.html(opts.map((o) => `<option value="${this._esc(o.value)}">${this._esc(o.label)}</option>`).join(''));
			$sel.val(keep);
		});

		$rows.each((i, tr) => {
			const it = items[i];
			const $tr = $(tr);
			[
				['.v-sp', 'custom_selling_price'],
				['.v-fd', 'custom_flat_discount'],
				['.v-of', 'custom_offer'],
				['.v-ad', 'custom_additional_discount'],
			].forEach(([sel, f]) => {
				$tr.find(sel).html(NSo.cr_input({ f, type: 'Float', cur: it[f], row: it.name, width: 90 }));
			});
		});
		// Flat Discount % and Selling Price follow each other: only the one edited last is sent
		w.off('input.ocrcr').on('input.ocrcr', '.v-items .ocr-cr-in', function () {
			const other = { custom_flat_discount: 'custom_selling_price', custom_selling_price: 'custom_flat_discount' }[$(this).attr('data-f')];
			if (!other) return;
			const $o = $(this).closest('tr').find(`.ocr-cr-in[data-f="${other}"]`);
			$o.val($o.attr('data-cur')).removeClass('ocr-cr-changed');
		});

		w.find('.sec-cash-disc').show();
		w.find('.v-cash-disc-pct').html(NSo.cr_input({ f: 'custom_cash_discount', type: 'Float', cur: doc.custom_cash_discount, width: 110 }));
	}

	/** A controlled order is changed or cancelled only through a request: its own edit and
	 * cancel actions are not offered (the server refuses them anyway). */
	_apply_request_lock(ctx) {
		if (!ctx || !ctx.stage || ctx.stage === 'Existing Workflow') return;
		[this.btn_edit_so, this.btn_cancel_so, this.btn_reject_so].forEach((b) => b && b.hide());
	}

	_has(parent, key) {
		return parent && Object.prototype.hasOwnProperty.call(parent, key);
	}

	_esc(s) {
		return frappe.utils.escape_html(s == null ? '' : String(s));
	}

	_plain_text(s) {
		if (s == null || s === '') return '';
		const t = document.createElement('textarea');
		t.innerHTML = String(s);
		return t.value;
	}

	_address_plain(html) {
		if (html == null || html === '') return '';
		let s = String(html)
			.replace(/<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script>/gi, '')
			.replace(/<\/?(p|div|li|tr|table|tbody|thead|h[1-6])[^>]*>/gi, '\n')
			.replace(/<br\s*\/?>/gi, '\n');
		const el = document.createElement('div');
		el.innerHTML = s;
		return (el.textContent || '')
			.replace(/\r\n/g, '\n')
			.replace(/[ \t]+\n/g, '\n')
			.replace(/\n{3,}/g, '\n\n')
			.trim();
	}

	_fmt_date(parent, key) {
		if (!this._has(parent, key)) return '—';
		const v = parent[key];
		if (!v) return '—';
		try {
			return frappe.datetime.str_to_user(v);
		} catch (e) {
			return this._esc(v);
		}
	}

	_fmt_num(parent, key, as_currency) {
		if (!this._has(parent, key)) return '—';
		const v = parent[key];
		if (v === '' || v === null || v === undefined) return '—';
		const n = flt(v);
		if (as_currency) {
			const cur = parent.currency || frappe.boot?.sysdefaults?.currency;
			return format_currency(n, cur);
		}
		return String(n);
	}

	_set_kv_row(parent, key, $td) {
		if (!this._has(parent, key)) {
			$td.closest('tr').hide();
			return;
		}
		$td.closest('tr').show();
	}

	render_activity_trail() {
		if (!this._so_name) return;
		const me = this;
		frappe.call({
			method: 'alpinos.sales_order_trail.get_activity_trail',
			args: { sales_order: this._so_name },
			callback(r) {
				const rows = r.message || [];
				const sec = me.wrapper.find('.sec-activity-trail');
				const tb = me.wrapper.find('.v-activity-trail tbody').empty();
				sec.show();
				if (!rows.length) {
					tb.append(
						`<tr><td colspan="8" class="text-muted text-center">${__(
							'Nothing recorded for this Sales Order yet.'
						)}</td></tr>`
					);
					return;
				}
				rows.forEach((d) => {
					tb.append(`<tr>
						<td>${me._esc(frappe.datetime.str_to_user(d.changed_on) || d.changed_on || '')}</td>
						<td>${me._esc(d.changed_by_name || d.changed_by || '')}</td>
						<td>${me._esc(d.user_role || '—')}</td>
						<td>${me._esc(d.action || '—')}</td>
						<td>${me._esc(d.field_label || '—')}</td>
						<td>${me._esc(d.item_code || '—')}</td>
						<td>${me._esc(d.previous_value || '—')}</td>
						<td>${me._esc(d.new_value || '—')}</td>
					</tr>`);
					if (d.reason) {
						tb.append(`<tr><td colspan="8" class="text-muted" style="padding-left:18px;">
							${__('Reason')}: ${me._esc(d.reason)}</td></tr>`);
					}
				});
			},
		});
	}

	render_previous_orders() {
		if (!this._so_name) return;
		const me = this;
		frappe.call({
			method: 'alpinos.sales_order_trail.get_previous_sales_orders',
			args: { sales_order: this._so_name },
			callback(r) {
				const rows = r.message || [];
				const sec = me.wrapper.find('.sec-previous-orders');
				const tb = me.wrapper.find('.v-previous-orders tbody').empty();
				if (!rows.length) {
					sec.hide();
					return;
				}
				sec.show();
				rows.forEach((d) => {
					// The ID opens that order's own view page, per section 20.
					const link = `<a href="#" class="v-prev-so-link" data-so="${me._esc(d.name)}">${me._esc(d.name)}</a>`;
					tb.append(`<tr>
						<td>${link}</td>
						<td>${me._esc(frappe.datetime.str_to_user(d.transaction_date) || '')}</td>
						<td class="text-right">${format_currency(d.grand_total || 0)}</td>
						<td>${me._esc(d.status || '—')}</td>
						<td>${me._esc(d.created_by_name || d.owner || '—')}</td>
					</tr>`);
				});
				tb.find('.v-prev-so-link').on('click', function (e) {
					e.preventDefault();
					frappe.set_route('sales-order-entry-view', $(this).data('so'));
				});
			},
		});
	}

	/** Changes(HP) #21 / #100: a rejected or cancelled order shows why, who did it and when, on top. */
	render_status_note(p) {
		const w = this.wrapper;
		w.find('.alp-status-note').remove();
		let title, reason, by, on;
		if (p.custom_workflow_status === 'Rejected') {
			[title, reason, by, on] = [__('Rejected'), p.custom_rejection_reason, p.custom_rejected_by, p.custom_rejected_on];
		} else if (p.custom_workflow_status === 'Cancelled' || p.custom_cancellation_reason) {
			[title, reason, by, on] = [__('Cancelled'), p.custom_cancellation_reason, p.custom_cancelled_by, p.custom_cancelled_on];
		} else {
			return;
		}
		const who = [by ? frappe.user.full_name(by) : '', on ? frappe.datetime.str_to_user(on) : ''].filter(Boolean).join(', ');
		$(`<div class="alp-status-note alert alert-danger" style="margin:0 0 12px;">
			<strong>${title}</strong>${who ? ` <span class="text-muted">(${this._esc(who)})</span>` : ''}<br>
			${__('Reason')}: ${reason ? this._esc(reason) : __('No reason was recorded.')}
		</div>`).prependTo(w);
	}

	render(payload) {
		const p = payload.parent || {};
		const w = this.wrapper;
		const currency = p.currency || frappe.boot?.sysdefaults?.currency || '';

		// Changes(HP) #117: an Only Invoice order is submitted with "Submit Order"
		this._only_invoice = cint(p.custom_only_invoice);
		this.update_actions();
		this.render_status_note(p);
		// Sections 16-21: what happened inside THIS order, and -- separately -- which other
		// orders exist for the Buyer. The document is explicit that the two stay apart.
		this.render_activity_trail();
		this.render_previous_orders();

		// Changes(HP) #64: "Name (Buyer ID)"
		w.find('.v-customer-name').text(
			this._has(p, 'customer_name')
				? alpinos.buyer_id.label(this._plain_text(p.customer_name), p.custom_offline_buyer_master)
				: '—'
		);
		w.find('.v-order-type').text(this._has(p, 'order_type') ? this._plain_text(p.order_type) : '—');
		w.find('.v-site-name').text(
			this._has(p, 'custom_site_name') && p.custom_site_name ? this._plain_text(p.custom_site_name) : '—'
		);
		// E-com orders store billing/shipping as free text, not ERPNext Address records — prefer
		// that so the entered/fetched address shows instead of the customer's auto-linked default
		const billing_txt = (this._has(p, 'custom_billing_address_text') && p.custom_billing_address_text)
			? p.custom_billing_address_text
			: (this._has(p, 'address_display') ? this._address_plain(p.address_display) : '—');
		const shipping_txt = (this._has(p, 'custom_shipping_address_text') && p.custom_shipping_address_text)
			? p.custom_shipping_address_text
			: (this._has(p, 'shipping_address') ? this._address_plain(p.shipping_address) : '—');
		w.find('.v-billing').text(billing_txt);
		w.find('.v-shipping').text(shipping_txt);
		w.find('.v-date').text(this._fmt_date(p, 'transaction_date'));
		w.find('.v-po-no').text(this._has(p, 'po_no') ? this._plain_text(p.po_no) : '—');
		// #24 `parent` carries the real fieldname custom_billing_gstin, not a derived billing_gstin key
		w.find('.v-tax-id').text(
			(this._has(p, 'custom_billing_gstin') && p.custom_billing_gstin) ? this._plain_text(p.custom_billing_gstin)
			: (this._has(p, 'tax_id') ? this._plain_text(p.tax_id) : '—')
		);
		w.find('.v-dispatch-date').text(this._fmt_date(p, 'custom_dispatch_date'));
		w.find('.v-delivery-date').text(this._fmt_date(p, 'delivery_date'));
		w.find('.v-created-by').text(this._plain_text(p.owner_full_name || p.owner || '—'));
		// Changes(HP) #144: the Quotation ID, a link that opens the Quotation page in a new tab.
		// Offline orders only: an e-com order never comes from a Quotation.
		const quotation = p.custom_quotation
			|| ((payload.items || []).find((it) => it.prevdoc_docname) || {}).prevdoc_docname || '';
		const $quotation = w.find('.v-quotation');
		if (quotation) {
			$quotation.html(
				`<a href="/desk/quotation-entry/${encodeURIComponent(quotation)}" target="_blank" rel="noopener noreferrer">${this._esc(quotation)}</a>`
			);
		} else {
			$quotation.text('—');
		}
		w.find('.v-quotation-row').toggle((this._channel || '') !== 'E-com');
		w.find('.v-created-on').text(
			this._has(p, 'creation') && p.creation ? frappe.datetime.str_to_user(p.creation) : '—'
		);

		if ((this._channel || '') === 'E-com') {
			const yn = (v) => (cint(v) ? 'Yes' : 'No');
			// one span per flag so each "Label: Yes/No" pair wraps as a unit on narrow screens
			const flag = (label, v) => `<span class="v-ecom-flag">${label}: ${yn(v)}</span>`;
			w.find('.v-ecom-flags').html(
				flag('Appointment Required', p.custom_appointment_required) +
				flag('GRN Available', p.custom_grn_available) +
				flag('Partial Order Allowed', p.custom_partial_order_allowed) +
				flag('GST-Exclusive Buyer', p.custom_gst_exclusive_buyer)
			);
			w.find('.v-ecom-flags-row').show();
		} else {
			w.find('.v-ecom-flags-row').hide();
		}

		[
			['customer_name', '.v-customer-name'],
			['order_type', '.v-order-type'],
			['custom_site_name', '.v-site-name'],
			['address_display', '.v-billing'],
			['shipping_address', '.v-shipping'],
			['transaction_date', '.v-date'],
			['po_no', '.v-po-no'],
			['tax_id', '.v-tax-id'],
			['custom_dispatch_date', '.v-dispatch-date'],
			['delivery_date', '.v-delivery-date'],
		].forEach(([key, sel]) => {
			const $tr = w.find(sel).closest('tr');
			if (!this._has(p, key)) {
				$tr.hide();
			} else {
				$tr.show();
			}
		});
		// keep billing/shipping rows visible even with no linked ERPNext Address record
		if (this._has(p, 'custom_billing_address_text') && p.custom_billing_address_text) {
			w.find('.v-billing').closest('tr').show();
		}
		if (this._has(p, 'custom_shipping_address_text') && p.custom_shipping_address_text) {
			w.find('.v-shipping').closest('tr').show();
		}

		const items = Array.isArray(payload.items) ? payload.items : [];
		w.find('.sec-order-items').show();
		const tb = w.find('.v-items tbody').empty();
		// per-SKU Remaining column (outstanding = ordered − committed) for partial orders
		const show_remaining = !!cint(payload.show_remaining);
		const remaining_map = payload.remaining_qty || {};
		w.find('.v-remaining-th').toggle(show_remaining);
		if (!items.length) {
			tb.append(
				`<tr><td colspan="14" class="text-muted text-center">${__('No line items on this order.')}</td></tr>`
			);
		} else {
			items.forEach((it, i) => {
				const img = it.custom_product_image_url || it.custom_product_image || '';
				const imgTag = img
					? `<img src="${this._esc(img)}" alt="" class="so-view-item-img" />`
					: '—';
				const sku = this._has(it, 'item_code') ? this._esc(it.item_code) : '—';
				const nm = this._has(it, 'item_name') ? this._esc(it.item_name) : '—';
				const qty = this._has(it, 'qty') ? flt(it.qty) : null;
				const box = this._has(it, 'custom_box') ? flt(it.custom_box) : null;
				const rowCur = it.currency || currency;
				const mrp = this._has(it, 'custom_customer_mrp')
					? format_currency(flt(it.custom_customer_mrp), rowCur)
					: '—';
				const sp = this._has(it, 'custom_selling_price')
					? format_currency(flt(it.custom_selling_price), rowCur)
					: '—';
				const fd = this._has(it, 'custom_flat_discount') ? flt(it.custom_flat_discount) : null;
				const of = this._has(it, 'custom_offer') ? flt(it.custom_offer) : null;
				const ad = this._has(it, 'custom_additional_discount') ? flt(it.custom_additional_discount) : null;
				const rmk = this._has(it, 'custom_remarks') && String(it.custom_remarks).trim() !== ''
					? this._esc(it.custom_remarks)
					: '—';
				// amount = selling price x qty less the Additional Discount % (GST-incl), matching the SO
				// PDF; using per-unit price avoids the net-rate rounding that amount = rate x qty amplifies
				const amt = this._has(it, 'custom_selling_price')
					? format_currency(flt(it.custom_selling_price) * flt(it.qty) * (100 - (flt(it.custom_additional_discount) || 0)) / 100.0, rowCur)
					: (this._has(it, 'amount')
						? format_currency(flt(it.amount) + flt(it.custom_item_tax || 0), rowCur)
						: '—');
				let remTd = '';
				if (show_remaining) {
					const rem = flt(remaining_map[it.item_code] || 0);
					remTd = `<td class="text-right">${rem > 0 ? `<strong>${rem}</strong>` : '0'}</td>`;
				}
				// data-idx / v-sp v-fd v-of v-ad: the cells Change Request mode turns into inputs
				tb.append(`<tr data-idx="${i}" data-item="${this._esc(it.item_code || '')}">
					<td>${i + 1}</td>
					<td class="text-center">${imgTag}</td>
					<td>${sku}</td>
					<td>${nm}</td>
					<td class="text-right">${qty != null ? qty : '—'}</td>
					${remTd}
					<td class="text-right">${box != null ? box : '—'}</td>
					<td class="text-right">${mrp}</td>
					<td class="text-right v-sp">${sp}</td>
					<td class="text-right v-fd">${fd != null ? fd : '—'}</td>
					<td class="text-right v-of">${of != null ? of : '—'}</td>
					<td class="text-right v-ad">${ad != null ? ad : '—'}</td>
					<td>${rmk}</td>
					<td class="text-right"><strong>${amt}</strong></td>
				</tr>`);
			});
		}

		const freebies = Array.isArray(payload.freebies) ? payload.freebies : [];
		if (freebies.length) {
			w.find('.sec-marketing-freebies').show();
			const fb = w.find('.v-freebies tbody').empty();
			freebies.forEach((row) => {
				fb.append(`<tr>
					<td>${this._has(row, 'item_code') ? this._esc(row.item_code) : '—'}</td>
					<td>${this._has(row, 'item_name') ? this._esc(row.item_name) : '—'}</td>
					<td class="text-right">${this._has(row, 'qty') ? flt(row.qty) : '—'}</td>
					<td>${this._has(row, 'remarks') ? this._esc(row.remarks) : '—'}</td>
				</tr>`);
			});
		} else {
			w.find('.sec-marketing-freebies').hide();
		}

		const damage = !!payload.additional_units_damage;
		const schemeRows = Array.isArray(payload.scheme_rows) ? payload.scheme_rows : [];
		const damageItemRows = Array.isArray(payload.damage_item_rows) ? payload.damage_item_rows : [];

		if (schemeRows.length) {
			w.find('.sec-scheme').show();
			const sb = w.find('.v-scheme tbody').empty();
			schemeRows.forEach((row) => {
				const sch = row.scheme != null && String(row.scheme).trim() !== '' ? String(row.scheme) : '';
				sb.append(`<tr>
					<td>${this._has(row, 'item_code') ? this._esc(row.item_code) : '—'}</td>
					<td>${this._has(row, 'item_name') ? this._esc(row.item_name) : '—'}</td>
					<td class="text-right">${this._has(row, 'qty') ? flt(row.qty) : '—'}</td>
					<td>${sch ? this._esc(sch) : '—'}</td>
				</tr>`);
			});
		} else {
			w.find('.sec-scheme').hide();
		}

		if (damage) {
			w.find('.sec-damage-items').show();
			const db = w.find('.v-damage-items tbody').empty();
			if (!damageItemRows.length) {
				db.append(
					`<tr><td colspan="5" class="text-muted text-center">${__('No lines in Additional Units – Damage.')}</td></tr>`
				);
			} else {
				damageItemRows.forEach((row) => {
					db.append(`<tr>
						<td>${this._has(row, 'item_code') ? this._esc(row.item_code) : '—'}</td>
						<td>${this._has(row, 'item_name') ? this._esc(row.item_name) : '—'}</td>
						<td class="text-right">${this._has(row, 'qty') ? flt(row.qty) : '—'}</td>
						<td>${this._has(row, 'previous_order_id') ? this._esc(row.previous_order_id) : '—'}</td>
						<td>${this._has(row, 'remarks') ? this._esc(row.remarks) : '—'}</td>
					</tr>`);
				});
			}
		} else {
			w.find('.sec-damage-items').hide();
		}

		const cashPct = flt(p.custom_cash_discount);
		const cashAmt = flt(p.custom_cash_discount_amount);
		if (cashPct > 0) {
			w.find('.sec-cash-disc').show();
			w.find('.v-cash-disc-pct').text(
				cashAmt > 0 ? `${cashPct}%  (- ${format_currency(cashAmt, currency)})` : `${cashPct}%`
			);
		} else {
			w.find('.sec-cash-disc').hide();
		}

		const showMoneyBlock = (keys) => keys.some((k) => this._has(p, k));
		if (showMoneyBlock(['total_qty', 'total', 'custom_cash_discount', 'grand_total'])) {
			w.find('.sec-grand').show();
			w.find('.v-total-qty').text(this._has(p, 'total_qty') ? String(flt(p.total_qty)) : '—');
			w.find('.v-total-amount').text(this._fmt_num(p, 'total', true));
			if (cashPct > 0) {
				w.find('.v-grand-cash-row').show();
				w.find('.v-grand-cash-pct').text(`${cashPct}%`);
				w.find('.v-grand-cash-amt').text(cashAmt > 0 ? `(- ${format_currency(cashAmt, currency)})` : '');
			} else {
				w.find('.v-grand-cash-row').hide();
			}
			w.find('.v-grand-total').html(`<strong>${this._fmt_num(p, 'grand_total', true)}</strong>`);
		} else {
			w.find('.sec-grand').hide();
		}

		if (this._has(p, 'total_taxes_and_charges')) {
			w.find('.sec-taxes').show();
			w.find('.v-total-gst').text(this._fmt_num(p, 'total_taxes_and_charges', true));
		} else {
			w.find('.sec-taxes').hide();
		}

		if (showMoneyBlock(['net_total', 'total_taxes_and_charges', 'rounding_adjustment', 'rounded_total'])) {
			w.find('.sec-net').show();
			w.find('.v-net-total-excl').text(this._fmt_num(p, 'net_total', true));
			w.find('.v-net-total-gst').text(this._fmt_num(p, 'total_taxes_and_charges', true));
			w.find('.v-rounding').text(this._fmt_num(p, 'rounding_adjustment', true));
			w.find('.v-rounded-total').html(`<strong>${this._fmt_num(p, 'rounded_total', true)}</strong>`);
		} else {
			w.find('.sec-net').hide();
		}

		w.find('.so-view-order-details-wrap').show();
	}
}
