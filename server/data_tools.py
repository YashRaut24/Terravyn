import csv
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Region = Literal[
    "North America",
    "Western Europe",
    "South Asia",
    "Southeast Asia",
]
RegulationTopic = Literal["consumer_privacy", "product_safety_and_labeling"]

DATA_DIR = Path(__file__).resolve().parent / "data"


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class QueryDemographicsInput(ToolInput):
    """Input for retrieving a region's demographic indicators."""

    region: Region = Field(description="Region to look up in demographics.csv.")


class GetCompetitorsInput(ToolInput):
    """Input for retrieving mock competitor examples for a region."""

    region: Region = Field(description="Region to look up in competitors.json.")


class CheckRegulationsInput(ToolInput):
    """Input for retrieving regulation research placeholders for a region."""

    region: Region = Field(description="Region to look up in regulations.json.")
    topic: RegulationTopic | None = Field(
        default=None,
        description=(
            "Optional regulation topic filter. Omit it to return all checks "
            "for the region."
        ),
    )


def query_demographics(arguments: QueryDemographicsInput) -> dict[str, object]:
    """Return the demographic indicators for one supported region.

    The values are synthetic development data, not verified market statistics.
    """
    with (DATA_DIR / "demographics.csv").open(
        newline="", encoding="utf-8"
    ) as csv_file:
        for row in csv.DictReader(csv_file):
            if row["region"] == arguments.region:
                return {
                    "region": row["region"],
                    "population_millions": int(row["population_millions"]),
                    "urban_population_pct": float(row["urban_population_pct"]),
                    "median_age_years": float(row["median_age_years"]),
                    "internet_penetration_pct": float(
                        row["internet_penetration_pct"]
                    ),
                    "gdp_per_capita_usd": int(row["gdp_per_capita_usd"]),
                    "data_status": row["data_status"],
                }

    raise LookupError(f"No demographic data found for {arguments.region!r}")


def get_competitors(arguments: GetCompetitorsInput) -> dict[str, object]:
    """Return mock competitor examples for one region.

    The returned dataset notice identifies these examples as fictional.
    """
    with (DATA_DIR / "competitors.json").open(encoding="utf-8") as json_file:
        dataset = json.load(json_file)

    competitors = [
        item
        for item in dataset["competitors"]
        if item["region"] == arguments.region
    ]
    return {
        "region": arguments.region,
        "data_status": dataset["data_status"],
        "notice": dataset["notice"],
        "competitors": competitors,
    }


def check_regulations(arguments: CheckRegulationsInput) -> dict[str, object]:
    """Return generic regulation checks for one region, optionally by topic.

    These placeholders are not verified legal requirements or legal advice.
    """
    with (DATA_DIR / "regulations.json").open(encoding="utf-8") as json_file:
        dataset = json.load(json_file)

    checks = [
        item
        for item in dataset["checks"]
        if item["region"] == arguments.region
        and (arguments.topic is None or item["topic"] == arguments.topic)
    ]
    return {
        "region": arguments.region,
        "data_status": dataset["data_status"],
        "notice": dataset["notice"],
        "checks": checks,
    }
