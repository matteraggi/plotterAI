import os
from pathlib import Path
from dotenv import load_dotenv

# Carica .env a prescindere dalla working directory (prima di leggere i modelli)
_backend_dir = Path(__file__).resolve().parent.parent.parent
load_dotenv(dotenv_path=_backend_dir / ".env")
load_dotenv()

from app.core.ai_models import get_active_model


class Settings:
    # Provider di default quando la richiesta non lo specifica esplicitamente
    IMAGE_PROVIDER: str = os.getenv("IMAGE_PROVIDER", "openai").lower()

    # OpenAI Settings
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_IMAGE_MODEL: str = get_active_model("openai")
    # 'low' è ideale per disegni B/N monoline da plotter (3-4x più economico e veloce)
    OPENAI_IMAGE_QUALITY: str = os.getenv("OPENAI_IMAGE_QUALITY", "low").lower()

    # Google AI Settings (Gemini Image / Imagen)
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", ""))
    GEMINI_IMAGE_MODEL: str = get_active_model("google")

    # FAL.ai Settings (FLUX)
    FAL_KEY: str = os.getenv("FAL_KEY", "")
    FAL_IMAGE_MODEL: str = get_active_model("flux")

    # Novita AI Settings (Uncensored / Community Models)
    NOVITA_API_KEY: str = os.getenv("NOVITA_API_KEY", "")
    NOVITA_MODEL: str = get_active_model("novita")


settings = Settings()
