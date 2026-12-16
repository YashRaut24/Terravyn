import csv
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SUPPORTED_REGIONS = (
    "North America",
    "Western Europe",
    "South Asia",
    "Southeast Asia",
)
Region = str
RegulationTopic = Literal["consumer_privacy", "product_safety_and_labeling"]

DATA_DIR = Path(__file__).resolve().parent / "data"


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RegionToolInput(ToolInput):
    region: str = Field(
        min_length=1,
        max_length=80,
        description=(
            "Target region name. Built-in synthetic datasets only cover "
            "North America, Western Europe, South Asia, and Southeast Asia; "
            "custom regions return an empty/unavailable response."
        ),
    )

    @field_validator("region")
    @classmethod
    def _strip_region(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("region must not be blank")
        return cleaned


class QueryDemographicsInput(RegionToolInput):
    """Input for retrieving a region's demographic indicators."""


class GetCompetitorsInput(RegionToolInput):
    """Input for retrieving mock competitor examples for a region."""


class CheckRegulationsInput(RegionToolInput):
    """Input for retrieving regulation research placeholders for a region."""

    topic: RegulationTopic | None = Field(
        default=None,
        description=(
            "Optional regulation topic filter. Omit it to return all checks "
            "for the region."
        ),
    )


def query_demographics(arguments: QueryDemographicsInput) -> dict[str, object]:
    """Return the demographic indicators for a supported region or an unavailable notice.

    The values are synthetic development data, not verified market statistics.
    """
    target = arguments.region.casefold()
    with (DATA_DIR / "demographics.csv").open(
        newline="", encoding="utf-8"
    ) as csv_file:
        for row in csv.DictReader(csv_file):
            if row["region"].casefold() == target:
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

    return {
        "region": arguments.region,
        "data_status": "unavailable",
        "notice": (
            f"No synthetic mock demographic data exists for custom region {arguments.region!r}. "
            "Use web_search to research demographic indicators for this region."
        ),
        "demographics": None,
    }


def get_competitors(arguments: GetCompetitorsInput) -> dict[str, object]:
    """Return mock competitor examples for one region.

    The returned dataset notice identifies these examples as fictional.
    """
    with (DATA_DIR / "competitors.json").open(encoding="utf-8") as json_file:
        dataset = json.load(json_file)

    target = arguments.region.casefold()
    competitors = [
        item
        for item in dataset["competitors"]
        if item["region"].casefold() == target
    ]
    if not competitors:
        return {
            "region": arguments.region,
            "data_status": "unavailable",
            "notice": (
                f"{dataset['notice']} No synthetic mock competitors exist for "
                f"{arguments.region!r}; use web_search instead."
            ),
            "competitors": [],
        }
    return {
        "region": competitors[0]["region"],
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

    target = arguments.region.casefold()
    checks = [
        item
        for item in dataset["checks"]
        if item["region"].casefold() == target
        and (arguments.topic is None or item["topic"] == arguments.topic)
    ]
    if not checks:
        return {
            "region": arguments.region,
            "data_status": "unavailable",
            "notice": (
                f"{dataset['notice']} No synthetic mock regulation checks exist for "
                f"{arguments.region!r}; use web_search instead."
            ),
            "checks": [],
        }
    return {
        "region": checks[0]["region"],
        "data_status": dataset["data_status"],
        "notice": dataset["notice"],
        "checks": checks,
    }
