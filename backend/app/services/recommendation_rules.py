"""The recommendation rulebook: what "good for machine learning" means, written down as plain data.

This file holds only DATA. The code that applies it is in recommendation_service.py.
To support a new product category, add one more entry to PROFILES (and bump its version). Nothing else changes.

How a rule reads:   Rule("ram_gb", "min", 16, 30, ...)  ->  "RAM must be at least 16, worth 30 marks".
Every use case adds up to 100 marks, so a score is a percentage of the best possible match.
A spec the product does not list earns 0 marks and is reported as missing information. It is never guessed.
"""
from dataclasses import dataclass
from typing import Optional

CURRENCY = "AED"


@dataclass(frozen=True)
class Rule:
    spec: str                          # key in products.specifications, e.g. "ram_gb"
    test: str                          # "min" (at least), "max" (at most), "dedicated_gpu"
    value: Optional[float]             # the limit for min/max; None for dedicated_gpu
    marks: int                         # points earned when the test passes
    matched: str                       # text shown when it passes
    tradeoff: Optional[str] = None     # text shown when it fails (None = bonus rule, say nothing)


@dataclass(frozen=True)
class Profile:
    category_slug: str                 # the category these rules apply to (its sub-categories too)
    version: str                       # returned as criteria_version, so a result can be traced to its rules
    use_cases: dict[str, tuple[Rule, ...]]


LAPTOP_RULES_V1 = Profile(
    category_slug="laptops",
    version="laptop-rules-v1",
    use_cases={
        "machine_learning": (
            Rule("ram_gb", "min", 16, 30, "16 GB or more RAM", "Less than 16 GB RAM (16 GB is the usual minimum for machine learning)"),
            Rule("ram_gb", "min", 32, 10, "32 GB or more RAM (room for larger models)"),
            Rule("storage_gb", "min", 512, 20, "512 GB or more storage", "Less than 512 GB storage for datasets"),
            Rule("gpu", "dedicated_gpu", None, 40, "Dedicated graphics card (speeds up model training)", "Integrated graphics only, so training will be slow"),
        ),
        "programming": (
            Rule("ram_gb", "min", 16, 45, "16 GB or more RAM", "Less than 16 GB RAM, which can feel slow with several tools open"),
            Rule("storage_gb", "min", 512, 35, "512 GB or more storage", "Less than 512 GB storage"),
            Rule("battery_hours", "min", 8, 20, "8 hours or more battery life", "Battery life under 8 hours"),
        ),
        "office": (
            Rule("ram_gb", "min", 8, 30, "8 GB or more RAM", "Less than 8 GB RAM"),
            Rule("storage_gb", "min", 256, 25, "256 GB or more storage", "Less than 256 GB storage"),
            Rule("battery_hours", "min", 8, 25, "8 hours or more battery life", "Battery life under 8 hours"),
            Rule("weight_kg", "max", 1.8, 20, "Light to carry (1.8 kg or less)", "Heavier than 1.8 kg"),
        ),
        "gaming": (
            Rule("gpu", "dedicated_gpu", None, 45, "Dedicated graphics card", "Integrated graphics only, so modern games will struggle"),
            Rule("ram_gb", "min", 16, 25, "16 GB or more RAM", "Less than 16 GB RAM"),
            Rule("storage_gb", "min", 512, 15, "512 GB or more storage", "Less than 512 GB storage for game installs"),
            Rule("refresh_hz", "min", 120, 15, "High refresh-rate screen (120 Hz or more)", "Screen refresh rate under 120 Hz"),
        ),
        "graphic_design": (
            Rule("ram_gb", "min", 16, 35, "16 GB or more RAM", "Less than 16 GB RAM for large image files"),
            Rule("gpu", "dedicated_gpu", None, 30, "Dedicated graphics card", "Integrated graphics only"),
            Rule("storage_gb", "min", 512, 25, "512 GB or more storage", "Less than 512 GB storage for project files"),
            Rule("screen_inches", "min", 14, 10, "Screen of 14 inches or more", "Screen smaller than 14 inches"),
        ),
        "video_editing": (
            Rule("ram_gb", "min", 32, 25, "32 GB or more RAM", None),
            Rule("ram_gb", "min", 16, 15, "16 GB or more RAM", "Less than 16 GB RAM, which is too little for video editing"),
            Rule("gpu", "dedicated_gpu", None, 30, "Dedicated graphics card (faster rendering)", "Integrated graphics only, so rendering will be slow"),
            Rule("storage_gb", "min", 1000, 20, "1 TB or more storage", None),
            Rule("storage_gb", "min", 512, 10, "512 GB or more storage", "Less than 512 GB storage for video files"),
        ),
    },
)

# category slug -> its rulebook. Add new categories here.
PROFILES: dict[str, Profile] = {LAPTOP_RULES_V1.category_slug: LAPTOP_RULES_V1}

# A friendly name for each spec, used in "not listed" messages.
SPEC_LABELS = {
    "ram_gb": "RAM", "storage_gb": "Storage", "gpu": "Graphics card", "processor": "Processor",
    "battery_hours": "Battery life", "weight_kg": "Weight", "screen_inches": "Screen size", "refresh_hz": "Screen refresh rate",
}

# Other names a shop might use for the same spec. The first one is the standard name.
SPEC_ALIASES = {
    "ram_gb": ("ram_gb", "ram", "memory_gb", "memory"),
    "storage_gb": ("storage_gb", "storage", "ssd_gb", "disk_gb"),
    "gpu": ("gpu", "graphics", "graphics_card"),
    "processor": ("processor", "cpu"),
    "battery_hours": ("battery_hours", "battery_life_hours", "battery"),
    "weight_kg": ("weight_kg", "weight"),
    "screen_inches": ("screen_inches", "screen_size", "display_inches"),
    "refresh_hz": ("refresh_hz", "refresh_rate", "refresh_rate_hz"),
}


def use_cases_for(profile: Profile) -> list[str]:
    return list(profile.use_cases)


def compare_criteria() -> list[str]:
    """What /products/compare may be asked to show: the spec names the rulebooks know about, plus price/brand/availability."""
    specs = {rule.spec for p in PROFILES.values() for rules in p.use_cases.values() for rule in rules}
    return sorted(specs | {"processor", "price", "brand", "availability"})
