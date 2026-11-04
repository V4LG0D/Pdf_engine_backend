import pymupdf as fitz  
import pandas as pd
import re
import io
from openpyxl.utils import get_column_letter

# Manejador de imágenes de Excel
try:
    from openpyxl.drawing.image import Image as ExcelImage
except ImportError:
    ExcelImage = None
    print("Advertencia: No se encontró 'Pillow'. Las imágenes no se guardarán. Ejecuta: pip install Pillow")


def clean_cell_text(text):
    """Limpia saltos de línea internos y espacios extraños de las celdas"""
    if not isinstance(text, str):
        return text
    text = re.sub(r'\s*\n\s*', ' ', text)
    return text.strip()


# 👇 AQUÍ ESTÁ LA CORRECCIÓN: Agregamos progress_callback=None 👇
def pdf_to_excel_pipeline(input_path: str, output_path: str, progress_callback=None) -> bool:
    """Extrae tablas estructuradas del PDF, incluyendo imágenes, y las exporta a Excel."""
    try:
        print(f"[EXCEL] Abriendo PDF: {input_path}")
        
        if progress_callback:
            progress_callback(10, "Abriendo documento y preparando entorno Excel...")
            
        doc = fitz.open(input_path)
        tables_found = 0
        total_pages = len(doc)
        
        with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
            for page_num in range(total_pages):
                print(f"[EXCEL] Analizando página {page_num + 1} de {total_pages}...")
                
                # 👇 AQUÍ CALCULAMOS EL PROGRESO DINÁMICO POR PÁGINA 👇
                if progress_callback:
                    porcentaje = 10 + int((page_num / total_pages) * 80)
                    progress_callback(porcentaje, f"Analizando tablas e imágenes (Pág. {page_num + 1}/{total_pages})...")
                
                page = doc[page_num]
                tabs = page.find_tables(strategy="lines_strict")
                
                if tabs.tables:
                    print(f"      -> ¡Se encontraron {len(tabs.tables)} tabla(s) aquí!")
                    
                    for i, table in enumerate(tabs.tables):
                        raw_data = table.extract()
                        
                        if not raw_data:
                            continue
                            
                        # 1. PASAR TEXTO AL EXCEL
                        df = pd.DataFrame(raw_data)
                        df = df.map(clean_cell_text)
                        
                        sheet_name = f"Pag_{page_num + 1}_T{i + 1}"[:31] 
                        df.to_excel(writer, sheet_name=sheet_name, index=False, header=False)
                        
                        # 2. LÓGICA DE INYECCIÓN DE IMÁGENES
                        if ExcelImage is not None:
                            worksheet = writer.sheets[sheet_name]
                            
                            for img in page.get_image_info(xrefs=True):
                                img_rect = fitz.Rect(img["bbox"])
                                
                                if img_rect.intersects(table.bbox):
                                    try:
                                        xref = img["xref"]
                                        imagen_bytes = doc.extract_image(xref)["image"]
                                        img_io = io.BytesIO(imagen_bytes)
                                        excel_img = ExcelImage(img_io)
                                        
                                        celda_encontrada = None
                                        
                                        for row_idx, row_cells in enumerate(table.cells):
                                            for col_idx, cell_bbox in enumerate(row_cells):
                                                if cell_bbox is not None:
                                                    rect_celda = fitz.Rect(cell_bbox)
                                                    if img_rect.intersects(rect_celda):
                                                        col_letter = get_column_letter(col_idx + 1)
                                                        celda_encontrada = f"{col_letter}{row_idx + 1}"
                                                        break
                                            if celda_encontrada:
                                                break
                                        
                                        if not celda_encontrada:
                                            celda_encontrada = 'A1' 
                                            
                                        worksheet.add_image(excel_img, celda_encontrada)
                                        print(f"      -> Imagen insertada en {celda_encontrada}")
                                        
                                    except Exception as e:
                                        print(f"      -> Advertencia: No se pudo incrustar una imagen: {e}")

                        tables_found += 1
                        
            if tables_found == 0:
                print("[EXCEL] No se detectaron tablas dibujadas.")
                df_empty = pd.DataFrame([["No se detectaron tablas estructuradas (con bordes) en el PDF original."]])
                df_empty.to_excel(writer, sheet_name="Aviso", index=False, header=False)
                
        if progress_callback:
            progress_callback(95, "Comprimiendo y guardando archivo Excel...")
            
        print(f"[EXCEL] Conversión finalizada. Archivo {output_path} guardado correctamente.")
        doc.close()
        return True
        
    except Exception as e:
        print(f"[EXCEL] Error crítico al convertir PDF a Excel: {e}")
        return False