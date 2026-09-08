import os
from pathlib import Path
from dotenv import load_dotenv

# Carica .env a prescindere dalla working directory
_backend_dir = Path(__file__).resolve().parent.parent.parent
load_dotenv(dotenv_path=_backend_dir / ".env")
load_dotenv()

class Settings:
    # Provider: 'google' | 'openai' | 'flux' (default: 'google' se GEMINI_API_KEY è presente, altrimenti 'openai')
    IMAGE_PROVIDER: str = os.getenv("IMAGE_PROVIDER", "google").lower()
    
    # OpenAI Settings
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_IMAGE_MODEL: str = os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1-mini")
    
    # Google AI Settings (Gemini / Imagen 3)
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", ""))
    GEMINI_IMAGE_MODEL: str = os.getenv("GEMINI_IMAGE_MODEL", "imagen-3.0-generate-002")

    # FAL.ai Settings (FLUX.1 Schnell)
    FAL_KEY: str = os.getenv("FAL_KEY", "")

    # Novita AI Settings (Uncensored / Community Models)
    NOVITA_API_KEY: str = os.getenv("NOVITA_API_KEY", "")
    NOVITA_MODEL: str = os.getenv("NOVITA_MODEL", "qwen-image")

settings = Settings()
