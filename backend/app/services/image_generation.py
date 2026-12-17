from dataclasses import dataclass
from openai import AsyncOpenAI
import base64
import time
import os
import asyncio
from pathlib import Path
import httpx

from app.core.ai_models import get_active_model, get_provider_spec
from app.core.config import settings
from app.core.prompts import build_prompt


@dataclass
class GenerationResult:
    image_url: str
    provider: str
    requested_model: str
    model_used: str
    used_fallback: bool = False


def _is_model_not_found_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        needle in msg
        for needle in (
            "does not exist",
            "not found",
            "not_found",
            "404",
            "deprecated",
            "no longer supported",
            "invalid model",
            "is not supported",
        )
    )


def format_friendly_generation_error(provider_id: str | None, exc: Exception) -> str:
    """
    Traduce errori grezzi degli SDK AI (es. blob JSON 429/401/404) in messaggi
    brevi, chiari e azionabili per l'interfaccia utente.
    """
    spec = get_provider_spec(provider_id or "flux")
    label = spec.label
    raw = str(exc).strip()
    low = raw.lower()

    # Messaggi già scritti in italiano pulito dal nostro codice (es. chiave mancante / credito Novita)
    if any(
        marker in low
        for marker in (
            "non configurata",
            "non trovata",
            "credito insufficiente",
            "nessuna immagine restituita",
            "timeout durante l'attesa",
        )
    ):
        return raw

    # Google Free Tier limit: 0 / quota esaurita
    if spec.id == "google" and (
        "resource_exhausted" in low or "429" in low or "quota" in low
    ):
        if "free_tier" in low or "freetier" in low or "limit: 0" in low:
            return (
                "Google AI non consente la generazione immagini sul piano gratuito (quota Free Tier = 0). "
                "Abilita il Billing su Google AI Studio oppure usa FLUX.1 Schnell o OpenAI."
            )
        return (
            "Quota temporaneamente esaurita su Google AI (429). "
            "Attendi qualche minuto oppure usa FLUX.1 Schnell o OpenAI."
        )

    # Credito / Billing / Rate limit generici
    if any(
        needle in low
        for needle in (
            "429",
            "rate limit",
            "rate_limit",
            "insufficient_quota",
            "resource_exhausted",
            "not_enough_balance",
            "insufficient balance",
            "exhausted balance",
            "billing",
            "402",
        )
    ):
        return (
            f"Credito o quota esaurita su {label}. "
            "Verifica il billing dell'account oppure seleziona un altro modello."
        )

    # API key non valida / non autorizzata
    if any(
        needle in low
        for needle in (
            "401",
            "403",
            "invalid_api_key",
            "api_key_invalid",
            "incorrect api key",
            "unauthorized",
            "permission_denied",
            "forbidden",
        )
    ):
        return (
            f"Chiave API non valida o non autorizzata per {label}. "
            f"Controlla {spec.api_key_env_vars[0]} in backend/.env."
        )

    # Modello non disponibile / deprecato
    if _is_model_not_found_error(exc):
        return (
            f"Il modello configurato per {label} non è disponibile su questo account. "
            f"Prova un altro provider o aggiorna {spec.model_env_var} in backend/.env."
        )

    # Safety / Content policy
    if any(
        needle in low
        for needle in ("safety", "content_policy", "moderation", "blocked", "prohibited")
    ):
        return (
            f"Richiesta bloccata dai filtri di sicurezza di {label}. "
            "Prova a riformulare il prompt oppure usa un altro modello."
        )

    # Errori di rete / timeout
    if any(
        needle in low
        for needle in ("timeout", "timed out", "connecterror", "name or service not known", "nodename")
    ):
        return f"Errore di connessione o timeout verso {label}. Riprova tra qualche secondo."

    # Fallback generico: prima riga pulita, senza dump JSON lunghi
    first_line = raw.splitlines()[0] if raw else "Errore sconosciuto"
    if "{" in first_line and len(first_line) > 120:
        first_line = first_line.split("{", 1)[0].strip(" .:-")
    if len(first_line) > 180:
        first_line = first_line[:177].rstrip() + "..."
    return f"Errore durante la generazione con {label}: {first_line or 'riprova più tardi'}."


