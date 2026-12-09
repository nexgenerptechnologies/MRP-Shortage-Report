frappe.query_reports["SO Stock Readiness Summary"] = {
	"filters": [
		{
			"fieldname": "company",
			"label": __("Company"),
			"fieldtype": "Link",
			"options": "Company",
			"default": frappe.defaults.get_user_default("Company"),
			"reqd": 1
		},
		{
			"fieldname": "from_date",
			"label": __("From Date"),
			"fieldtype": "Date"
		},
		{
			"fieldname": "to_date",
			"label": __("To Date"),
			"fieldtype": "Date"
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
			"fieldname": "sales_order",
			"label": __("Sales Order"),
			"fieldtype": "MultiSelectList",
			"get_data": function(txt) {
				return frappe.db.get_link_options("Sales Order", txt);
			}
		},
		{
			"fieldname": "only_shortage",
			"label": __("Only Show Shortage (Net Required > 0)"),
			"fieldtype": "Check",
			"default": 0
		}
	],

	formatter: function(value, row, column, data, default_formatter) {
		const formatted = default_formatter(value, row, column, data);
		if (!data) {
			return formatted;
		}

		if (column.fieldname === "net_required") {
			const num = parseFloat(value || 0);
			if (num > 0) {
				return `<span style="color: #c62828; font-weight: 600;">${formatted}</span>`;
			}
			return `<span style="color: #2e7d32; font-weight: 600;">${formatted}</span>`;
		}

		if (column.fieldname === "pct_stock") {
			const pct = parseFloat(value || 0);
			if (pct >= 100) {
				return `<span style="color: #2e7d32; font-weight: 600;">${formatted}</span>`;
			} else if (pct > 0) {
				return `<span style="color: #ef6c00; font-weight: 600;">${formatted}</span>`;
			}
			return `<span style="color: #c62828; font-weight: 600;">${formatted}</span>`;
		}

		return formatted;
	}
};
