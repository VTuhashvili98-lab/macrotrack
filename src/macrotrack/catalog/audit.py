from collections import Counter
from dataclasses import dataclass, field

from macrotrack.schemas.product import ProductCreate


@dataclass
class Audit:
    counts: Counter[str] = field(default_factory=Counter)
    rejected: Counter[str] = field(default_factory=Counter)
    candidates: dict[str, ProductCreate] = field(default_factory=dict)
