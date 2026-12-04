"""Combined A1–B2 Polish vocabulary dataset (3,500+ curated words)."""

from .a1 import A1_WORDS
from .a1_extra import A1_EXTRA_WORDS
from .a1_exp2 import A1_EXP2_WORDS
from .a2 import A2_WORDS
from .a2_extra import A2_EXTRA_WORDS
from .a2_exp2 import A2_EXP2_WORDS
from .b1 import B1_WORDS
from .b1_extra import B1_EXTRA_WORDS
from .b1_exp2 import B1_EXP2_WORDS
from .b1_exp3 import B1_EXP3_WORDS
from .b2 import B2_WORDS
from .b2_extra import B2_EXTRA_WORDS
from .b2_exp2 import B2_EXP2_WORDS
from .b2_exp3 import B2_EXP3_WORDS
from .b1_b2_pack import EXTRA_PACK_ALL

_RAW_WORDS = [
    *A1_WORDS,
    *A1_EXTRA_WORDS,
    *A1_EXP2_WORDS,
    *A2_WORDS,
    *A2_EXTRA_WORDS,
    *A2_EXP2_WORDS,
    *B1_WORDS,
    *B1_EXTRA_WORDS,
    *B1_EXP2_WORDS,
    *B1_EXP3_WORDS,
    *B2_WORDS,
    *B2_EXTRA_WORDS,
    *B2_EXP2_WORDS,
    *B2_EXP3_WORDS,
    *EXTRA_PACK_ALL,
]

# Deduplicate by normalized Polish headword while preserving level order (A1 -> B2)
_seen: set[str] = set()
ALL_WORDS = []
for _w in _RAW_WORDS:
    _key = _w["polish"].strip().lower()
    if _key not in _seen:
        _seen.add(_key)
        ALL_WORDS.append(_w)

__all__ = ["ALL_WORDS"]
