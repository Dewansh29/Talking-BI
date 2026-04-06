# main.py
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.api.routes import router
from backend.core.database import engine, Base

Base.metadata.create_all(bind=engine)

app = FastAPI(title="TALKING BI API")

# Add this block to allow your frontend to talk to your backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # In production, put your frontend URL here
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
@app.get("/health")
def health_check():
    return {"status": "TALKING BI Backend is up and running!"}