import unittest

from pydantic import ValidationError

from server.data_tools import (
    CheckRegulationsInput,
    GetCompetitorsInput,
    QueryDemographicsInput,
    check_regulations,
    get_competitors,
    query_demographics,
)


class QueryDemographicsTests(unittest.TestCase):
    def test_returns_demographic_data_for_region(self):
        result = query_demographics(QueryDemographicsInput(region="South Asia"))

        self.assertEqual(result["region"], "South Asia")
        self.assertEqual(result["population_millions"], 1900)
        self.assertEqual(result["gdp_per_capita_usd"], 3000)
        self.assertEqual(result["data_status"], "synthetic_mock")

    def test_input_rejects_unknown_region_and_extra_fields(self):
        with self.assertRaises(ValidationError):
            QueryDemographicsInput(region="Unknown Region")

        with self.assertRaises(ValidationError):
            QueryDemographicsInput(region="South Asia", country="India")


class GetCompetitorsTests(unittest.TestCase):
    def test_returns_only_competitors_for_region(self):
        result = get_competitors(GetCompetitorsInput(region="North America"))

        self.assertEqual(result["region"], "North America")
        self.assertEqual(len(result["competitors"]), 2)
        self.assertTrue(
            all(
                item["region"] == "North America"
                for item in result["competitors"]
            )
        )
        self.assertEqual(result["data_status"], "synthetic_mock")
        self.assertIn("fictional placeholders", result["notice"])

    def test_input_rejects_unknown_region_and_extra_fields(self):
        with self.assertRaises(ValidationError):
            GetCompetitorsInput(region="Unknown Region")

        with self.assertRaises(ValidationError):
            GetCompetitorsInput(region="North America", limit=1)


class CheckRegulationsTests(unittest.TestCase):
    def test_returns_all_checks_for_region_by_default(self):
        result = check_regulations(CheckRegulationsInput(region="South Asia"))

        self.assertEqual(result["region"], "South Asia")
        self.assertEqual(len(result["checks"]), 2)
        self.assertTrue(
            all(item["region"] == "South Asia" for item in result["checks"])
        )
        self.assertEqual(result["data_status"], "synthetic_mock")
        self.assertIn("not legal advice", result["notice"])

    def test_filters_checks_by_topic(self):
        result = check_regulations(
            CheckRegulationsInput(
                region="South Asia",
                topic="consumer_privacy",
            )
        )

        self.assertEqual(len(result["checks"]), 1)
        self.assertEqual(result["checks"][0]["topic"], "consumer_privacy")

    def test_input_rejects_unknown_region_topic_and_extra_fields(self):
        with self.assertRaises(ValidationError):
            CheckRegulationsInput(region="Unknown Region")

        with self.assertRaises(ValidationError):
            CheckRegulationsInput(region="South Asia", topic="tax")

        with self.assertRaises(ValidationError):
            CheckRegulationsInput(region="South Asia", country="India")


if __name__ == "__main__":
    unittest.main()
