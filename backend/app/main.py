from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.auth import router as auth_router
from app.finance_api import router as finance_router
from app.personal_finance_api import router as personal_finance_router
from app.analytics_api import router as analytics_router
from app.database import check_db_connection

app = FastAPI(
    title="FinSight API",
    description="Backend API for FinSight - AI-Powered Personal Financial Management Platform",
    version="0.1.0",
)

# Enable CORS so the React Native / Expo mobile application can connect
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(finance_router)
app.include_router(personal_finance_router)
app.include_router(analytics_router)


@app.get("/api/health")
def health_check():
    """Health check endpoint for verifying mobile-to-backend connectivity."""
    return {
        "status": "ok",
        "service": "FinSight API",
    }


@app.get("/api/health/database")
def database_health_check():
    """
    Database connectivity check endpoint.
    Returns 200 OK when database is reachable, or 503 Service Unavailable when unreachable.
    Does not expose credentials or connection details.
    """
    is_connected = check_db_connection()
    if is_connected:
        return {
            "status": "ok",
            "database": "connected",
        }
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "status": "unhealthy",
            "database": "disconnected",
        },
    )


if __name__ == "__main__":
    import uvicorn
    # Bind to 0.0.0.0 so the server is accessible from mobile devices on the same local network
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
