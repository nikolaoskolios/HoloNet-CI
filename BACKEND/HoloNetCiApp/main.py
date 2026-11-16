import os
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from .exceptions import DomainError
from .rate_limit import limiter
from .routers import auth, test_results, admin, users


load_dotenv(Path(__file__).resolve().parent.parent / '.env')

app = FastAPI()

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)


@app.exception_handler(DomainError)
async def domain_error_handler(request, exc: DomainError):
    return JSONResponse(status_code=exc.status_code, content={'detail': exc.detail})

# Configurable per-environment (see .env) rather than hardcoded, so a real
# deployment just sets its actual frontend domain(s) without a code change.
cors_origins = [origin.strip() for origin in os.environ['CORS_ORIGINS'].split(',')]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)

@app.get("/healthy")
def health_check():
    return {'status': 'Healthy'}


app.include_router(auth.router)
app.include_router(test_results.router)
app.include_router(admin.router)
app.include_router(users.router)
