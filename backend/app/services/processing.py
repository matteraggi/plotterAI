import cv2
import numpy as np
import os

class ProcessingService:
    def preprocess_image(self, input_path: str) -> str:
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"Image not found: {input_path}")
            
        # 1. Caricamento
        img = cv2.imread(input_path)
        if img is None:
            raise ValueError(f"Could not read image: {input_path}")
            
        # 2. Grayscale
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        # 3. Gaussian Blur: Sfoca leggermente per unire i pixel "vicini ma staccati"
        blurred = cv2.GaussianBlur(gray, (3, 3), 0)
        
        # 4. Otsu Thresholding (Invertito: Oggetto Bianco, Sfondo Nero)
        _, thresh = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        
        # 5. Chiusura Morfologica: Tappa i micro-buchi all'interno delle linee
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        closed = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel, iterations=1)

        # 6. Denoising: Rimuoviamo solo i micro-speckles isolati (< 5 pixel)
        n_lbl, lbls, stats, _ = cv2.connectedComponentsWithStats(closed)
        clean = np.zeros_like(closed)
        for i in range(1, n_lbl):
            if stats[i, cv2.CC_STAT_AREA] >= 5:
                clean[lbls == i] = 255

        # 7. Inversione finale per output: Sfondo Bianco (255), Tratti/Forme Nere (0)
        final_img = cv2.bitwise_not(clean)

        # Determinazione path di output
        dir_name = os.path.dirname(input_path)
        base_name = os.path.basename(input_path)
        name, ext = os.path.splitext(base_name)
        output_filename = f"{name}_processed{ext}"
        output_path = os.path.join(dir_name, output_filename)

        cv2.imwrite(output_path, final_img)
        print(f"[Processing] Clean binary image saved: {output_path}")
        return output_path

    # _skeletonize rimosso perché usiamo skimage

processing_service = ProcessingService()