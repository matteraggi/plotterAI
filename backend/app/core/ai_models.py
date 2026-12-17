"""
REGISTRO CENTRALIZZATO MODELLI AI (Single Source of Truth)
==========================================================
Tutti i provider, gli ID modello di default, i fallback e le variabili d'ambiente
sono definiti QUI in un unico posto.

Per sovrascrivere un modello senza toccare il codice basta impostare la relativa
variabile in backend/.env (es. OPENAI_IMAGE_MODEL=gpt-image-2.6-flare).
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Any


@dataclass(frozen=True)
class AIProviderSpec:
    id: str
    label: str
    description: str
    model_env_var: str
    default_model: str
    fallback_models: tuple[str, ...]
    api_key_env_vars: tuple[str, ...]
    badge: str | None = None


# Ordine mostrato nella UI (OpenAI per primo come default standard)
AI_PROVIDERS: tuple[AIProviderSpec, ...] = (
    AIProviderSpec(
        id="openai",
        label="OpenAI",
        badge="Consigliato",
        description="GPT Image (ottima fedeltà al prompt)",
        model_env_var="OPENAI_IMAGE_MODEL",
        default_model="gpt-image-2.6-flare",
        fallback_models=(
            "gpt-image-2.5-flare",
            "gpt-image-2",
            "gpt-image-2.6-sunburst",
        ),
        api_key_env_vars=("OPENAI_API_KEY",),
    ),
    AIProviderSpec(
        id="flux",
        label="FLUX.1 Schnell",
        badge="Economico",
        description="Veloce ed economico (~$0.003/img) via FAL.ai",
        model_env_var="FAL_IMAGE_MODEL",
        default_model="fal-ai/flux/schnell",
        fallback_models=(),
        api_key_env_vars=("FAL_KEY",),
    ),
    AIProviderSpec(
        id="google",
        label="Google AI",
        badge="Gemini",
        description="Generazione 2D pulita via Google AI Studio",
        model_env_var="GEMINI_IMAGE_MODEL",
        default_model="gemini-2.5-flash-image",
        fallback_models=(
            "gemini-2.5-flash-image-preview",
            "imagen-3.0-generate-002",
        ),
        api_key_env_vars=("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    ),
    AIProviderSpec(
        id="novita",
        label="Novita AI",
        badge="Seedream",
        description="Seedream 4.0 su Novita AI (veloce, diretto)",
        model_env_var="NOVITA_MODEL",
        default_model="seedream-4.0",
        fallback_models=(),
        api_key_env_vars=("NOVITA_API_KEY",),
    ),
)

AI_PROVIDERS_BY_ID: dict[str, AIProviderSpec] = {spec.id: spec for spec in AI_PROVIDERS}


def get_provider_spec(provider_id: str) -> AIProviderSpec:
    key = (provider_id or "google").lower()
    return AI_PROVIDERS_BY_ID.get(key, AI_PROVIDERS_BY_ID["google"])


def get_active_model(provider_id: str) -> str:
    """Restituisce il modello attivo per il provider: env var se impostata, altrimenti default."""
    spec = get_provider_spec(provider_id)
    env_val = os.getenv(spec.model_env_var, "").strip()
    return env_val or spec.default_model


def is_provider_configured(provider_id: str) -> bool:
    """Verifica se almeno una API key del provider è presente in ambiente/.env."""
    spec = get_provider_spec(provider_id)
    return any(bool(os.getenv(var, "").strip()) for var in spec.api_key_env_vars)


def get_provider_catalog() -> list[dict[str, Any]]:
    """
    Esporta il catalogo provider/modelli per la UI (GET /models).
    Non espone mai le API key, solo un booleano 'configured'.
    """
    catalog: list[dict[str, Any]] = []
    for spec in AI_PROVIDERS:
        catalog.append(
            {
                "id": spec.id,
                "label": spec.label,
                "badge": spec.badge,
                "description": spec.description,
                "active_model": get_active_model(spec.id),
                "model_env_var": spec.model_env_var,
                "configured": is_provider_configured(spec.id),
            }
        )
    return catalog
