import json
import unittest
from unittest.mock import MagicMock, patch

import frappe

from kovaiprecision.recommender import (
	DEFAULT_GEMINI_MODEL,
	_get_gemini_config,
	_parse_gemini_response,
	recommend_pump,
)


class TestRecommender(unittest.TestCase):
	def setUp(self):
		self._patchers = []
		self._added_locals = []
		if not getattr(frappe.local, "site", None):
			if not hasattr(frappe.local, "flags"):
				frappe.local.flags = frappe._dict()
				self._added_locals.append("flags")
			if not hasattr(frappe.local, "message_log"):
				frappe.local.message_log = []
				self._added_locals.append("message_log")
			for target in ("kovaiprecision.recommender._", "frappe.utils.messages._"):
				p = patch(target, side_effect=lambda s, *args, **kwargs: s)
				p.start()
				self._patchers.append(p)

	def tearDown(self):
		for p in self._patchers:
			p.stop()
		for attr in self._added_locals:
			if hasattr(frappe.local, attr):
				delattr(frappe.local, attr)

	def test_get_gemini_config_reads_app_env(self):
		api_key, model = _get_gemini_config()
		self.assertTrue(api_key)
		self.assertEqual(model, DEFAULT_GEMINI_MODEL)

	def test_parse_gemini_response_grounds_only_db_specs(self):
		pumps = [
			{
				"spec_name": "PRO-SPEC-00001",
				"item": "KP-1HP-SP",
				"item_name": "Kovai 1HP Self Priming",
				"motor_power": "1 HP",
				"pump_type": "Water Pump",
				"voltage": 230.0,
				"maximum_suction_lift": 8.0,
				"maximum_head": 30.0,
				"maximum_flow": 3000.0,
				"suitable_for": {"tank": True, "well": True, "borewell": False},
				"performance_curve": [{"head": 10.0, "flow": 2500.0, "efficiency": 62.0}],
			}
		]
		raw_json = json.dumps(
			{
				"has_suitable_pump": True,
				"summary": "KP-1HP-SP fits your domestic tank requirement.",
				"recommended_pumps": [
					{
						"spec_name": "PRO-SPEC-00001",
						"item": "KP-1HP-SP",
						"match_rank": 1,
						"suitability_label": "Best Match",
						"reasoning": "Handles required head and flow.",
						"caveats": "",
					},
					{
						"spec_name": "PRO-SPEC-FAKE",
						"item": "INVENTED-ITEM",
						"match_rank": 2,
						"suitability_label": "Hallucinated",
						"reasoning": "Should be filtered out.",
						"caveats": "",
					},
				],
				"alternatives_note": "",
			}
		)
		parsed = _parse_gemini_response(f"```json\n{raw_json}\n```", pumps)
		self.assertTrue(parsed["has_suitable_pump"])
		self.assertEqual(len(parsed["recommended_pumps"]), 1)
		self.assertEqual(parsed["recommended_pumps"][0]["item"], "KP-1HP-SP")
		self.assertEqual(parsed["recommended_pumps"][0]["motor_power"], "1 HP")

	def test_recommend_pump_validates_inputs(self):
		with self.assertRaises(frappe.ValidationError):
			recommend_pump("", "Tank", 20, 50, 1500)

		with self.assertRaises(frappe.ValidationError):
			recommend_pump("Home", "Tank", -5, 50, 1500)

		with self.assertRaises(frappe.ValidationError):
			recommend_pump("Home", "Tank", 20, 50, 0)

	def test_recommend_pump_handles_empty_catalog(self):
		with patch("kovaiprecision.recommender.get_pump_specifications", return_value=[]):
			result = recommend_pump("Home", "Tank", 25, 60, 1500)
		self.assertFalse(result["has_suitable_pump"])
		self.assertEqual(result["pumps_evaluated"], 0)
		self.assertEqual(result["recommended_pumps"], [])

	def test_recommend_pump_calls_gemini_and_returns_grounded_result(self):
		sample_pumps = [
			{
				"spec_name": "PRO-SPEC-00001",
				"item": "KP-1HP-TANK",
				"item_name": "Kovai 1HP Pump",
				"motor_power": "1 HP",
				"pump_type": "Water Pump",
				"voltage": 230.0,
				"maximum_suction_lift": 7.5,
				"maximum_head": 28.0,
				"maximum_flow": 3200.0,
				"suitable_for": {"tank": True, "well": False, "borewell": False},
				"performance_curve": [{"head": 12.0, "flow": 2200.0, "efficiency": 60.0}],
			}
		]
		mock_response = MagicMock()
		mock_response.text = json.dumps(
			{
				"has_suitable_pump": True,
				"summary": "KP-1HP-TANK is suitable for your home tank transfer.",
				"recommended_pumps": [
					{
						"spec_name": "PRO-SPEC-00001",
						"item": "KP-1HP-TANK",
						"match_rank": 1,
						"suitability_label": "Best Match",
						"reasoning": "Matches tank suitability and 2000 LPH demand.",
						"caveats": "Use 25mm suction pipe.",
					}
				],
				"alternatives_note": "",
			}
		)
		mock_client = MagicMock()
		mock_client.models.generate_content.return_value = mock_response

		with (
			patch("kovaiprecision.recommender.get_pump_specifications", return_value=sample_pumps),
			patch("kovaiprecision.recommender.genai.Client", return_value=mock_client) as client_cls,
		):
			result = recommend_pump("Home", "Tank / Underground Sump", 30, 80, 2000)

		client_cls.assert_called_once()
		mock_client.models.generate_content.assert_called_once()
		self.assertTrue(result["has_suitable_pump"])
		self.assertEqual(result["pumps_evaluated"], 1)
		self.assertEqual(result["recommended_pumps"][0]["item"], "KP-1HP-TANK")
		self.assertEqual(result["recommended_pumps"][0]["caveats"], "Use 25mm suction pipe.")
