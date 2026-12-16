"""Product recommendations and side-by-side comparison. Public: no login needed, like the rest of the catalogue.

Both are decided by fixed rules in the backend (see services/recommendation_rules.py). No language model is involved.
"""
from fastapi import APIRouter

from app.api.deps import DbSession
from app.schemas.recommendation import CompareData, CompareIn, RecommendationData, RecommendationIn
from app.services import recommendation_service

router = APIRouter(tags=["Recommendations"])


@router.post("/recommendations", response_model=RecommendationData)
def recommend_products(body: RecommendationIn, db: DbSession):
    """Rank in-stock products of a category for a use case (for example machine_learning) and a budget.

    Hard limits (budget, stock, minimum RAM, graphics card required) remove products first. The rest get marks
    from the versioned rulebook, using only specifications stored in the database. A spec the shop did not record
    is reported under missing_information, never guessed.
    """
    return recommendation_service.recommend(db, body)


@router.post("/products/compare", response_model=CompareData)
def compare_products(body: CompareIn, db: DbSession):
    """Show 2 to 5 products side by side. Values are exactly what the shop stored; a missing value is null."""
    return recommendation_service.compare(db, body)
