from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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


@app.get("/api/health")
def health_check():
    """Health check endpoint for verifying mobile-to-backend connectivity."""
    return {
        "status": "ok",
        "service": "FinSight API",
    }


if __name__ == "__main__":
    import uvicorn
    # Bind to 0.0.0.0 so the server is accessible from mobile devices on the same local network
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
