from fastapi import FastAPI

from bot.db.query.orm import select_recent_orders

app = FastAPI(title="Kwork Manager Bot API")


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/orders")
async def orders() -> list[dict]:
    rows = await select_recent_orders()
    return [
        {
            "id": row.id,
            "external_id": row.external_id,
            "title": row.title,
            "score": row.ai_score,
            "relevant": row.is_relevant,
        }
        for row in rows
    ]
