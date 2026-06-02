# Copyright (c) 2026, Frappe Technologies and Contributors
# License: GNU General Public License v3. See license.txt

import unittest

from erpnext.controllers.trends import based_wise_columns_query, get_period_wise_query


class TestTrends(unittest.TestCase):
	def test_get_period_wise_query_uses_case_when(self):
		query = get_period_wise_query(("2026-01-01", "2026-01-31"), "transaction_date", "")

		self.assertIn("CASE WHEN", query)
		self.assertNotIn("IF(", query)

	def test_based_wise_columns_query_expands_group_by_fields(self):
		details = based_wise_columns_query("Item", "Purchase Order")

		self.assertEqual(
			details["based_on_group_by_fields"],
			"t2.item_code, t2.item_name, t4.default_currency",
		)