def _rank_openai_image_model(model_id: str) -> tuple[int, int, str]:
    """
    Ordina i modelli immagine OpenAI scoperti dinamicamente dando priorità:
    1) alias non datati (es. gpt-image-2.6-flare prima di snapshot -2026-09-08)
    2) varianti veloci/economiche ('flare', 'mini') ideali per line-art da plotter
    3) versione più recente (ordine lessicografico inverso sul nome)
    """
    low = model_id.lower()
    is_dated = any(f"-202{y}-" in low for y in range(3, 10))
    is_fast = ("flare" in low) or ("mini" in low)
    # Punteggio più basso = priorità maggiore
    fast_rank = 0 if is_fast else 1
    dated_rank = 1 if is_dated else 0
    # Invertiamo la versione/nome per preferire es. 2.6 rispetto a 2.5 o 2
    return (dated_rank, fast_rank, model_id)


def _rank_google_image_model(model_id: str) -> tuple[int, int, str]:
    """Priorità per i modelli immagine Google: flash/lite più recenti prima."""
    low = model_id.lower()
    is_gemini = "gemini" in low
    is_flash = ("flash" in low) or ("lite" in low)
    return (0 if is_gemini else 1, 0 if is_flash else 1, model_id)


class ImageGenerationService:
    def __init__(self):
        self.openai_client = (
            AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
            if settings.OPENAI_API_KEY
            else None
        )
        # Cache in memoria se l'auto-discovery trova un modello funzionante dopo una deprecazione
        self._resolved_models: dict[str, str] = {}

    def _determine_provider(self) -> str:
        provider = settings.IMAGE_PROVIDER.lower()
        if provider in ("openai", "flux", "google", "novita"):
            return provider
        if settings.OPENAI_API_KEY:
            return "openai"
        if settings.FAL_KEY:
            return "flux"
        if settings.GEMINI_API_KEY:
            return "google"
        if settings.NOVITA_API_KEY:
            return "novita"
        return "openai"

    def _get_candidate_models(self, provider_id: str) -> list[str]:
        spec = get_provider_spec(provider_id)
        primary = self._resolved_models.get(provider_id) or get_active_model(provider_id)
        candidates = [primary]
        for fb in spec.fallback_models:
            if fb not in candidates:
                candidates.append(fb)
        return candidates

    async def generate_image(
        self,
        prompt: str,
        complexity: str = "simple",
        provider: str | None = None,
    ) -> GenerationResult:
        explicit_provider = bool(provider and provider.strip())
        selected_provider = (provider or self._determine_provider()).lower()
        requested_model = get_active_model(selected_provider)
        full_prompt = build_prompt(
            prompt=prompt,
            provider=selected_provider,
            complexity=complexity,
        )

        static_dir = str(Path(__file__).resolve().parent.parent / "static")
        os.makedirs(static_dir, exist_ok=True)
        timestamp = int(time.time() * 1000)
        filename = f"generated_{timestamp}.png"
        file_path = os.path.join(static_dir, filename)

        if selected_provider == "novita":
            print(f"[ImageGeneration] Using Novita AI ({requested_model})...")
            url, used = await self._generate_with_novita(full_prompt, file_path, filename, requested_model)
            return GenerationResult(
                image_url=url,
                provider="novita",
                requested_model=requested_model,
                model_used=used,
                used_fallback=(used != requested_model),
            )

        if selected_provider == "flux":
            print(f"[ImageGeneration] Using FAL.ai ({requested_model})...")
            url, used = await self._generate_with_flux(full_prompt, file_path, filename, requested_model)
            return GenerationResult(
                image_url=url,
                provider="flux",
                requested_model=requested_model,
                model_used=used,
                used_fallback=(used != requested_model),
            )

        if selected_provider == "google":
            print(f"[ImageGeneration] Using Google AI ({self._get_candidate_models('google')[0]})...")
            try:
                url, used = await self._generate_with_google(full_prompt, file_path, filename)
                return GenerationResult(
                    image_url=url,
                    provider="google",
                    requested_model=requested_model,
                    model_used=used,
                    used_fallback=(used != requested_model),
                )
            except Exception as e:
                print(f"[ImageGeneration] Google AI generation failed: {e}")
                # Fallback cross-provider SOLO se l'utente non ha scelto esplicitamente 'google'
                if not explicit_provider and settings.OPENAI_API_KEY:
                    print("[ImageGeneration] Auto-mode fallback to OpenAI...")
                    openai_prompt = build_prompt(prompt=prompt, provider="openai", complexity=complexity)
                    url, used = await self._generate_with_openai(openai_prompt, file_path, filename)
                    return GenerationResult(
                        image_url=url,
                        provider="openai",
                        requested_model=requested_model,
                        model_used=used,
                        used_fallback=True,
                    )
                raise e

        # Default / 'openai'
        print(f"[ImageGeneration] Using OpenAI ({self._get_candidate_models('openai')[0]})...")
        try:
            url, used = await self._generate_with_openai(full_prompt, file_path, filename)
            return GenerationResult(
                image_url=url,
                provider="openai",
                requested_model=requested_model,
                model_used=used,
                used_fallback=(used != requested_model),
            )
        except Exception as e:
            print(f"[ImageGeneration] OpenAI generation failed: {e}")
            if not explicit_provider and settings.GEMINI_API_KEY:
                print("[ImageGeneration] Auto-mode fallback to Google AI...")
                google_prompt = build_prompt(prompt=prompt, provider="google", complexity=complexity)
                url, used = await self._generate_with_google(google_prompt, file_path, filename)
                return GenerationResult(
                    image_url=url,
                    provider="google",
                    requested_model=requested_model,
                    model_used=used,
                    used_fallback=True,
                )
            raise e

    # ------------------------------------------------------------------
    # 1. FAL.ai (FLUX)
    # ------------------------------------------------------------------
    async def _generate_with_flux(
        self, full_prompt: str, file_path: str, filename: str, model: str
    ) -> tuple[str, str]:
        if not settings.FAL_KEY:
            raise ValueError(
                "FAL_KEY non configurata! Inserisci la tua chiave in backend/.env "
                "(es: FAL_KEY=... ottenibile da https://fal.ai/dashboard/keys)."
            )

        endpoint = f"https://fal.run/{model.lstrip('/')}"
        headers = {
            "Authorization": f"Key {settings.FAL_KEY}",
            "Content-Type": "application/json",
        }
        payload = {
            "prompt": full_prompt,
            "image_size": "square_hd",
            "num_inference_steps": 4,
            "num_images": 1,
            "enable_safety_checker": False,
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
            if resp.status_code != 200:
                raise ValueError(f"FAL.ai ({model}) error ({resp.status_code}): {resp.text}")

            data = resp.json()
            images = data.get("images", [])
            if not images or "url" not in images[0]:
                raise ValueError(f"Nessuna immagine restituita da FAL.ai ({model})")

            img_url = images[0]["url"]
            img_download = await client.get(img_url)
            if img_download.status_code == 200:
                with open(file_path, "wb") as f:
                    f.write(img_download.content)
                print(f"[FLUX] Image saved to: {file_path}")
                return f"/static/{filename}", model
            raise ValueError(f"Impossibile scaricare l'immagine generata da {img_url}")

    # ------------------------------------------------------------------
    # 2. Google AI (Gemini Image via generate_content + fallback Imagen)
    # ------------------------------------------------------------------
    async def _generate_with_google(
        self, full_prompt: str, file_path: str, filename: str
    ) -> tuple[str, str]:
        if not settings.GEMINI_API_KEY:
            raise ValueError(
                "GEMINI_API_KEY non trovata! Inserisci la tua chiave in backend/.env "
                "(ottenibile da https://aistudio.google.com/apikey)."
            )

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        loop = asyncio.get_running_loop()

        def _invoke_single_google_model(model_id: str) -> bytes:
            # I modelli Gemini multimodali usano generate_content con response_modalities=["IMAGE"]
            if "imagen" not in model_id.lower():
                resp = client.models.generate_content(
                    model=model_id,
                    contents=full_prompt,
                    config=types.GenerateContentConfig(
                        response_modalities=["IMAGE"],
                    ),
                )
                candidates = getattr(resp, "candidates", None) or []
                for cand in candidates:
                    content = getattr(cand, "content", None)
                    parts = getattr(content, "parts", None) or []
                    for part in parts:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            data = inline.data
                            return base64.b64decode(data) if isinstance(data, str) else bytes(data)
                raise ValueError(f"Google AI ({model_id}) non ha restituito dati immagine nella risposta.")

            # Legacy / standalone Imagen API
            resp = client.models.generate_images(
                model=model_id,
                prompt=full_prompt,
                config=types.GenerateImagesConfig(
                    number_of_images=1,
                    output_mime_type="image/png",
                    aspect_ratio="1:1",
                ),
            )
            if resp.generated_images:
                return resp.generated_images[0].image.image_bytes
            raise ValueError(f"Google AI ({model_id}) non ha restituito alcuna immagine.")

        def _discover_google_image_models(tried: set[str]) -> list[str]:
            discovered: list[str] = []
            try:
                for m in client.models.list():
                    name = (getattr(m, "name", "") or "").removeprefix("models/")
                    low = name.lower()
                    if not name or name in tried:
                        continue
                    if "image" in low or "imagen" in low:
                        discovered.append(name)
            except Exception as exc:
                print(f"[Google AI] Auto-discovery modelli non riuscita: {exc}")
                return []
            # Ordina preferendo Gemini flash/lite e versioni più recenti
            discovered.sort(key=_rank_google_image_model)
            return discovered

        def _run_with_fallback() -> tuple[bytes, str]:
            candidates = self._get_candidate_models("google")
            tried: set[str] = set()
            last_error: Exception | None = None

            for model_id in candidates:
                tried.add(model_id)
                try:
                    img_bytes = _invoke_single_google_model(model_id)
                    self._resolved_models["google"] = model_id
                    return img_bytes, model_id
                except Exception as exc:
                    last_error = exc
                    print(f"[Google AI] Model '{model_id}' failed: {exc}")
                    if not _is_model_not_found_error(exc):
                        raise exc

            # Auto-discovery se tutti i modelli configurati sono stati deprecati
            for discovered_id in _discover_google_image_models(tried):
                print(f"[Google AI] Auto-discovery retry con '{discovered_id}'...")
                try:
                    img_bytes = _invoke_single_google_model(discovered_id)
                    self._resolved_models["google"] = discovered_id
                    print(f"[Google AI] Auto-discovery riuscito: uso '{discovered_id}'")
                    return img_bytes, discovered_id
                except Exception as exc:
                    last_error = exc
                    print(f"[Google AI] Discovered model '{discovered_id}' failed: {exc}")

            if last_error:
                raise last_error
            raise ValueError("Nessun modello immagine Google AI disponibile.")

        image_bytes, used_model = await loop.run_in_executor(None, _run_with_fallback)
        with open(file_path, "wb") as f:
            f.write(image_bytes)
        print(f"[Google AI] Image saved to: {file_path} (model={used_model})")
        return f"/static/{filename}", used_model

    # ------------------------------------------------------------------
    # 3. OpenAI (GPT Image con fallback + auto-discovery su models.list())
    # ------------------------------------------------------------------
    async def _generate_with_openai(
        self, full_prompt: str, file_path: str, filename: str
    ) -> tuple[str, str]:
        if not settings.OPENAI_API_KEY:
            raise ValueError("OPENAI_API_KEY non configurata in backend/.env!")

        client = self.openai_client or AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

        async def _call_openai_model(model_id: str):
            kwargs: dict = {
                "model": model_id,
                "prompt": full_prompt,
                "n": 1,
                "size": "1024x1024",
            }
            if settings.OPENAI_IMAGE_QUALITY in ("low", "medium", "high", "auto"):
                kwargs["quality"] = settings.OPENAI_IMAGE_QUALITY

            try:
                return await client.images.generate(**kwargs)
            except Exception as exc:
                # Se il modello non accetta 'quality' (es. legacy), ritenta senza il parametro
                if "quality" in kwargs and "quality" in str(exc).lower():
                    kwargs.pop("quality", None)
                    return await client.images.generate(**kwargs)
                raise exc

        async def _discover_openai_image_models(tried: set[str]) -> list[str]:
            try:
                models_page = await client.models.list()
                candidates = [
                    m.id
                    for m in models_page.data
                    if m.id not in tried and ("gpt-image" in m.id.lower() or "dall-e" in m.id.lower())
                ]
            except Exception as exc:
                print(f"[OpenAI] Auto-discovery modelli non riuscita: {exc}")
                return []

            # Preferisce non-datati, veloci ('flare'/'mini'), e versione più alta (es. 2.6 > 2.5 > 2)
            candidates.sort(key=lambda mid: mid, reverse=True)
            candidates.sort(key=lambda mid: _rank_openai_image_model(mid)[:2])
            return candidates

        candidates = self._get_candidate_models("openai")
        tried: set[str] = set()
        response = None
        used_model = candidates[0]
        last_error: Exception | None = None

        for model_id in candidates:
            tried.add(model_id)
            try:
                response = await _call_openai_model(model_id)
                self._resolved_models["openai"] = model_id
                used_model = model_id
                break
            except Exception as exc:
                last_error = exc
                print(f"[OpenAI] Model '{model_id}' failed: {exc}")
                if not _is_model_not_found_error(exc):
                    raise exc

        # Se i modelli configurati sono obsoleti, scopri automaticamente quelli attivi sull'account
        if response is None:
            for discovered_id in await _discover_openai_image_models(tried):
                print(f"[OpenAI] Auto-discovery retry con '{discovered_id}'...")
                try:
                    response = await _call_openai_model(discovered_id)
                    self._resolved_models["openai"] = discovered_id
                    used_model = discovered_id
                    print(f"[OpenAI] Auto-discovery riuscito: uso '{discovered_id}'")
                    break
                except Exception as exc:
                    last_error = exc
                    print(f"[OpenAI] Discovered model '{discovered_id}' failed: {exc}")

        if response is None:
            if last_error:
                raise last_error
            raise ValueError("Nessun modello immagine OpenAI disponibile sul tuo account.")

        image_url = response.data[0].url
        b64_data = getattr(response.data[0], "b64_json", None)

        if b64_data:
            image_bytes = base64.b64decode(b64_data)
            with open(file_path, "wb") as f:
                f.write(image_bytes)
            print(f"[OpenAI] Image saved to: {file_path} (model={used_model})")
            return f"/static/{filename}", used_model

        if image_url:
            async with httpx.AsyncClient(timeout=30.0) as http_client:
                img_resp = await http_client.get(image_url)
                if img_resp.status_code == 200:
                    with open(file_path, "wb") as f:
                        f.write(img_resp.content)
                    print(f"[OpenAI] Image saved to: {file_path} (model={used_model})")
                    return f"/static/{filename}", used_model
                print(f"Failed to download image from {image_url}, status: {img_resp.status_code}")
                return image_url, used_model

        raise ValueError("No image data or URL returned from OpenAI")

    # ------------------------------------------------------------------
    # 4. Novita AI (Uncensored / Community Models)
    # ------------------------------------------------------------------
    async def _generate_with_novita(
        self, full_prompt: str, file_path: str, filename: str, model: str
    ) -> tuple[str, str]:
        if not settings.NOVITA_API_KEY:
            raise ValueError(
                "NOVITA_API_KEY non configurata! Inserisci la tua chiave in backend/.env "
                "(es: NOVITA_API_KEY=... ottenibile da https://novita.ai)."
            )

        from app.core.prompts import NOVITA_NEGATIVE_PROMPT

        headers = {
            "Authorization": f"Bearer {settings.NOVITA_API_KEY}",
            "Content-Type": "application/json",
        }

        model_clean = (model or "seedream-4.0").strip().lstrip("/")
        model_lower = model_clean.lower()

        # Endpoint sincrono diretto /v3/<model> (es. seedream-4.0) vs legacy /v3/async/txt2img (.safetensors)
        if model_lower.endswith(".safetensors"):
            submit_url = "https://api.novita.ai/v3/async/txt2img"
            payload = {
                "extra": {
                    "response_image_type": "png",
                },
                "request": {
                    "model_name": model_clean,
                    "prompt": full_prompt,
                    "negative_prompt": NOVITA_NEGATIVE_PROMPT,
                    "width": 1024,
                    "height": 1024,
                    "image_num": 1,
                    "steps": 25,
                    "guidance_scale": 7.5,
                    "sampler_name": "Euler a",
                    "clip_skip": 1,
                    "seed": -1,
                },
            }
        else:
            submit_url = f"https://api.novita.ai/v3/{model_clean}"
            payload = {
                "prompt": full_prompt,
                "size": "1024x1024",
                "watermark": False,
            }

        def _extract_novita_image_url(data: dict) -> str | None:
            for key in ("images", "image_urls", "data"):
                items = data.get(key)
                if isinstance(items, list) and items:
                    first = items[0]
                    if isinstance(first, str) and first.startswith("http"):
                        return first
                    if isinstance(first, dict):
                        for ukey in ("image_url", "url"):
                            if isinstance(first.get(ukey), str) and first[ukey].startswith("http"):
                                return first[ukey]
            return None

        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(submit_url, headers=headers, json=payload)
            if resp.status_code != 200:
                if "NOT_ENOUGH_BALANCE" in resp.text or "insufficient" in resp.text.lower():
                    raise ValueError(
                        "Credito insufficiente su Novita AI ($0.00). "
                        "Ricarica il credito nella sezione Billing di novita.ai per generare immagini."
                    )
                raise ValueError(f"Novita AI submission error ({resp.status_code}): {resp.text}")

            resp_data = resp.json()

            # 1) Risposta sincrona diretta (es. /v3/seedream-4.0)
            direct_url = _extract_novita_image_url(resp_data)
            if direct_url:
                dl_resp = await client.get(direct_url)
                if dl_resp.status_code == 200:
                    with open(file_path, "wb") as f:
                        f.write(dl_resp.content)
                    print(f"[ImageGeneration] Novita AI image saved to {file_path} (model={model_clean})")
                    return f"/static/{filename}", model_clean
                raise ValueError(f"Errore download immagine da Novita AI: {dl_resp.status_code}")

            # 2) Fallback: risposta asincrona con polling task_id
            task_id = resp_data.get("task_id") or resp_data.get("data", {}).get("task_id")
            if not task_id:
                raise ValueError(f"Nessuna immagine o task_id restituito da Novita AI: {resp_data}")

            print(f"[ImageGeneration] Novita AI task submitted ({model_clean}): {task_id}, polling result...")
            result_url = f"https://api.novita.ai/v3/async/task-result?task_id={task_id}"

            last_status = "Inizializzazione"
            for attempt in range(1, 61):
                await asyncio.sleep(2.0)
                try:
                    poll_resp = await client.get(result_url, headers=headers)
                except Exception as e:
                    print(f"[ImageGeneration] Errore di rete durante polling Novita: {e}")
                    continue

                if poll_resp.status_code != 200:
                    continue

                poll_data = poll_resp.json()
                task_status = poll_data.get("task", {}).get("status")
                if task_status:
                    last_status = task_status

                if attempt % 5 == 0 or attempt == 1:
                    print(f"[ImageGeneration] Novita AI polling {attempt*2}s: {task_status}")

                if task_status == "TASK_STATUS_SUCCEED":
                    img_url = _extract_novita_image_url(poll_data)
                    if not img_url:
                        raise ValueError("Nessuna immagine restituita da Novita AI")

                    dl_resp = await client.get(img_url)
                    if dl_resp.status_code == 200:
                        with open(file_path, "wb") as f:
                            f.write(dl_resp.content)
                        print(f"[ImageGeneration] Novita AI image saved to {file_path} (model={model_clean})")
                        return f"/static/{filename}", model_clean
                    raise ValueError(f"Errore download immagine da Novita AI: {dl_resp.status_code}")

                if task_status == "TASK_STATUS_FAILED":
                    reason = poll_data.get("task", {}).get("reason", "Unknown error")
                    raise ValueError(f"Novita AI task fallito: {reason}")

            raise TimeoutError(
                f"Timeout durante l'attesa dell'immagine da Novita AI "
                f"(server in coda/sovraccarichi, ultimo stato: {last_status})"
            )


image_generation_service = ImageGenerationService()
