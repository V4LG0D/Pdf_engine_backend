import os
import fitz  # PyMuPDF
import openpyxl
from concurrent.futures import ProcessPoolExecutor, as_completed


# =====================================================================
# 1. DETECCIÓN DE REJILLA VECTORIAL
# =====================================================================
def _has_vector_grid(page: fitz.Page) -> bool:
    """Detecta si la página tiene líneas/rectángulos que formen una tabla real."""
    drawings = page.get_drawings()
    if not drawings:
        return False

    h_lines = 0
    v_lines = 0
    for path in drawings:
        rect = path.get("rect")
        if rect is None:
            continue
        w = abs(rect.x1 - rect.x0)
        h = abs(rect.y1 - rect.y0)
        # Rectángulo con área real (posible celda)
        if w > 25.0 and h > 10.0:
            h_lines += 2
            v_lines += 2
        # Línea horizontal larga (ignora subrayados cortos)
        elif w > 40.0 and h <= 3.0:
            h_lines += 1
        # Línea vertical
        elif h > 15.0 and w <= 3.0:
            v_lines += 1

        if h_lines >= 3 and v_lines >= 2:
            return True

    return False


# =====================================================================
# 2. RUTA A: EXTRACCIÓN CON BORDES VECTORIALES
# =====================================================================
def _extract_vector_tables(page: fitz.Page) -> list[list[list[str]]]:
    """Extrae y limpia tablas de páginas con bordes vectoriales."""
    tables_out: list[list[list[str]]] = []
    finder = page.find_tables(
        vertical_strategy="lines",
        horizontal_strategy="lines",
        snap_tolerance=4,
    )
    for table in finder.tables:
        raw_rows = table.extract()
        if not raw_rows:
            continue

        # Limpiar saltos internos y descartar filas 100% vacías
        cleaned_rows = []
        for r in raw_rows:
            clean_r = [
                " ".join(str(cell).split()).strip() if cell is not None else ""
                for cell in r
            ]
            if any(clean_r):
                cleaned_rows.append(clean_r)

        if not cleaned_rows:
            continue

        # Eliminar columnas que estén vacías en todas las filas de la tabla
        num_cols = max(len(r) for r in cleaned_rows)
        non_empty_cols = [
            c_idx
            for c_idx in range(num_cols)
            if any(c_idx < len(r) and r[c_idx] != "" for r in cleaned_rows)
        ]
        if non_empty_cols:
            trimmed = [
                [r[c_idx] if c_idx < len(r) else "" for c_idx in non_empty_cols]
                for r in cleaned_rows
            ]
            tables_out.append(trimmed)

    return tables_out


# =====================================================================
# 3. RUTA B: EXTRACCIÓN SIN BORDES POR COORDENADAS X/Y (RAWDICT)
# =====================================================================
def _extract_chars_lines(page: fitz.Page, y_tol: float = 3.0) -> list[list[tuple[float, float, str]]]:
    """Extrae caracteres con sus coordenadas exactas (x0, x1, char) agrupados por línea."""
    raw = page.get_text("rawdict")
    chars: list[tuple[float, float, float, str]] = []

    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                for ch in span.get("chars", []):
                    c_txt = ch.get("c", "")
                    if not c_txt.strip():
                        continue
                    x0, y0, x1, _ = ch["bbox"]
                    chars.append((x0, y0, x1, c_txt))

    if not chars:
        return []

    # Ordenar de arriba hacia abajo (y0 ascendente en PyMuPDF) y de izquierda a derecha
    chars.sort(key=lambda c: (round(c[1] / y_tol), c[0]))

    lines: list[list[tuple[float, float, str]]] = []
    cur_line = [(chars[0][0], chars[0][2], chars[0][3])]
    cur_y = chars[0][1]

    for x0, y0, x1, c_txt in chars[1:]:
        if abs(y0 - cur_y) <= y_tol:
            cur_line.append((x0, x1, c_txt))
        else:
            lines.append(sorted(cur_line, key=lambda item: item[0]))
            cur_line = [(x0, x1, c_txt)]
            cur_y = y0
    lines.append(sorted(cur_line, key=lambda item: item[0]))

    return lines


