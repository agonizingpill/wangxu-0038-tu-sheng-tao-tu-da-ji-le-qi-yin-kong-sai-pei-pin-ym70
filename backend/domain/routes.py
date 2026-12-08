"""Mount workshop inventory, bench trials and stock handoff."""
from fastapi import APIRouter
from domain import (
    handoff_routes, inventory_routes, model_routes, recall_routes, session_routes, tone_routes,
)

router = APIRouter()
for section in (
    inventory_routes, session_routes, tone_routes, model_routes, handoff_routes, recall_routes,
):
    router.include_router(section.router)
