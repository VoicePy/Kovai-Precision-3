import frappe

no_cache = 1


def get_context(context):
	context.title = "Pump Recommender — Kovai Precision"
	context.no_breadcrumbs = 1
	context.show_sidebar = 1 if frappe.session.user != "Guest" else 0
	if context.show_sidebar:
		context.website_sidebar = "Customer Sidebar"
	context.is_logged_in = frappe.session.user != "Guest"