def _learn_column_intervals(
    lines: list[list[tuple[float, float, str]]],
    hint_step: float | None = None,
) -> tuple[list[tuple[float, float]], float | None]:
    """Infiere los intervalos horizontales [left, right) de cada columna sin bordes."""
    line_tokens: list[list[tuple[float, float, str]]] = []
    for line in lines:
        tokens = []
        cur_txt = line[0][2]
        x0, x1 = line[0][0], line[0][1]
        for c_x0, c_x1, c_txt in line[1:]:
            if c_x0 - x1 < 1.8:
                cur_txt += c_txt
                x1 = max(x1, c_x1)
            else:
                tokens.append((x0, x1, cur_txt))
                cur_txt = c_txt
                x0, x1 = c_x0, c_x1
        tokens.append((x0, x1, cur_txt))
        line_tokens.append(tokens)

    top_x0 = [t[0] for t in line_tokens[0]]
    all_x0 = sorted(t[0] for tokens in line_tokens for t in tokens)

    clusters = [[all_x0[0]]]
    for x in all_x0[1:]:
        if x - clusters[-1][-1] <= 1.5:
            clusters[-1].append(x)
        else:
            clusters.append([x])

    min_freq = max(2, int(len(line_tokens) * 0.20))
    body_starts = [min(g) for g in clusters if len(g) >= min_freq]

    # Combinar anclas de encabezado con anclas del cuerpo
    merged = sorted(body_starts)
    for hx in top_x0:
        replaced = False
        for i, bx in enumerate(merged):
            if 0 < (bx - hx) <= 48.0:
                co_occurs = sum(
                    1
                    for tokens in line_tokens
                    if any(abs(t[0] - hx) <= 1.5 for t in tokens)
                    and any(abs(t[0] - bx) <= 1.5 for t in tokens)
                )
                if co_occurs == 0:
                    merged[i] = hx
                    replaced = True
                    break
        if not replaced and not any(abs(bx - hx) <= 2.0 for bx in merged):
            merged.append(hx)

    merged = sorted(list(set(round(x, 2) for x in merged)))

    # Descartar inicios secundarios de números alineados a la derecha dentro de la misma columna
    filtered = [merged[0]]
    for x_curr in merged[1:]:
        x_prev = filtered[-1]
        co_occurs = sum(
            1
            for tokens in line_tokens
            if any(x_prev - 1.5 <= t[0] < x_curr - 1.5 for t in tokens)
            and any(abs(t[0] - x_curr) <= 1.5 for t in tokens)
        )
        if co_occurs >= 1:
            filtered.append(x_curr)

    # Detectar paso uniforme de rejilla (ej. hojas de cálculo exportadas a PDF)
    step = hint_step
    if step is None and len(filtered) >= 3:
        diffs = [round(filtered[i + 1] - filtered[i], 1) for i in range(len(filtered) - 1)]
        wide_diffs = [d for d in diffs if d >= 25.0]
        if wide_diffs:
            best_step = max(
                wide_diffs,
                key=lambda d: sum(1 for x in wide_diffs if abs(x - d) <= 1.5),
            )
            if sum(1 for d in wide_diffs if abs(d - best_step) <= 1.5) >= 2:
                step = best_step

    if step is not None:
        max_x = max(t[1] for tokens in line_tokens for t in tokens)
        full_grid = []
        cur = filtered[0]
        while cur <= max_x - 3.0:
            snapped = next((a for a in filtered if abs(a - cur) <= 2.5), cur)
            full_grid.append(snapped)
            cur += step
        filtered = full_grid

    intervals: list[tuple[float, float]] = []
    for i, start in enumerate(filtered):
        left = 0.0 if i == 0 else start - 1.8
        right = float("inf") if i == len(filtered) - 1 else filtered[i + 1] - 1.8
        intervals.append((left, right))

    return intervals, step


def _extract_borderless_table(
    page: fitz.Page,
    cached_intervals: list[tuple[float, float]] | None = None,
    hint_step: float | None = None,
) -> tuple[list[list[str]], list[tuple[float, float]], float | None]:
    """Reconstruye una tabla sin bordes cortando caracteres por intervalo de columna."""
    lines = _extract_chars_lines(page)
    if not lines:
        return [], cached_intervals or [], hint_step

    if cached_intervals:
        intervals = cached_intervals
        detected_step = hint_step
    else:
        intervals, detected_step = _learn_column_intervals(lines, hint_step=hint_step)

    num_cols = len(intervals)
    rows: list[list[str]] = []

    for line in lines:
        row = [""] * num_cols
        for x0, x1, c_txt in line:
            x_mid = (x0 + x1) / 2.0
            for idx, (left, right) in enumerate(intervals):
                if left <= x_mid < right:
                    row[idx] += c_txt
                    break

        clean_row = [cell.strip() for cell in row]
        # Ignorar filas vacías o líneas compuestas únicamente por guiones bajos/separadores
        if any(clean_row) and not all(set(c) <= {"_", "-", "="} for c in clean_row if c):
            rows.append(clean_row)

    return rows, intervals, detected_step


# =====================================================================
# 4. WORKER PARALELO POR BLOQUES DE PÁGINAS
# =====================================================================
def _process_page_chunk(args: tuple[str, int, int]) -> list[tuple[int, str, list[list[list[str]]]]]:
    """Procesa un rango de páginas de forma independiente en un proceso hijo."""
    input_path, start_idx, end_idx = args
    chunk_results = []

    # Cache ligero de geometría por paridad dentro del chunk para acelerar documentos largos
    grid_cache: dict[int, list[tuple[float, float]]] = {}
    learned_step: float | None = None

    with fitz.open(input_path) as doc:
        for page_idx in range(start_idx, end_idx):
            page = doc[page_idx]
            if _has_vector_grid(page):
                tables = _extract_vector_tables(page)
                chunk_results.append((page_idx, "vector", tables))
            else:
                parity = page_idx % 2
                # Aprender geometría en las primeras páginas del chunk y reutilizar si coincide
                rows, intervals, learned_step = _extract_borderless_table(
                    page,
                    cached_intervals=grid_cache.get(parity) if page_idx >= 2 else None,
                    hint_step=learned_step,
                )
                if page_idx < 2 and intervals:
                    grid_cache[parity] = intervals
                chunk_results.append((page_idx, "borderless", [rows] if rows else []))

    return chunk_results


