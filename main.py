import uvicorn

from app.api import create_app
from app.ui.workspace import install
from app.core.config import Settings

settings = Settings()
app = create_app(settings)

install(app)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=settings.port, access_log=False)
