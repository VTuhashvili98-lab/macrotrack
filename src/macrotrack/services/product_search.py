"""Rank catalog matches in PostgreSQL before slicing the requested page."""

import re

from sqlalchemy import Select, case, exists, func, literal_column, or_

from macrotrack.models.product import SEARCH_DOCUMENT, Product
from macrotrack.models.product_source import ProductSource

# Keep short food words intact. Broaden inflections only within known families.
_FAMILIES = (
    (r"рис(?:а|у|ом|е)?", ("рис",)),
    (r"рисов(?:ый|ая|ое|ые|ого|ой|ую|ым|ых|ыми|ом)", ("рисов",)),
    (r"гречк(?:а|и|у|е|ой)", ("гречк",)),
    (r"куриц(?:а|ы|у|е|ей)", ("куриц", "курин")),
    (r"яйц(?:о|а|у|е|ом|ами)", ("яйц",)),
    (r"картошк(?:а|и|у|е|ой)", ("картошк", "картофел")),
    (r"помидор(?:ы|а|ов|ом)?", ("помидор",)),
    (r"огур(?:ец|ца|цы|цов|цом)", ("огурец", "огурц")),
)
_PREPARATION = re.compile(
    r"(варен|отварен|отварн|запеченн|тушен|жарен|обжаренн|сух|сыр)"
    r"(?:ый|ой|ая|ое|ые|ую|ого|ом|ых|ым|ыми)"
)


def _prefix(word: str) -> str:
    for pattern, roots in _FAMILIES:
        if re.fullmatch(pattern, word):
            return " | ".join(f"{root}:*" for root in roots)
    match = _PREPARATION.fullmatch(word)
    if match:
        root = match[1]
        if root in ("варен", "отварен", "отварн"):
            return "варен:* | отварен:* | отварн:*"
        return f"{root}:*"
    return f"{word}:*"


def search_products(statement: Select[Product], query: str) -> Select[Product]:
    normalized = query.lower().replace("ё", "е")
    name = func.replace(func.lower(Product.name), "ё", "е")
    brand = func.replace(func.lower(func.coalesce(Product.brand, "")), "ё", "е")
    # Only alphanumeric tokens enter tsquery syntax. Retain punctuation in
    # literal terms such as 3,2%, A_B and A/B without LIKE or regex wildcards.
    terms: list[str] = []
    for word in dict.fromkeys(normalized.split()):
        if word.isalnum():
            terms.append(f"({_prefix(word)})")
        else:
            literal = re.escape(word)
            if word[0].isalnum():
                literal = "(^|[^[:alnum:]])" + literal
            statement = statement.where(
                or_(name.regexp_match(literal), brand.regexp_match(literal))
            )
    if terms:
        tsquery = func.to_tsquery("simple", " & ".join(terms))
        statement = statement.where(
            literal_column(SEARCH_DOCUMENT).bool_op("@@")(tsquery)
        )

    # Exact name or brand first. For whole-word ties prefer staples, then
    # products whose name starts with the query. ID breaks ties in list_products.
    phrase = re.escape(normalized)
    whole = "(^|[^[:alnum:]])" + phrase + "($|[^[:alnum:]])"
    # Treat common synonyms as whole words too. A multi-word query can put
    # preparation before or after the ingredient ("вареный рис", "рис вареный").
    words = set(normalized.split())
    equivalents = {"картошка": "картофель", "яйца": "яйцо", "курица": "куриная"}
    words.update(equivalents[w] for w in equivalents if w in words)
    starts = "|".join(map(re.escape, sorted(words)))
    leads = name.regexp_match("^(" + starts + ")($|[^[:alnum:]])")
    generic = exists().where(
        ProductSource.product_id == Product.id, ProductSource.source == "usda_sr_legacy"
    )
    return statement.order_by(
        case((name == normalized, 0), (brand == normalized, 1), else_=2),
        case(
            (or_(leads, name.regexp_match(whole), brand.regexp_match(whole)), 0),
            else_=1,
        ),
        generic.desc(),
        leads.desc(),
        name.startswith(normalized, autoescape=True).desc(),
        Product.brand.is_(None).desc(),
    )
