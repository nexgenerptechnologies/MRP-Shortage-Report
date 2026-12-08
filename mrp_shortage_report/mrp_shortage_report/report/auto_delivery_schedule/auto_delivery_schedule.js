frappe.query_reports["Auto Delivery Schedule"] = {
	"filters": [
		{
			"fieldname": "from_date",
			"label": __("From Date"),
			"fieldtype": "Date",
			"default": frappe.datetime.get_today(),
			"reqd": 1
		},
		{
			"fieldname": "to_date",
			"label": __("To Date"),
			"fieldtype": "Date",
			"default": frappe.datetime.add_days(frappe.datetime.get_today(), 30),
			"reqd": 1
		},
		{
			"fieldname": "schedule_view",
			"label": __("Schedule View"),
			"fieldtype": "Select",
			"options": "Daily (Each Day of Month)\nWeekly",
			"default": "Daily (Each Day of Month)",
			"reqd": 1
		},
		{
			"fieldname": "default_shift_hours",
			"label": __("Default Shift Hours / Day"),
			"fieldtype": "Float",
			"default": 8,
			"reqd": 1
		},
		{
			"fieldname": "efficiency_pct",
			"label": __("Efficiency %"),
			"fieldtype": "Float",
			"default": 100,
			"reqd": 1
		},
		{
			"fieldname": "sales_order",
			"label": __("Sales Order"),
			"fieldtype": "MultiSelectList",
			"get_data": function(txt) {
				return frappe.db.get_link_options("Sales Order", txt);
			}
		},
		{
			"fieldname": "customer",
			"label": __("Customer"),
			"fieldtype": "MultiSelectList",
			"get_data": function(txt) {
				return frappe.db.get_link_options("Customer", txt);
			}
		},
		{
			"fieldname": "item_code",
			"label": __("Item Code"),
			"fieldtype": "MultiSelectList",
			"get_data": function(txt) {
				return frappe.db.get_link_options("Item", txt);
			}
		},
		{
			"fieldname": "show_completed",
			"label": __("Show Completed Orders"),
			"fieldtype": "Check",
			"default": 1
		}
	],

	onload: function(report) {
		report.page.wrapper
			.off("click", ".amend-delivery-date-btn")
			.on("click", ".amend-delivery-date-btn", function() {
				const $btn = $(this);
				const so_item_name = $btn.attr("data-so-item");
				const sales_order = $btn.attr("data-so");
				const item_code = $btn.attr("data-item");
				const current_date = $btn.attr("data-current-date");
				const auto_date = $btn.attr("data-auto-date");

				const dialog = new frappe.ui.Dialog({
					title: __("Amend Final Expected Delivery Date"),
					fields: [
						{
							fieldname: "sales_order",
							label: __("Sales Order"),
							fieldtype: "Data",
							default: sales_order,
							read_only: 1
						},
						{
							fieldname: "item_code",
							label: __("Item Code"),
							fieldtype: "Data",
							default: item_code,
							read_only: 1
						},
						{
							fieldname: "auto_date",
							label: __("Auto Calculated Date"),
							fieldtype: "Date",
							default: auto_date,
							read_only: 1
						},
						{
							fieldname: "delivery_date",
							label: __("Amended Delivery Date"),
							fieldtype: "Date",
							default: current_date || auto_date,
							reqd: 1
						}
					],
					primary_action_label: __("Save Amended Date"),
					primary_action: function(values) {
						frappe.call({
							method: "mrp_shortage_report.mrp_shortage_report.report.auto_delivery_schedule.auto_delivery_schedule.amend_delivery_date",
							args: {
								so_item_name: so_item_name,
								delivery_date: values.delivery_date
							},
							callback: function(r) {
								if (!r.exc) {
									dialog.hide();
									frappe.show_alert({
										message: __("Final Expected Delivery Date updated"),
										indicator: "green"
									});
									report.refresh();
								}
							}
						});
					},
					secondary_action_label: __("Revert to Auto"),
					secondary_action: function() {
						frappe.call({
							method: "mrp_shortage_report.mrp_shortage_report.report.auto_delivery_schedule.auto_delivery_schedule.amend_delivery_date",
							args: {
								so_item_name: so_item_name,
								delivery_date: ""
							},
							callback: function(r) {
								if (!r.exc) {
									dialog.hide();
									frappe.show_alert({
										message: __("Reverted to auto calculated date"),
										indicator: "blue"
									});
									report.refresh();
								}
							}
						});
					}
				});

				dialog.show();
			});
	},

	formatter: function(value, row, column, data, default_formatter) {
		if (column.fieldname === "amend_action") {
			if (!data || !data.so_item_name) {
				return "";
			}
			const label = data.is_amended ? __("Amended") : __("Amend");
			const btnClass = data.is_amended ? "btn-primary" : "btn-default";
			return `<button class="btn btn-xs ${btnClass} amend-delivery-date-btn"
				data-so-item="${frappe.utils.escape_html(data.so_item_name)}"
				data-so="${frappe.utils.escape_html(data.sales_order || "")}"
				data-item="${frappe.utils.escape_html(data.item_code || "")}"
				data-current-date="${frappe.utils.escape_html(data.final_delivery_date || "")}"
				data-auto-date="${frappe.utils.escape_html(data.auto_delivery_date || "")}">${label}</button>`;
		}

		if (value === "Complete") {
			return `<span style="color: #2e7d32; font-weight: 600;">Complete</span>`;
		}

		if (column.fieldname === "final_delivery_date" && data && data.is_amended && value) {
			const formatted = default_formatter(value, row, column, data);
			return `<span style="color: #1565c0; font-weight: 600;" title="${__("Manually Amended")}">${formatted} *</span>`;
		}

		if (column.fieldname === "machine_load_pct" && value !== null && value !== undefined && value !== "") {
			const num = parseFloat(value);
			const formatted = default_formatter(value, row, column, data);
			if (num > 100) {
				return `<span style="color: #c62828; font-weight: 600;">${formatted}</span>`;
			} else if (num > 85) {
				return `<span style="color: #ef6c00; font-weight: 600;">${formatted}</span>`;
			}
			return `<span style="color: #2e7d32; font-weight: 600;">${formatted}</span>`;
		}

		return default_formatter(value, row, column, data);
	}
};
