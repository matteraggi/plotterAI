"""
CENTRALIZZAZIONE PROMPT PLOTTER AI
==================================
Modifica qui i prompt e i vincoli di generazione per ciascun modello AI.
Ogni provider ha la sua struttura specifica per ottenere linee pulite, sottili (monoline)
ed evitare riempimenti, ombreggiature e tratteggi che bloccano o rallentano il plotter.
"""

# ==============================================================================
# 1. FLUX.1 SCHNELL (FAL.ai)
# ==============================================================================
# FLUX è un modello di diffusione visiva a 4 step: risponde meglio a keyword
# visive dirette all'inizio del prompt, evitando introduzioni colloquiali ("You are a...").

FLUX_PROMPT_TEMPLATE = (
    "Minimalist monoline pen plotter line art of {subject}. {style}. "
    "Ultra-thin uniform 1px hairline black contour lines on pure stark solid white paper (#FFFFFF). "
    "Crisp architectural drafting style. "
    "STRICT NEGATIVES: Completely unshaded, absolutely NO solid black fills, NO black silhouettes, "
    "NO shading, NO hatching, NO cross-hatching, NO stippling, NO gradients, NO shadows, NO 3D volume, NO gray anti-aliasing."
)

FLUX_STYLE_SIMPLE = (
    "Style: Extreme minimalist continuous line art icon, few essential single strokes, "
    "large open white space, zero interior clutter, clean simple contours"
)

FLUX_STYLE_COMPLEX = (
    "Style: Detailed technical line drawing, blueprint schematic outline, "
    "intricate thin contour paths, unshaded mechanical linework"
)


# ==============================================================================
# 2. GOOGLE AI (Imagen 3 / Gemini Flash Image)
# ==============================================================================
# Google AI segue molto bene le descrizioni formali del soggetto e i vincoli grafici 2D.

GOOGLE_PROMPT_TEMPLATE = (
    "A clean 2D vector-style pen plotter illustration of {subject}. {style}. "
    "Single-stroke black ink contour lines on pure stark white background (#FFFFFF). "
    "Architectural line art drawing, strictly unshaded, flat 2D outlines. "
    "CRITICAL CONSTRAINTS: Absolutely no 3D effects, no volume, no shading, no cross-hatching, "
    "no gray tones, no solid black filled areas, no filled shapes."
)

GOOGLE_STYLE_SIMPLE = (
    "Composition: Minimalist icon, single continuous line drawing, clean sparse outlines, "
    "maximum white space"
)

GOOGLE_STYLE_COMPLEX = (
    "Composition: Detailed technical drafting, intricate open contour paths, "
    "patent drawing style, fine unshaded linework"
)


# ==============================================================================
# 3. OPENAI (GPT-Image-1-Mini / DALL-E 3)
# ==============================================================================
# I modelli OpenAI tendono ad abbellire e aggiungere sfumature: servono vincoli
# molto rigidi per forzare uno stile vettoriale 2D a tratto singolo.

OPENAI_PROMPT_TEMPLATE = (
    "Strict minimalist 2D black and white vector line art of {subject} for pen plotting. {style}. "
    "Hairline single-stroke black contour lines, pure solid white background #FFFFFF. "
    "CRITICAL: Absolutely zero shading, zero fills, zero textures, no drop shadows, no 3D volume, "
    "no grayscale, open outlines only."
)

OPENAI_STYLE_SIMPLE = (
    "Style: Simple minimalist icon, essential line contours, minimal detail"
)

OPENAI_STYLE_COMPLEX = (
    "Style: Intricate technical line illustration, detailed open linework"
)


# ==============================================================================
# 4. NOVITA AI (Uncensored / Community Models)
# ==============================================================================
NOVITA_PROMPT_TEMPLATE = (
    "minimalist 2D black and white pen plotter line art of {subject}, {style}, "
    "clean continuous hairline black ink contour lines, stark pure solid white background, monochrome, high contrast vector drawing"
)

NOVITA_STYLE_SIMPLE = (
    "minimalist single stroke icon, clean sparse outlines, large open white space, zero interior clutter"
)

NOVITA_STYLE_COMPLEX = (
    "detailed technical line drawing, intricate contour paths, fine unshaded linework, expressive outlines"
)

NOVITA_NEGATIVE_PROMPT = (
    "color, shading, gradients, shadows, 3d render, photorealistic, gray, grayscale, noise, blur, textured background"
)


# ==============================================================================
# FUNZIONE CENTRALE DI COSTRUZIONE PROMPT
# ==============================================================================
def build_prompt(prompt: str, provider: str = "google", complexity: str = "simple") -> str:
    """
    Costruisce il prompt ottimizzato in base al provider AI scelto (flux, google, openai, novita)
    e al livello di complessità (simple, complex).
    """
    prov = (provider or "google").lower()
    comp = (complexity or "simple").lower()

    if prov == "novita":
        style = NOVITA_STYLE_COMPLEX if comp == "complex" else NOVITA_STYLE_SIMPLE
        return NOVITA_PROMPT_TEMPLATE.format(subject=prompt, style=style)

    elif prov == "flux":
        style = FLUX_STYLE_COMPLEX if comp == "complex" else FLUX_STYLE_SIMPLE
        return FLUX_PROMPT_TEMPLATE.format(subject=prompt, style=style)
        
    elif prov == "openai":
        style = OPENAI_STYLE_COMPLEX if comp == "complex" else OPENAI_STYLE_SIMPLE
        return OPENAI_PROMPT_TEMPLATE.format(subject=prompt, style=style)
        
    else:  # default 'google'
        style = GOOGLE_STYLE_COMPLEX if comp == "complex" else GOOGLE_STYLE_SIMPLE
        return GOOGLE_PROMPT_TEMPLATE.format(subject=prompt, style=style)


# Retrocompatibilità per codice preesistente
PLOTTER_SYSTEM_PROMPT = GOOGLE_PROMPT_TEMPLATE
PRESET_SIMPLE = GOOGLE_STYLE_SIMPLE
PRESET_COMPLEX = GOOGLE_STYLE_COMPLEX
