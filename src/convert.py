import fitz  # PyMuPDF
from docx import Document

# Importamos la función de nuestro módulo especializado
from pdf_word import pdf_to_word_pipeline
from pdf_excel import pdf_to_excel_pipeline

# =====================================================================
# 1. CONTROLADOR DE CONVERSIONES
# =====================================================================
def pdf_to_word(input_path: str, output_path: str) -> bool:
    """Llama al pipeline de conversión de pdf_word.py"""
    return pdf_to_word_pipeline(input_path, output_path)

def pdf_to_excel(input_path: str, output_path: str, progress_callback=None) -> bool:
    """Llama al pipeline de conversión a Excel, ahora soportando reporte de progreso."""
    return pdf_to_excel_pipeline(input_path, output_path, progress_callback)

def pdf_to_powerpoint(input_path: str, output_path: str) -> bool:
    # Lógica de PowerPoint
    pass

# =====================================================================
# 2. FUNCIONES AUXILIARES DE EDICIÓN
# =====================================================================
def remove_repeating_headers_from_pdf(input_path: str, temp_path: str):
    doc = fitz.open(input_path)
    rect_encabezado = fitz.Rect(0, 0, doc[0].rect.width, 130)
    for page_num in range(1, len(doc)):
        page = doc[page_num]
        page.add_redact_annot(rect_encabezado)
        page.apply_redactions()
    doc.save(temp_path)
    doc.close()

def move_body_table_to_header(docx_path):
    doc = Document(docx_path)
    if not doc.tables:
        return
        
    table_to_move = doc.tables[0]
            
    try:
        tbl_element = table_to_move._element
        parent = tbl_element.getparent()
        if parent is not None:
            parent.remove(tbl_element)
        
        header_element = doc.sections[0].header._element 
        for child in list(header_element):
            if child.tag.endswith('p'): 
                header_element.remove(child)
                
        header_element.append(tbl_element)
        doc.save(docx_path)
    except Exception as e:
        print(f"Advertencia: No se pudo mover la tabla al encabezado: {e}")