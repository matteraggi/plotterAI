#!/usr/bin/env python3
"""
Genera un QR Code vettoriale (SVG) e un'etichetta HTML stampabile da incollare
sul Mini-Plotter per aprire subito l'interfaccia web dallo smartphone.

Uso:
    python3 deploy/generate_qr.py --url http://plotterpi.local:8000
    python3 deploy/generate_qr.py --url http://plotterpi.local --output deploy/plotter_qr.html
"""

from __future__ import annotations

import argparse
import html
from pathlib import Path
import shutil
import subprocess
import sys


def _generate_svg_with_python_qrcode(url: str) -> tuple[str, str]:
    import qrcode
    import qrcode.image.svg

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)

    # SVG vettoriale nitido (perfetto per stampa)
    factory = qrcode.image.svg.SvgPathImage
    img = qr.make_image(image_factory=factory)
    svg_str = img.to_string(encoding="unicode")

    # Anteprima ASCII per terminale
    matrix = qr.get_matrix()
    ascii_lines = ["".join("██" if cell else "  " for cell in row) for row in matrix]
    return svg_str, "\n".join(ascii_lines)


def _generate_svg_with_qrencode(url: str) -> tuple[str, str]:
    svg_proc = subprocess.run(
        ["qrencode", "-t", "SVG", "-m", "2", "-l", "M", "-o", "-", url],
        capture_output=True,
        text=True,
        check=True,
    )
    ascii_proc = subprocess.run(
        ["qrencode", "-t", "UTF8", "-m", "1", "-l", "M", url],
        capture_output=True,
        text=True,
        check=True,
    )
    return svg_proc.stdout, ascii_proc.stdout


def build_printable_html(url: str, svg_markup: str) -> str:
    safe_url = html.escape(url)
    return f"""<!DOCTYPE html>
<html lang="it">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>PlotterAI — Etichetta QR Code</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #f4f4f5;
      color: #18181b;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      padding: 24px;
      gap: 16px;
    }}
    .label-card {{
      width: 68mm;
      background: #ffffff;
      border: 1.5px solid #18181b;
      border-radius: 10px;
      padding: 6mm;
      text-align: center;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.08);
    }}
    .brand {{
      font-size: 16pt;
      font-weight: 800;
      letter-spacing: -0.02em;
      margin-bottom: 1.5mm;
    }}
    .subtitle {{
      font-size: 8.5pt;
      color: #52525b;
      margin-bottom: 4mm;
    }}
    .qr-box {{
      width: 48mm;
      height: 48mm;
      margin: 0 auto 3.5mm auto;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .qr-box svg {{
      width: 100%;
      height: 100%;
    }}
    .url {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 8.5pt;
      font-weight: 600;
      padding: 1.5mm 2.5mm;
      background: #f4f4f5;
      border-radius: 5px;
      word-break: break-all;
    }}
    .hint {{
      font-size: 7.5pt;
      color: #71717a;
      margin-top: 2.5mm;
    }}
    .print-btn {{
      padding: 10px 20px;
      border: none;
      border-radius: 10px;
      background: #4f46e5;
      color: #ffffff;
      font-weight: 600;
      cursor: pointer;
    }}
    @media print {{
      body {{ background: #ffffff; padding: 0; }}
      .label-card {{ box-shadow: none; }}
      .print-btn {{ display: none; }}
    }}
  </style>
</head>
<body>
  <div class="label-card">
    <div class="brand">plotterAI</div>
    <div class="subtitle">Inquadra per disegnare su carta</div>
    <div class="qr-box">
      {svg_markup}
    </div>
    <div class="url">{safe_url}</div>
    <div class="hint">Connettiti alla stessa Wi-Fi del plotter</div>
  </div>
  <button class="print-btn" onclick="window.print()">Stampa Etichetta</button>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera QR Code stampabile per PlotterAI")
    parser.add_argument(
        "--url",
        default="http://plotterpi.local:8000",
        help="URL dell'interfaccia web sul Raspberry Pi (default: http://plotterpi.local:8000)",
    )
    parser.add_argument(
        "--output",
        default=str(Path(__file__).resolve().parent / "plotter_qr.html"),
        help="File HTML stampabile di output (crea anche il relativo .svg)",
    )
    parser.add_argument(
        "--no-ascii",
        action="store_true",
        help="Non stampare il QR in terminale",
    )
    args = parser.parse_args()

    svg_markup: str
    ascii_qr: str

    try:
        svg_markup, ascii_qr = _generate_svg_with_python_qrcode(args.url)
    except ImportError:
        if shutil.which("qrencode"):
            svg_markup, ascii_qr = _generate_svg_with_qrencode(args.url)
        else:
            print(
                "Errore: installa 'qrcode' (pip install qrcode) oppure 'qrencode' (sudo apt install qrencode).",
                file=sys.stderr,
            )
            return 1

    html_path = Path(args.output)
    svg_path = html_path.with_suffix(".svg")
    html_path.parent.mkdir(parents=True, exist_ok=True)

    svg_path.write_text(svg_markup, encoding="utf-8")
    html_path.write_text(build_printable_html(args.url, svg_markup), encoding="utf-8")

    print(f"QR Code generato per: {args.url}")
    print(f"  - SVG vettoriale : {svg_path}")
    print(f"  - Etichetta HTML : {html_path}")
    if not args.no_ascii:
        print("\n" + ascii_qr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
