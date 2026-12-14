// Copyright (c) 2026, SD and Contributors
// See license.txt

frappe.provide("kovaiprecision.quality_inspection");

frappe.ui.form.on("Quality Inspection", {
	refresh(frm) {
		kovaiprecision.quality_inspection.toggle_return_stock_button(frm);
	},
	inspection_type(frm) {
		kovaiprecision.quality_inspection.toggle_return_stock_button(frm);
	},
	status(frm) {
		kovaiprecision.quality_inspection.toggle_return_stock_button(frm);
	},
	reference_type(frm) {
		kovaiprecision.quality_inspection.toggle_return_stock_button(frm);
	},
	reference_name(frm) {
		kovaiprecision.quality_inspection.toggle_return_stock_button(frm);
	},
});

kovaiprecision.quality_inspection = {
	has_client_preconditions(frm) {
		const doc = frm.doc || {};
		return Boolean(
			!frm.is_new() &&
				doc.name &&
				doc.docstatus !== 2 &&
				doc.inspection_type === "Incoming" &&
				doc.status === "Rejected" &&
				doc.reference_type === "Purchase Receipt" &&
				doc.reference_name
		);
	},

	toggle_return_stock_button(frm) {
		frm.remove_custom_button(__("Return Stock"));

		if (!this.has_client_preconditions(frm)) {
			return;
		}

		const check_id = (frm._return_stock_check_id || 0) + 1;
		frm._return_stock_check_id = check_id;

		frappe.call({
			method: "kovaiprecision.quality_inspection_return.check_return_stock_eligibility",
			args: {
				quality_inspection: frm.doc.name,
			},
			callback: (r) => {
				if (frm._return_stock_check_id !== check_id) {
					return;
				}
				if (!this.has_client_preconditions(frm)) {
					return;
				}
				if (r.message && r.message.eligible) {
					frm.remove_custom_button(__("Return Stock"));
					frm.add_custom_button(__("Return Stock"), () => {
						if (frm.is_dirty()) {
							frappe.msgprint(__("Please save the Quality Inspection before returning stock."));
							return;
						}
						this.open_return_stock_dialog(frm);
					});
				}
			},
		});
	},

	open_return_stock_dialog(frm) {
		frappe.call({
			method: "kovaiprecision.quality_inspection_return.get_purchase_receipt_return_details",
			args: {
				quality_inspection: frm.doc.name,
			},
			freeze: true,
			freeze_message: __("Fetching Purchase Receipt details..."),
			callback: (r) => {
				if (!r.message) {
					return;
				}
				this.show_quantity_selection_dialog(frm, r.message);
			},
		});
	},

	show_quantity_selection_dialog(frm, details) {
		const esc = frappe.utils.escape_html;
		const precision = cint(details.qty_precision) || 3;
		const uom = details.uom || "";
		let selected_option = "full";
		let is_submitting = false;

		const format_qty = (val) => format_number(flt(val, precision), null, precision);

		const build_details_html = () => {
			const draft_note =
				flt(details.draft_returned_qty) > 0
					? `<div class="text-muted small mt-1">${__(
							"Includes {0} {1} reserved in existing draft return(s): {2}",
							[
								format_qty(details.draft_returned_qty),
								esc(uom),
								esc((details.existing_draft_returns || []).join(", ")),
							]
						)}</div>`
					: "";

			return `
				<div class="border rounded p-3 mb-3 bg-light">
					<div class="row small">
						<div class="col-sm-6 mb-2">
							<span class="text-muted">${__("Supplier")}:</span>
							<strong>${esc(details.supplier_name || details.supplier)}</strong>
						</div>
						<div class="col-sm-6 mb-2">
							<span class="text-muted">${__("Purchase Receipt")}:</span>
							<strong>${esc(details.purchase_receipt)}</strong>
						</div>
						<div class="col-sm-6 mb-2">
							<span class="text-muted">${__("Posting Date")}:</span>
							<strong>${esc(frappe.datetime.str_to_user(details.posting_date))}</strong>
						</div>
						<div class="col-sm-6 mb-2">
							<span class="text-muted">${__("Purchase Rate")}:</span>
							<strong>${format_currency(details.rate, details.currency)}</strong>
						</div>
						<div class="col-sm-12 mb-2">
							<span class="text-muted">${__("Item")}:</span>
							<strong>${esc(details.item_code)}</strong> — ${esc(details.item_name || "")} (${esc(uom)})
						</div>
						<div class="col-sm-4 mb-2">
							<span class="text-muted">${__("Received Qty")}:</span>
							<strong>${format_qty(details.received_qty)}</strong>
						</div>
						<div class="col-sm-4 mb-2">
							<span class="text-muted">${__("Accepted Qty")}:</span>
							<strong>${format_qty(details.accepted_qty)}</strong>
						</div>
						<div class="col-sm-4 mb-2">
							<span class="text-muted">${__("Rejected Qty")}:</span>
							<strong>${format_qty(details.rejected_qty)}</strong>
						</div>
						<div class="col-sm-6 mb-2">
							<span class="text-muted">${__("Previously Returned Qty")}:</span>
							<strong>${format_qty(details.previously_returned_qty)}</strong>
						</div>
						<div class="col-sm-6 mb-2">
							<span class="text-muted">${__("Remaining Returnable Qty")}:</span>
							<strong class="text-primary">${format_qty(details.remaining_returnable_qty)}</strong>
						</div>
						<div class="col-sm-6">
							<span class="text-muted">${__("Accepted Warehouse")}:</span>
							<strong>${esc(details.accepted_warehouse || "-")}</strong>
							(${format_qty(details.remaining_accepted_qty)} ${esc(uom)} ${__("rem.")})
						</div>
						<div class="col-sm-6">
							<span class="text-muted">${__("Rejected Warehouse")}:</span>
							<strong>${esc(details.rejected_warehouse || "-")}</strong>
							(${format_qty(details.remaining_rejected_qty)} ${esc(uom)} ${__("rem.")})
						</div>
					</div>
					${draft_note}
				</div>
			`;
		};

		const build_radio_html = () => {
			const has_rejected = flt(details.remaining_rejected_qty, precision) > 0;
			return `
				<div class="form-group mb-2">
					<label class="control-label">${__("Select Return Option")}</label>
					<div class="mt-2">
						<div class="radio mb-2">
							<label style="font-weight: normal; cursor: pointer;">
								<input type="radio" name="kp_return_option" value="full" checked>
								<strong>${__("Return Full Received Quantity")}</strong>
								<span class="text-muted small">
									(${format_qty(details.remaining_returnable_qty)} ${esc(uom)})
								</span>
							</label>
						</div>
						<div class="radio mb-2">
							<label style="font-weight: normal; cursor: ${has_rejected ? "pointer" : "not-allowed"};">
								<input type="radio" name="kp_return_option" value="rejected_only" ${
									has_rejected ? "" : "disabled"
								}>
								<strong>${__("Return Rejected Quantity Only")}</strong>
								<span class="text-muted small">
									(${format_qty(details.remaining_rejected_qty)} ${esc(uom)})
								</span>
							</label>
						</div>
						<div class="radio mb-1">
							<label style="font-weight: normal; cursor: pointer;">
								<input type="radio" name="kp_return_option" value="custom">
								<strong>${__("Custom Return Quantity")}</strong>
							</label>
						</div>
					</div>
				</div>
			`;
		};

		const compute_allocation = (option, raw_custom_qty) => {
			const rem_acc = flt(details.remaining_accepted_qty, precision);
			const rem_rej = flt(details.remaining_rejected_qty, precision);
			const rem_tot = flt(details.remaining_returnable_qty, precision);

			if (option === "full") {
				return {
					valid: rem_tot > 0,
					accepted: rem_acc,
					rejected: rem_rej,
					total: rem_tot,
					error: rem_tot > 0 ? null : __("No remaining returnable quantity."),
				};
			}

			if (option === "rejected_only") {
				return {
					valid: rem_rej > 0,
					accepted: 0,
					rejected: rem_rej,
					total: rem_rej,
					error: rem_rej > 0 ? null : __("No remaining rejected quantity available."),
				};
			}

			if (raw_custom_qty === null || raw_custom_qty === undefined || raw_custom_qty === "") {
				return { valid: false, accepted: 0, rejected: 0, total: 0, error: __("Enter a quantity.") };
			}

			const qty = Number(raw_custom_qty);
			if (!Number.isFinite(qty) || qty <= 0) {
				return {
					valid: false,
					accepted: 0,
					rejected: 0,
					total: 0,
					error: __("Return quantity must be greater than zero."),
				};
			}

			if (Math.abs(qty - flt(qty, precision)) > 1e-9) {
				return {
					valid: false,
					accepted: 0,
					rejected: 0,
					total: 0,
					error: __("Quantity exceeds allowed precision of {0} decimal places.", [precision]),
				};
			}

			if (details.must_be_whole_number && Math.abs(qty - Math.round(qty)) > 1e-9) {
				return {
					valid: false,
					accepted: 0,
					rejected: 0,
					total: 0,
					error: __("Quantity must be a whole number for UOM {0}.", [uom]),
				};
			}

			if (qty > rem_tot + 1e-9) {
				return {
					valid: false,
					accepted: 0,
					rejected: 0,
					total: 0,
					error: __("Quantity ({0}) exceeds remaining returnable quantity ({1}).", [
						format_qty(qty),
						format_qty(rem_tot),
					]),
				};
			}

			const rejected_alloc = flt(Math.min(qty, rem_rej), precision);
			const accepted_alloc = flt(qty - rejected_alloc, precision);
			return {
				valid: true,
				accepted: accepted_alloc,
				rejected: rejected_alloc,
				total: flt(qty, precision),
				error: null,
			};
		};

		const get_raw_custom_qty = () => {
			if (dialog.fields_dict.custom_qty && dialog.fields_dict.custom_qty.$input) {
				return (dialog.fields_dict.custom_qty.$input.val() || "").trim();
			}
			return dialog.get_value("custom_qty");
		};

		const dialog = new frappe.ui.Dialog({
			title: __("Return Stock"),
			fields: [
				{
					fieldtype: "HTML",
					fieldname: "details_html",
					options: build_details_html(),
				},
				{
					fieldtype: "HTML",
					fieldname: "return_option_html",
					options: build_radio_html(),
				},
				{
					label: __("Custom Return Quantity"),
					fieldname: "custom_qty",
					fieldtype: "Float",
					precision: precision,
					hidden: 1,
				},
				{
					fieldtype: "HTML",
					fieldname: "allocation_html",
				},
			],
			primary_action_label: __("Create Purchase Return"),
			primary_action: () => {
				if (is_submitting) {
					return;
				}
				const custom_val = selected_option === "custom" ? get_raw_custom_qty() : null;
				const alloc = compute_allocation(selected_option, custom_val);
				if (!alloc.valid) {
					frappe.msgprint({
						title: __("Validation Error"),
						message: alloc.error,
						indicator: "red",
					});
					return;
				}

				is_submitting = true;
				dialog.get_primary_btn().prop("disabled", true);

				frappe.call({
					method: "kovaiprecision.quality_inspection_return.create_purchase_return_from_qi",
					args: {
						quality_inspection: frm.doc.name,
						return_option: selected_option,
						custom_qty: selected_option === "custom" ? alloc.total : null,
					},
					freeze: true,
					freeze_message: __("Creating Draft Purchase Return..."),
					callback: (r) => {
						if (r.message && r.message.purchase_return) {
							dialog.hide();
							frappe.show_alert(
								{
									message: __(
										"Draft Purchase Return created successfully. The user must review and submit it manually."
									),
									indicator: "green",
								},
								8
							);
							frappe.set_route("Form", "Purchase Receipt", r.message.purchase_return);
						}
					},
					always: () => {
						is_submitting = false;
						if (dialog.get_primary_btn()) {
							dialog.get_primary_btn().prop("disabled", false);
						}
					},
				});
			},
		});

		const update_allocation_preview = () => {
			const raw_val = selected_option === "custom" ? get_raw_custom_qty() : null;
			const alloc = compute_allocation(selected_option, raw_val);
			const $wrapper = dialog.fields_dict.allocation_html.$wrapper;

			if (!alloc.valid) {
				$wrapper.html(
					`<div class="alert alert-warning py-2 mb-0 small">${esc(alloc.error || "")}</div>`
				);
				return;
			}

			const rows = [];
			if (alloc.rejected > 0) {
				rows.push(
					`<li><strong>${esc(details.rejected_warehouse || __("Rejected Warehouse"))}:</strong> ${format_qty(
						alloc.rejected
					)} ${esc(uom)}</li>`
				);
			}
			if (alloc.accepted > 0) {
				rows.push(
					`<li><strong>${esc(details.accepted_warehouse || __("Accepted Warehouse"))}:</strong> ${format_qty(
						alloc.accepted
					)} ${esc(uom)}</li>`
				);
			}

			$wrapper.html(`
				<div class="border rounded p-2 mt-2 small">
					<div class="font-weight-bold mb-1">
						${__("Warehouse Allocation Preview")} (${__("Total")}: ${format_qty(alloc.total)} ${esc(uom)})
					</div>
					<ul class="mb-0 pl-3">${rows.join("")}</ul>
				</div>
			`);
		};

		dialog.fields_dict.return_option_html.$wrapper
			.find('input[name="kp_return_option"]')
			.on("change", function () {
				selected_option = $(this).val();
				const is_custom = selected_option === "custom";
				dialog.set_df_property("custom_qty", "hidden", is_custom ? 0 : 1);
				dialog.set_df_property("custom_qty", "reqd", is_custom ? 1 : 0);
				if (is_custom && dialog.fields_dict.custom_qty.$input) {
					dialog.fields_dict.custom_qty.$input.focus();
				}
				update_allocation_preview();
			});

		if (dialog.fields_dict.custom_qty.$input) {
			dialog.fields_dict.custom_qty.$input.on("input change", () => {
				update_allocation_preview();
			});
		}

		update_allocation_preview();
		dialog.show();
	},
};
