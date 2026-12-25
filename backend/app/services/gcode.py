import math
import xml.etree.ElementTree as ET
import re
import os

class GCodeService:
    def generate_gcode(self, svg_path: str, target_x: float, target_y: float, 
                       target_width: float, target_height: float, rotation: float,
                       draw_speed: int = 1200, travel_speed: int = 3000,
                       paper_height_mm: float = 210.0) -> str:
        """
        Genera GCode da un file SVG, lo ottimizza e lo salva su disco.
        """
        
        # 1. Parse SVG e dimensioni canvas
        raw_paths, svg_w, svg_h = self._parse_svg(svg_path)
        if not raw_paths:
            return ""

        # --- OTTIMIZZAZIONE ---
        # A. Filtro Rumore: Rimuoviamo tratti minuscoli (es. < 0.3mm) che creano solo punti sporchi
        filtered_paths = [p for p in raw_paths if self._path_length(p) > 0.3]
        
        # B. Ordinamento: Minimizziamo le "linee arancioni" (G0) cercando sempre il tratto più vicino
        paths = self._sort_paths(filtered_paths)
        if not paths:
            return ""

        # 2. Calcolo Proporzioni Uniformi (Anti-Stretching)
        # Se il canvas SVG ha dimensioni note (es. 1024x1024), usiamo quelle per centrare e scalare uniformemente,
        # rispecchiando al 100% le proporzioni e il posizionamento impostati nel Composer.
        if svg_w and svg_h and svg_w > 0 and svg_h > 0:
            center_x = svg_w / 2.0
            center_y = svg_h / 2.0
            scale = min(target_width / svg_w, target_height / svg_h)
        else:
            orig_min_x, orig_min_y, orig_max_x, orig_max_y = self._get_bounding_box(paths)
            orig_width = orig_max_x - orig_min_x
            orig_height = orig_max_y - orig_min_y
            if orig_width == 0 or orig_height == 0:
                return ""
            center_x = (orig_min_x + orig_max_x) / 2.0
            center_y = (orig_min_y + orig_max_y) / 2.0
            scale = min(target_width / orig_width, target_height / orig_height)

        # Scala uniforme in X e Y: nessuna distorsione o allungamento!
        scale_x = scale
        scale_y = scale
        
        rad = math.radians(rotation)
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)

        target_center_x = target_x + (target_width / 2)
        # Nel Composer lo 0 di Y è in alto sul foglio (paper_height_mm).
        # Nel sistema plotter/CNC lo 0 è in basso: convertiamo la coordinata Y reale
        target_center_y = paper_height_mm - target_y - (target_height / 2)

        # 3. Generazione stringhe GCode
        gcode = []
        gcode.append("; --- Start of Job ---")
        gcode.append("G21 ; Units in mm")
        gcode.append("G90 ; Absolute positioning")
        gcode.append(f"G0 Z5 F{travel_speed} ; Initial lift")

        pen_is_down = False
        last_x, last_y = 0.0, 0.0

        for path in paths:
            transformed_pts = []
            for x, y in path:
                tx = x - center_x
                ty = y - center_y
                sx = tx * scale_x
                sy = ty * scale_y
                rx = sx * cos_a - sy * sin_a
                ry = sx * sin_a + sy * cos_a
                final_x = rx + target_center_x
                final_y = (ry * -1) + target_center_y
                transformed_pts.append((final_x, final_y))

            if not transformed_pts:
                continue

            start_x, start_y = transformed_pts[0]
            gap = math.hypot(start_x - last_x, start_y - last_y)

            # Se la penna non è abbassata o il prossimo tratto dista più di 0.45mm, alza e spostati
            if not pen_is_down or gap > 0.45:
                if pen_is_down:
                    gcode.append(f"G0 Z5 F{travel_speed}")
                    pen_is_down = False
                gcode.append(f"G0 X{start_x:.2f} Y{start_y:.2f} F{travel_speed}")
                gcode.append(f"G1 Z0 F{draw_speed}")
                pen_is_down = True
            else:
                # Connessione fluida continua senza sollevare la penna
                if gap > 0.02:
                    gcode.append(f"G1 X{start_x:.2f} Y{start_y:.2f} F{draw_speed}")

            for nx_x, nx_y in transformed_pts[1:]:
                gcode.append(f"G1 X{nx_x:.2f} Y{nx_y:.2f} F{draw_speed}")

            last_x, last_y = transformed_pts[-1]

        if pen_is_down:
            gcode.append(f"G0 Z5 F{travel_speed}")
            
        gcode.append("G28 X0 Y0 ; Home")
        gcode.append("; --- End of Job ---")
        
        gcode_string = "\n".join(gcode)

        # --- SALVATAGGIO FILE ---
        try:
            # Crea il nome file .gcode partendo dal path dell'SVG
            base_path, _ = os.path.splitext(svg_path)
            output_path = f"{base_path}.gcode"
            
            with open(output_path, "w") as f:
                f.write(gcode_string)
            print(f"GCode salvato con successo: {output_path}")
        except Exception as e:
            print(f"Errore durante il salvataggio del GCode: {e}")

        return gcode_string

    def _sort_paths(self, paths):
        """
        Algoritmo 'Nearest Neighbor' con inversione del percorso.
        """
        if not paths: return []
        sorted_p = []
        current_pos = (0, 0)
        remaining = paths[:]
        
        while remaining:
            best_idx = -1
            min_d = float('inf')
            should_reverse = False
            
            for i, p in enumerate(remaining):
                # Distanza dall'inizio del path
                start = p[0]
                d_start = math.sqrt((start[0]-current_pos[0])**2 + (start[1]-current_pos[1])**2)
                
                # Distanza dalla fine del path
                end = p[-1]
                d_end = math.sqrt((end[0]-current_pos[0])**2 + (end[1]-current_pos[1])**2)
                
                if d_start < min_d:
                    min_d = d_start
                    best_idx = i
                    should_reverse = False
                
                if d_end < min_d:
                    min_d = d_end
                    best_idx = i
                    should_reverse = True
            
            p_to_add = remaining.pop(best_idx)
            
            if should_reverse:
                p_to_add = p_to_add[::-1]
                
            sorted_p.append(p_to_add)
            current_pos = p_to_add[-1]
            
        return sorted_p

    def _path_length(self, path):
        length = 0
        for i in range(1, len(path)):
            length += math.sqrt((path[i][0]-path[i-1][0])**2 + (path[i][1]-path[i-1][1])**2)
        return length

    def _parse_svg(self, svg_path: str):
        try:
            tree = ET.parse(svg_path)
            root = tree.getroot()
            ns = {'svg': 'http://www.w3.org/2000/svg'}
            
            # Estrazione dimensioni canvas SVG da viewBox o width/height
            svg_w = None
            svg_h = None
            viewbox = root.get('viewBox')
            if viewbox:
                parts = [float(p) for p in re.findall(r"[-+]?\d*\.?\d+", viewbox)]
                if len(parts) == 4:
                    svg_w = parts[2]
                    svg_h = parts[3]

            if svg_w is None:
                w_attr = root.get('width')
                if w_attr:
                    m = re.search(r"[-+]?\d*\.?\d+", w_attr)
                    if m: svg_w = float(m.group(0))
            if svg_h is None:
                h_attr = root.get('height')
                if h_attr:
                    m = re.search(r"[-+]?\d*\.?\d+", h_attr)
                    if m: svg_h = float(m.group(0))

            paths = []
            elements = root.findall('.//svg:path', ns) + root.findall('.//path')
            for elem in elements:
                d = elem.get('d')
                if not d: continue
                nums = re.findall(r"[-+]?\d*\.?\d+|\d+", d)
                pts = []
                for i in range(0, len(nums), 2):
                    if i+1 < len(nums):
                        pts.append((float(nums[i]), float(nums[i+1])))
                if pts: paths.append(pts)
            return paths, svg_w, svg_h
        except:
            return [], None, None

    def _parse_svg_paths(self, svg_path: str):
        paths, _, _ = self._parse_svg(svg_path)
        return paths

    def _get_bounding_box(self, paths):
        all_x = [p[0] for path in paths for p in path]
        all_y = [p[1] for path in paths for p in path]
        return min(all_x), min(all_y), max(all_x), max(all_y)

gcode_service = GCodeService()