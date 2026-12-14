### DAY 2 CUSTOMIZATIONS

- Correct Pump recommender TO User - (DOCTYPE `parent: product_specification, cd: pump_performance_point` => "GEMINI API TO RECCOMEND BASED ON USER INPUT AND AVAILBLE PUMP DATA", WEBPAGE).

- Supplier Quality & Performance Analysis (REPOTRT)

- POS => IN POS SCREEN => SHOW COPONENTS INSIDE A `PRODUCT BUNDLE`, `ITEM` based on `BOM & PRODUCT BUNDLE Doctypes` to cashier.

- Customer Page - (Home WEBPAGE to access forms and webpage)

- HOOKS(fixtures, override_whitelisted_methods, doc_events, before_install, after_install,doctype_js, page_js,  )

### Kovai Precision

Water pump manufacturing and retail

### Installation

You can install this app using the [bench](https://github.com/frappe/bench) CLI:

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch version-1
bench install-app kovaiprecision
```

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/kovaiprecision
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

mit