# =====================================================================
# 5. CONVERSIÓN DE TIPOS Y ENSAMBLAJE FINAL
# =====================================================================
def _cast_cell_value(val: str):
    """Convierte cadenas numéricas limpias a int/float para fórmulas de Excel."""
    if not val:
        return None
    clean = val.replace(",", "")
    try:
        if "." in clean:
            return float(clean)
        return int(clean)
    except ValueError:
        return val


def pdf_to_excel_pipeline(input_path: str, output_path: str, progress_callback=None) -> bool:
    try:
        with fitz.open(input_path) as doc:
            total_pages = len(doc)

        if total_pages == 0:
            return False

        if progress_callback:
            progress_callback(5, f"Analizando {total_pages} páginas...")

        # Dividir carga entre núcleos disponibles
        workers = min(os.cpu_count() or 4, 8)
        chunk_size = max(2, (total_pages + workers - 1) // workers)
        # Alinear chunk_size a número par para preservar pares (impar/par)
        if chunk_size % 2 != 0:
            chunk_size += 1

        chunks = [
            (input_path, i, min(i + chunk_size, total_pages))
            for i in range(0, total_pages, chunk_size)
        ]

        results_by_page: dict[int, tuple[str, list[list[list[str]]]]] = {}
        processed_pages = 0

        with ProcessPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(_process_page_chunk, c) for c in chunks]
            for future in as_completed(futures):
                for page_idx, mode, tables in future.result():
                    results_by_page[page_idx] = (mode, tables)
                    processed_pages += 1
                if progress_callback:
                    pct = 5 + int((processed_pages / total_pages) * 75)
                    progress_callback(pct, f"Extrayendo tablas ({processed_pages}/{total_pages})...")

        if progress_callback:
            progress_callback(85, "Consolidando hojas y limpiando estructura...")

        ordered = [results_by_page[i] for i in range(total_pages) if results_by_page[i][1]]
        if not ordered:
            return False

        # Detectar si es un reporte ancho dividido en páginas impares (izq) + pares (der)
        is_horizontally_split = (
            len(ordered) >= 2
            and len(ordered) % 2 == 0
            and all(mode == "borderless" and len(tbls) == 1 for mode, tbls in ordered)
            and len(ordered[0][1][0]) == len(ordered[1][1][0])
            and len(ordered[0][1][0][0]) != len(ordered[1][1][0][0])
        )

        sheets_to_write: dict[str, list[list[str]]] = {}

        if is_horizontally_split:
            stitched_rows: list[list[str]] = []
            for i in range(0, len(ordered), 2):
                left_tbl = ordered[i][1][0]
                right_tbl = ordered[i + 1][1][0]
                for r_left, r_right in zip(left_tbl, right_tbl):
                    stitched_rows.append(r_left + r_right)
            sheets_to_write["Datos_Consolidados"] = stitched_rows
        else:
            # Agrupar tablas por ancho de columnas (esquema) para unir tablas multipágina
            grouped_by_cols: dict[int, list[list[str]]] = {}
            for _, tables in ordered:
                for tbl in tables:
                    if not tbl:
                        continue
                    col_count = len(tbl[0])
                    if col_count not in grouped_by_cols:
                        grouped_by_cols[col_count] = list(tbl)
                    else:
                        existing_header = grouped_by_cols[col_count][0]
                        if tbl[0] == existing_header:
                            grouped_by_cols[col_count].extend(tbl[1:])
                        else:
                            grouped_by_cols[col_count].extend(tbl)

            if len(grouped_by_cols) == 1:
                only_rows = next(iter(grouped_by_cols.values()))
                sheets_to_write["Datos_Consolidados"] = only_rows
            else:
                for idx, (_, rows) in enumerate(grouped_by_cols.items(), start=1):
                    sheets_to_write[f"Tabla_{idx}"] = rows

        # Escritura streaming ultrarrápida
        if progress_callback:
            progress_callback(93, "Generando archivo Excel...")

        wb = openpyxl.Workbook(write_only=True)
        for sheet_name, rows in sheets_to_write.items():
            ws = wb.create_sheet(title=sheet_name[:31])
            for r_idx, row in enumerate(rows):
                if r_idx == 0:
                    ws.append(row)  # Mantener encabezados como texto
                else:
                    ws.append([_cast_cell_value(cell) for cell in row])

        wb.save(output_path)
        return True

    except Exception as e:
        print(f"Error en pdf_to_excel_pipeline: {e}")
        return False