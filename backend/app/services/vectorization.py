import cv2
import numpy as np
import networkx as nx
import os
import math
from skimage.morphology import skeletonize
from skimage import util

class VectorizationService:
    def vectorize_image(self, input_path: str, epsilon: float = 1.2, 
                        hatch_pitch: float = 3.0, spiral_pitch: float = 1.5,
                        fill_mode: str = "hybrid") -> str:
        """
        Motore di Vettorializzazione Ibrido (Hybrid Vectorization Engine):
        1. Rileva puntini compatti e pupille (<= 3mm) e genera Spirali di Archimede continue verso l'interno (0 alzate penna).
        2. Rileva regioni solide estese e genera perimetro chiuso + tratteggio continuo a serpentina (45°).
        3. Esegue la scheletrizzazione del line-art residuo con tracciamento topologico a grafo (Centerline Graph Tracer).
        
        Modalità supportate (fill_mode):
        - 'hybrid': (Default) Contorni + Riempimento tratteggio + Spirali pupille.
        - 'outline': Solo contorni/perimetri esterni ed interni (senza tratteggio interno né spirali dense).
        - 'centerline': Scheletrizzazione pura a linea singola sull'intera immagine.
        """
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"Image not found: {input_path}")
            
        img = cv2.imread(input_path, cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise ValueError(f"Could not read image: {input_path}")
            
        # Linee e forme nere (0) diventano bianche (255) su fondo nero
        binary = (img < 128).astype(np.uint8) * 255
        height, width = img.shape

        if np.count_nonzero(binary) == 0:
            svg_content = [
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
                '</svg>'
            ]
            output_path = input_path.replace("_processed.png", ".svg").replace(".png", ".svg")
            with open(output_path, "w") as f:
                f.write("\n".join(svg_content))
            return output_path

        svg_paths = []

        # Modalità 1: CENTERLINE PURA (Scheletrizzazione globale senza separazione solidi)
        if fill_mode == "centerline":
            stroke_paths = self._trace_centerline(binary, epsilon=epsilon)
            for sp in stroke_paths:
                svg_paths.append(self._to_svg_path(sp))
            print(f"[Vectorization] Modalità Centerline pura: {len(stroke_paths)} percorsi estratti")
            
            svg_content = [
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
                *svg_paths,
                '</svg>'
            ]
            output_path = input_path.replace("_processed.png", ".svg").replace(".png", ".svg")
            with open(output_path, "w") as f:
                f.write("\n".join(svg_content))
            return output_path

        # 1. Analisi morfologica dei componenti connessi (per modalità 'hybrid' e 'outline')
        n_lbl, lbls, stats, centroids = cv2.connectedComponentsWithStats(binary)
        
        strokes_mask = np.zeros_like(binary)
        num_dots = 0
        num_solids = 0

        for i in range(1, n_lbl):
            area = stats[i, cv2.CC_STAT_AREA]
            if area < 5:
                continue

            w = stats[i, cv2.CC_STAT_WIDTH]
            h = stats[i, cv2.CC_STAT_HEIGHT]
            cx, cy = centroids[i]
            comp_mask = (lbls == i).astype(np.uint8) * 255
            density = area / (w * h) if (w * h) > 0 else 0

            # CATEGORIA 1: Puntini Compatti e Pupille degli occhi
            if 8 <= area <= 800 and max(w, h) <= 30 and density >= 0.5 and (0.5 <= w / h <= 2.0):
                if fill_mode == "outline":
                    # Solo contorno circolare esterno del puntino
                    cnts, _ = cv2.findContours(comp_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    for cnt in cnts:
                        approx = cv2.approxPolyDP(cnt, 1.0, True)
                        if len(approx) >= 3:
                            pts_list = approx.reshape(-1, 2).tolist()
                            pts_list.append(pts_list[0])
                            svg_paths.append(self._to_svg_path(pts_list))
                            num_dots += 1
                else:
                    # Spirale di Archimede continua (Hybrid)
                    r = max(1.5, math.sqrt(area / math.pi))
                    spiral_pts = self._generate_spiral(cx, cy, r, pitch=spiral_pitch)
                    if len(spiral_pts) >= 2:
                        svg_paths.append(self._to_svg_path(spiral_pts))
                        num_dots += 1
                continue

            # CATEGORIA 2: Regioni Solide Estese (campiture piene, ombreggiature)
            dt = cv2.distanceTransform(comp_mask, cv2.DIST_L2, 3)
            max_dt = dt.max()

            if area > 800 and max_dt >= 6.0 and density >= 0.35:
                # A. Perimetro perimetrale netto (sempre presente in hybrid e outline)
                cnts, _ = cv2.findContours(comp_mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
                for cnt in cnts:
                    approx = cv2.approxPolyDP(cnt, 1.0, True)
                    if len(approx) >= 3:
                        pts_list = approx.reshape(-1, 2).tolist()
                        pts_list.append(pts_list[0]) # Chiusura geometrica
                        svg_paths.append(self._to_svg_path(pts_list))

                # B. Tratteggio a Serpentina continua (45°) solo se 'hybrid'
                if fill_mode == "hybrid":
                    hatch_paths = self._generate_serpentine_hatching(comp_mask, pitch=hatch_pitch, angle_deg=45.0)
                    for hp in hatch_paths:
                        if len(hp) >= 2:
                            svg_paths.append(self._to_svg_path(hp))

                num_solids += 1
                continue

            # CATEGORIA 3: Tratti di linea (Line Art / Contorni)
            strokes_mask[lbls == i] = 255

        print(f"[Vectorization] Classified ({fill_mode}): {num_dots} dots, {num_solids} solids")

        # 2. Vettorializzazione a Linea Centrale (Centerline) per il Line-Art
        if np.count_nonzero(strokes_mask) > 0:
            stroke_paths = self._trace_centerline(strokes_mask, epsilon=epsilon)
            for sp in stroke_paths:
                svg_paths.append(self._to_svg_path(sp))
            print(f"[Vectorization] Centerline strokes extracted: {len(stroke_paths)} paths")

        # 3. Composizione file SVG
        svg_content = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
            *svg_paths,
            '</svg>'
        ]

        output_path = input_path.replace("_processed.png", ".svg").replace(".png", ".svg")
        with open(output_path, "w") as f:
            f.write("\n".join(svg_content))

        print(f"[Vectorization] Total SVG paths: {len(svg_paths)} saved to {output_path}")
        return output_path

    def _generate_spiral(self, cx: float, cy: float, r: float, pitch: float = 1.5) -> list:
        """
        Genera una spirale di Archimede concentrica dall'esterno verso l'interno (centroide).
        Garantisce una campitura circolare solida e fluida con 0 alzate penna.
        """
        turns = max(1, int(math.ceil(r / pitch)))
        num_pts = max(16, int(turns * 16))
        theta_max = 2.0 * math.pi * turns
        thetas = np.linspace(theta_max, 0, num_pts)
        radii = np.linspace(r, 0, num_pts)
        xs = cx + radii * np.cos(thetas)
        ys = cy + radii * np.sin(thetas)
        return [[round(float(x), 1), round(float(y), 1)] for x, y in zip(xs, ys)]

    def _generate_serpentine_hatching(self, comp_mask: np.ndarray, pitch: float = 3.0, 
                                      angle_deg: float = 45.0, max_bridge_dist: float = 8.0) -> list:
        """
        Genera percorsi di tratteggio a serpentina continua (zigzag) inclinati di angle_deg.
        Collega consecutivamente i segmenti adiacenti se la distanza è <= max_bridge_dist.
        """
        # Inset di sicurezza di 1.5px per evitare sbavature oltre il perimetro
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        inset_mask = cv2.erode(comp_mask, kernel, iterations=1)
        if (inset_mask > 0).sum() == 0:
            inset_mask = comp_mask

        y_indices, x_indices = np.where(inset_mask > 0)
        if len(x_indices) == 0:
            return []

        min_x, max_x = int(np.min(x_indices)), int(np.max(x_indices))
        min_y, max_y = int(np.min(y_indices)), int(np.max(y_indices))
        cx, cy = (min_x + max_x) / 2.0, (min_y + max_y) / 2.0

        w = max_x - min_x + 10
        h = max_y - min_y + 10
        diag = int(np.ceil(np.hypot(w, h))) + 10
        ox, oy = diag // 2, diag // 2

        M = cv2.getRotationMatrix2D((cx, cy), -angle_deg, 1.0)
        M[0, 2] += (ox - cx)
        M[1, 2] += (oy - cy)

        rotated = cv2.warpAffine(inset_mask, M, (diag, diag), flags=cv2.INTER_NEAREST)
        M_inv = cv2.invertAffineTransform(M)

        rows_segments = []
        y_step = max(1, int(round(pitch)))

        for y in range(0, diag, y_step):
            row = (rotated[y, :] > 128).astype(np.int8)
            diff = np.diff(np.pad(row, 1, mode='constant'))
            starts = np.where(diff == 1)[0]
            ends = np.where(diff == -1)[0] - 1

            segments = []
            for s, e in zip(starts, ends):
                if e > s + 1:
                    p1 = M_inv.dot(np.array([s, y, 1.0]))
                    p2 = M_inv.dot(np.array([e, y, 1.0]))
                    segments.append((p1, p2))

            if segments:
                rows_segments.append(segments)

        if not rows_segments:
            return []

        continuous_paths = []
        current_path = []
        flip = False

        for segs in rows_segments:
            oriented = []
            if flip:
                for p1, p2 in reversed(segs):
                    oriented.append((p2, p1))
            else:
                for p1, p2 in segs:
                    oriented.append((p1, p2))
            flip = not flip

            for p_start, p_end in oriented:
                pt_s = [round(float(p_start[0]), 1), round(float(p_start[1]), 1)]
                pt_e = [round(float(p_end[0]), 1), round(float(p_end[1]), 1)]
                if not current_path:
                    current_path = [pt_s, pt_e]
                else:
                    last_pt = current_path[-1]
                    dist = math.hypot(pt_s[0] - last_pt[0], pt_s[1] - last_pt[1])
                    if dist <= max_bridge_dist:
                        current_path.append(pt_s)
                        current_path.append(pt_e)
                    else:
                        continuous_paths.append(current_path)
                        current_path = [pt_s, pt_e]

        if current_path:
            continuous_paths.append(current_path)

        return continuous_paths

    def _trace_centerline(self, binary_mask: np.ndarray, epsilon: float = 1.2) -> list:
        """
        Traccia i percorsi a linea centrale singola dai pixel scheletrizzati usando un grafo topologico 8-connesso.
        """
        skeleton_bool = skeletonize(binary_mask > 127, method='lee')
        coords = np.argwhere(skeleton_bool)
        if len(coords) == 0:
            return []

        coord_set = set(map(tuple, coords))
        G = nx.Graph()
        for r, c in coords:
            G.add_node((c, r))

        nbr_offsets = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
        for c, r in G.nodes():
            for dr, dc in nbr_offsets:
                nr, nc = r + dr, c + dc
                if (nr, nc) in coord_set:
                    G.add_edge((c, r), (nc, nr))

        visited_edges = set()
        paths = []

        for comp in nx.connected_components(G):
            subG = G.subgraph(comp)
            key_nodes = [n for n in subG.nodes() if subG.degree(n) != 2]

            # A. Loop Chiusi Puri (es. anelli isolati senza bivi)
            if not key_nodes:
                if subG.number_of_nodes() < 3:
                    continue
                s_node = next(iter(subG.nodes()))
                nbrs = list(subG.neighbors(s_node))
                cycle = [s_node, nbrs[0]]
                visited_edges.add(tuple(sorted([s_node, nbrs[0]])))
                curr, prev = nbrs[0], s_node

                while curr != s_node:
                    nxt_nbrs = [n for n in subG.neighbors(curr) if n != prev]
                    if not nxt_nbrs:
                        break
                    nxt = nxt_nbrs[0]
                    visited_edges.add(tuple(sorted([curr, nxt])))
                    cycle.append(nxt)
                    prev, curr = curr, nxt

                pts = np.array(cycle, dtype=np.float32).reshape(-1, 1, 2)
                approx = cv2.approxPolyDP(pts, epsilon, True)
                if len(approx) >= 3:
                    pts_list = approx.reshape(-1, 2).tolist()
                    pts_list.append(pts_list[0])
                    paths.append(pts_list)
                continue

            # B. Rami e Tratti Aperti tra Nodi Chiave (estremità e bivi)
            for u in key_nodes:
                for v in subG.neighbors(u):
                    e = tuple(sorted([u, v]))
                    if e in visited_edges:
                        continue

                    path = [u, v]
                    visited_edges.add(e)
                    curr, prev = v, u

                    while subG.degree(curr) == 2:
                        nbrs = [n for n in subG.neighbors(curr) if n != prev]
                        if not nbrs:
                            break
                        nxt = nbrs[0]
                        edge = tuple(sorted([curr, nxt]))
                        if edge in visited_edges:
                            break
                        visited_edges.add(edge)
                        path.append(nxt)
                        prev, curr = curr, nxt

                    if len(path) > 1:
                        is_closed = (path[0] == path[-1])
                        pts = np.array(path, dtype=np.float32).reshape(-1, 1, 2)
                        approx = cv2.approxPolyDP(pts, epsilon, is_closed)
                        if len(approx) >= 2:
                            pts_list = approx.reshape(-1, 2).tolist()
                            if is_closed and pts_list[0] != pts_list[-1]:
                                pts_list.append(pts_list[0])
                            paths.append(pts_list)

            # C. Anelli chiusi interni collegati a giunzioni
            unvisited = [e for e in subG.edges() if tuple(sorted(e)) not in visited_edges]
            for e_start in unvisited:
                e_key = tuple(sorted(e_start))
                if e_key in visited_edges:
                    continue
                u, v = e_start
                path = [u, v]
                visited_edges.add(e_key)
                curr, prev = v, u

                while curr != u:
                    nbrs = [n for n in subG.neighbors(curr) if n != prev and tuple(sorted([curr, n])) not in visited_edges]
                    if not nbrs:
                        break
                    nxt = nbrs[0]
                    visited_edges.add(tuple(sorted([curr, nxt])))
                    path.append(nxt)
                    prev, curr = curr, nxt

                if len(path) >= 3:
                    pts = np.array(path, dtype=np.float32).reshape(-1, 1, 2)
                    approx = cv2.approxPolyDP(pts, epsilon, True)
                    if len(approx) >= 3:
                        pts_list = approx.reshape(-1, 2).tolist()
                        pts_list.append(pts_list[0])
                        paths.append(pts_list)

        return paths

    def _to_svg_path(self, points: list) -> str:
        d_data = f"M {points[0][0]:.1f} {points[0][1]:.1f}"
        for pt in points[1:]:
            d_data += f" L {pt[0]:.1f} {pt[1]:.1f}"
        return f'<path d="{d_data}" fill="none" stroke="black" stroke-width="1"/>'

vectorization_service = VectorizationService()