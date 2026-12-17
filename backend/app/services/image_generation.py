from openai import AsyncOpenAI
import base64
import time
import os
import asyncio
from pathlib import Path
import httpx
from app.core.config import settings
from app.core.prompts import build_prompt, PLOTTER_SYSTEM_PROMPT, PRESET_SIMPLE, PRESET_COMPLEX


class ImageGenerationService:
    def __init__(self):
        self.openai_client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY) if settings.OPENAI_API_KEY else None
        self.openai_model = settings.OPENAI_IMAGE_MODEL

    def _determine_provider(self) -> str:
        provider = settings.IMAGE_PROVIDER.lower()
        if provider == "google":
            return "google"
        if provider == "openai":
            return "openai"
        # Modalità automatica: se GEMINI_API_KEY è configurata usa Google, altrimenti OpenAI
        if settings.GEMINI_API_KEY:
            return "google"
        return "openai"

    async def generate_image(self, prompt: str, complexity: str = "simple", provider: str | None = None) -> str:
        selected_provider = (provider or self._determine_provider()).lower()
        full_prompt = build_prompt(prompt=prompt, provider=selected_provider, complexity=complexity)
        
        static_dir = str(Path(__file__).resolve().parent.parent / "static")
        os.makedirs(static_dir, exist_ok=True)
        timestamp = int(time.time() * 1000)
        filename = f"generated_{timestamp}.png"
        file_path = os.path.join(static_dir, filename)

        if selected_provider == "novita":
            print(f"[ImageGeneration] Using Novita AI ({settings.NOVITA_MODEL})...")
            try:
                return await self._generate_with_novita(full_prompt, file_path, filename)
            except Exception as e:
                print(f"[ImageGeneration] Novita AI generation failed: {e}")
                raise e
        elif selected_provider == "flux":
            print(f"[ImageGeneration] Using FLUX.1 Schnell...")
            try:
                return await self._generate_with_flux(full_prompt, file_path, filename)
            except Exception as e:
                print(f"[ImageGeneration] FLUX generation failed: {e}")
                raise e
        elif selected_provider == "google":
            print(f"[ImageGeneration] Using Google AI ({settings.GEMINI_IMAGE_MODEL})...")
            try:
                return await self._generate_with_google(full_prompt, file_path, filename)
            except Exception as e:
                print(f"[ImageGeneration] Google AI generation failed: {e}")
                if settings.OPENAI_API_KEY:
                    print("[ImageGeneration] Falling back to OpenAI...")
                    openai_prompt = build_prompt(prompt=prompt, provider="openai", complexity=complexity)
                    return await self._generate_with_openai(openai_prompt, file_path, filename)
                raise e
        else:
            print(f"[ImageGeneration] Using OpenAI ({self.openai_model})...")
            try:
                return await self._generate_with_openai(full_prompt, file_path, filename)
            except Exception as e:
                print(f"[ImageGeneration] OpenAI generation failed: {e}")
                if settings.GEMINI_API_KEY:
                    print("[ImageGeneration] Falling back to Google AI...")
                    google_prompt = build_prompt(prompt=prompt, provider="google", complexity=complexity)
                    return await self._generate_with_google(google_prompt, file_path, filename)
                raise e

    async def _generate_with_flux(self, full_prompt: str, file_path: str, filename: str) -> str:
        if not settings.FAL_KEY:
            raise ValueError(
                "FAL_KEY non configurata! Inserisci la tua chiave in backend/.env "
                "(es: FAL_KEY=... ottenibile da https://fal.ai/dashboard/keys)."
            )

        endpoint = "https://fal.run/fal-ai/flux/schnell"
        headers = {
            "Authorization": f"Key {settings.FAL_KEY}",
            "Content-Type": "application/json"
        }
        payload = {
            "prompt": full_prompt,
            "image_size": "square_hd",
            "num_inference_steps": 4,
            "num_images": 1,
            "enable_safety_checker": False
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
            if resp.status_code != 200:
                raise ValueError(f"FAL.ai FLUX error ({resp.status_code}): {resp.text}")

            data = resp.json()
            images = data.get("images", [])
            if not images or "url" not in images[0]:
                raise ValueError("Nessuna immagine restituita da FAL.ai FLUX")

            img_url = images[0]["url"]
            img_download = await client.get(img_url)
            if img_download.status_code == 200:
                with open(file_path, "wb") as f:
                    f.write(img_download.content)
                print(f"[FLUX] Image saved to: {file_path}")
                return f"/static/{filename}"
            else:
                raise ValueError(f"Impossibile scaricare l'immagine generata da {img_url}")

    async def _generate_with_google(self, full_prompt: str, file_path: str, filename: str) -> str:
        if not settings.GEMINI_API_KEY:
            raise ValueError(
                "GEMINI_API_KEY non trovata! Inserisci la tua chiave in backend/.env "
                "(es: GEMINI_API_KEY=AIzaSy... gratuita da https://aistudio.google.com/apikey)."
            )

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        model = settings.GEMINI_IMAGE_MODEL

        loop = asyncio.get_running_loop()

        def _call_imagen():
            try:
                return client.models.generate_images(
                    model=model,
                    prompt=full_prompt,
                    config=types.GenerateImagesConfig(
                        number_of_images=1,
                        output_mime_type="image/png",
                        aspect_ratio="1:1"
                    )
                )
            except Exception as ex:
                fallback = "imagen-3.0-generate-002"
                if model != fallback:
                    print(f"[Google AI] Model '{model}' error: {ex}. Retrying with '{fallback}'...")
                    return client.models.generate_images(
                        model=fallback,
                        prompt=full_prompt,
                        config=types.GenerateImagesConfig(
                            number_of_images=1,
                            output_mime_type="image/png",
                            aspect_ratio="1:1"
                        )
                    )
                raise ex

        response = await loop.run_in_executor(None, _call_imagen)

        if response.generated_images:
            image_bytes = response.generated_images[0].image.image_bytes
            with open(file_path, "wb") as f:
                f.write(image_bytes)
            print(f"[Google AI] Image saved to: {file_path}")
            return f"/static/{filename}"

        raise ValueError("Google AI non ha restituito alcuna immagine.")

    async def _generate_with_openai(self, full_prompt: str, file_path: str, filename: str) -> str:
        if not settings.OPENAI_API_KEY:
            raise ValueError("OPENAI_API_KEY non configurata in backend/.env!")

        client = self.openai_client or AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

        try:
            try:
                response = await client.images.generate(
                    model=self.openai_model,
                    prompt=full_prompt,
                    n=1,
                    size="1024x1024"
                )
            except Exception as e:
                if self.openai_model != "dall-e-3":
                    print(f"Model '{self.openai_model}' failed ({e}). Falling back to 'dall-e-3'...")
                    response = await client.images.generate(
                        model="dall-e-3",
                        prompt=full_prompt,
                        n=1,
                        size="1024x1024"
                    )
                else:
                    raise e

            image_url = response.data[0].url
            b64_data = getattr(response.data[0], "b64_json", None)

            if b64_data:
                image_bytes = base64.b64decode(b64_data)
                with open(file_path, "wb") as f:
                    f.write(image_bytes)
                return f"/static/{filename}"

            if image_url:
                async with httpx.AsyncClient(timeout=30.0) as http_client:
                    img_resp = await http_client.get(image_url)
                    if img_resp.status_code == 200:
                        with open(file_path, "wb") as f:
                            f.write(img_resp.content)
                        return f"/static/{filename}"
                    else:
                        print(f"Failed to download image from {image_url}, status: {img_resp.status_code}")
                        return image_url

            raise ValueError("No image data or URL returned from OpenAI")
        except Exception as e:
            print(f"Error generating image with OpenAI: {e}")
            raise e

    async def _generate_with_novita(self, full_prompt: str, file_path: str, filename: str) -> str:
        if not settings.NOVITA_API_KEY:
            raise ValueError(
                "NOVITA_API_KEY non configurata! Inserisci la tua chiave in backend/.env "
                "(es: NOVITA_API_KEY=... ottenibile da https://novita.ai)."
            )

        from app.core.prompts import NOVITA_NEGATIVE_PROMPT

        headers = {
            "Authorization": f"Bearer {settings.NOVITA_API_KEY}",
            "Content-Type": "application/json"
        }

        # Se il modello è qwen-image (default raccomandato da Novita per massima velocità e zero code)
        model_setting = (settings.NOVITA_MODEL or "qwen-image").lower()
        if "qwen" in model_setting or not model_setting.endswith(".safetensors"):
            submit_url = "https://api.novita.ai/v3/async/qwen-image-txt2img"
            payload = {
                "prompt": full_prompt,
                "size": "1024*1024"
            }
        else:
            # Checkpoint custom Stable Diffusion (es. .safetensors da Civitai / Novita library)
            submit_url = "https://api.novita.ai/v3/async/txt2img"
            payload = {
                "extra": {
                    "response_image_type": "png"
                },
                "request": {
                    "model_name": settings.NOVITA_MODEL,
                    "prompt": full_prompt,
                    "negative_prompt": NOVITA_NEGATIVE_PROMPT,
                    "width": 1024,
                    "height": 1024,
                    "image_num": 1,
                    "steps": 25,
                    "guidance_scale": 7.5,
                    "sampler_name": "Euler a",
                    "clip_skip": 1,
                    "seed": -1
                }
            }

        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(submit_url, headers=headers, json=payload)
            if resp.status_code != 200:
                if "NOT_ENOUGH_BALANCE" in resp.text:
                    raise ValueError("Credito insufficiente su Novita AI ($0.00). Ricarica il credito nella sezione Billing di novita.ai per generare immagini.")
                raise ValueError(f"Novita AI submission error ({resp.status_code}): {resp.text}")

            task_data = resp.json()
            task_id = task_data.get("task_id")
            if not task_id:
                raise ValueError(f"Nessun task_id restituito da Novita AI: {task_data}")

            print(f"[ImageGeneration] Novita AI task submitted ({model_setting}): {task_id}, polling result...")
            result_url = f"https://api.novita.ai/v3/async/task-result?task_id={task_id}"

            # Polling del risultato per max 120 secondi (2s interval)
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
                    images = poll_data.get("images", [])
                    if not images or "image_url" not in images[0]:
                        raise ValueError("Nessuna immagine restituita da Novita AI")
                    img_url = images[0]["image_url"]

                    # Download e salvataggio locale
                    dl_resp = await client.get(img_url)
                    if dl_resp.status_code == 200:
                        with open(file_path, "wb") as f:
                            f.write(dl_resp.content)
                        print(f"[ImageGeneration] Novita AI image saved to {file_path}")
                        return f"/static/{filename}"
                    else:
                        raise ValueError(f"Errore download immagine da Novita AI: {dl_resp.status_code}")

                elif task_status == "TASK_STATUS_FAILED":
                    reason = poll_data.get("task", {}).get("reason", "Unknown error")
                    raise ValueError(f"Novita AI task fallito: {reason}")

            raise TimeoutError(f"Timeout durante l'attesa dell'immagine da Novita AI (server in coda/sovraccarichi, ultimo stato: {last_status})")

image_generation_service = ImageGenerationService()
