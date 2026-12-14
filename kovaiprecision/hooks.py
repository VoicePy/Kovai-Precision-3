app_name = "kovaiprecision"
app_title = "Kovai Precision"
app_publisher = "SD"
app_description = "Water pump manufacturing and retail"
app_email = "voicepython1@gmail.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "kovaiprecision",
# 		"logo": "/assets/kovaiprecision/logo.png",
# 		"title": "Kovai Precision",
# 		"route": "/kovaiprecision",
# 		"has_permission": "kovaiprecision.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/kovaiprecision/css/kovaiprecision.css"
# app_include_js = "/assets/kovaiprecision/js/kovaiprecision.js"

# include js, css files in header of web template
# web_include_css = "/assets/kovaiprecision/css/kovaiprecision.css"
# web_include_js = "/assets/kovaiprecision/js/kovaiprecision.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "kovaiprecision/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
page_js = {"point-of-sale": "public/js/pos_component_visibility.js"}

# include js in doctype views
doctype_js = {"Quality Inspection" : "public/js/quality_inspection.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "kovaiprecision/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "kovaiprecision.utils.jinja_methods",
# 	"filters": "kovaiprecision.utils.jinja_filters"
# }

# Installation
# ------------

before_install = "kovaiprecision.install.before_install"
after_install = "kovaiprecision.install.after_install"
after_migrate = "kovaiprecision.quality_inspection_return.ensure_quality_inspection_custom_field"

# Uninstallation
# ------------

# before_uninstall = "kovaiprecision.uninstall.before_uninstall"
# after_uninstall = "kovaiprecision.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "kovaiprecision.utils.before_app_install"
# after_app_install = "kovaiprecision.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "kovaiprecision.utils.before_app_uninstall"
# after_app_uninstall = "kovaiprecision.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "kovaiprecision.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "kovaiprecision.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["kovaiprecision.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Sales Invoice": {
		"validate": "kovaiprecision.api.assign_pos_packed_item_warehouses",
	},
	"POS Invoice": {
		"validate": "kovaiprecision.api.assign_pos_packed_item_warehouses",
	},
	"Purchase Receipt": {
		"before_validate": "kovaiprecision.quality_inspection_return.ensure_return_validation_patch",
		"validate": "kovaiprecision.quality_inspection_return.validate_purchase_return_limits",
		"before_submit": "kovaiprecision.quality_inspection_return.validate_purchase_return_limits",
	},
}

# Scheduled Tasks
# ---------------

scheduler_events = {
	"daily": [
		"kovaiprecision.email_send.notify_warranty_expire"
	],
}

# Testing
# -------

# before_tests = "kovaiprecision.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "kovaiprecision.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------

override_whitelisted_methods = {
	"erpnext.accounts.doctype.pos_invoice.pos_invoice.get_stock_availability": "kovaiprecision.api.get_stock_availability",
	"erpnext.selling.page.point_of_sale.point_of_sale.get_items": "kovaiprecision.api.pos_get_items",
}

# Overriding Methods
# ------------------------------
fixtures = [
	{
		"dt": "Custom HTML Block",
		"filters": [["name", "in", ["Kovaiprecision Welcome"]]],
	},
	{
		"dt": "Website Sidebar",
		"filters": [["name", "in", ["Customer Sidebar"]]],
	},
	{
		"dt": "Custom Field",
		"filters": [["module", "=", "Kovai Precision"]],
	},
	{
		"dt": "Property Setter",
		"filters": [["module", "=", "Kovai Precision"]],
	},
	{
		"dt": "Workflow",
		"filters": [["document_type", "in", ["Warranty Activation Registration"]]],
	},
	{"dt": "Workflow State"},
	{"dt": "Workflow Action Master"},
	{
		"dt": "Custom DocPerm",
		"filters": [["parent", "in", ["Warranty Activation Registration", "Installation Request"]]],
	}

]


#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "kovaiprecision.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["kovaiprecision.utils.before_request"]
# after_request = ["kovaiprecision.utils.after_request"]

# Job Events
# ----------
# before_job = ["kovaiprecision.utils.before_job"]
# after_job = ["kovaiprecision.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"kovaiprecision.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []
