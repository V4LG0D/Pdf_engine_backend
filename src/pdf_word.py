import fitz  # PyMuPDF
import re
import math
import time
from pdf2docx import Converter
from docx import Document
from spellchecker import SpellChecker

# =====================================================================
# 1. MOTOR NLP ADAPTATIVO
# =====================================================================
class AdaptiveSegmenter:
    """
    Segmentador que crea un diccionario sobre la marcha leyendo las 
    palabras que sí están bien escritas en el documento.
    """
    def __init__(self):
        self.spell = SpellChecker(language='es')
        self.local_vocab = {}

    def train(self, doc):
        for para in doc.paragraphs:
            words = re.findall(r'[a-záéíóúñA-ZÁÉÍÓÚÑ]+', para.text)
            for w in words:
                wl = w.lower()
                if 3 <= len(wl) <= 14:
                    self.local_vocab[wl] = self.local_vocab.get(wl, 0) + 1

    def _cost(self, word):
        w = word.lower()
        if w in self.local_vocab:
            return -math.log((self.local_vocab[w] + 10) / 100000)
        if self.spell.known([w]):
            return -math.log(1 / 10000)
        return 1000.0 + len(w) * 100

    def segment(self, text):
        n = len(text)
        cost_arr = [0.0] * (n + 1)
        best_match = [0] * (n + 1)

        for i in range(1, n + 1):
            candidates = []
            for k in range(1, min(i, 20) + 1):
                c = cost_arr[i-k] + self._cost(text[i-k:i])
                candidates.append((c, k))
            
            min_c, best_k = min(candidates)
            cost_arr[i] = min_c
            best_match[i] = best_k

        out = []
        i = n
        while i > 0:
            k = best_match[i]
            out.append(text[i-k:i])
            i -= k
        return " ".join(reversed(out))

# =====================================================================
# 2. PROCESADOR PÁRRAFO POR PÁRRAFO
# =====================================================================
def _fix_latex_runs(runs):
    replacements = {
        "´a": "á", "´e": "é", "´i": "í", "´o": "ó", "´u": "ú",
        "´A": "Á", "´E": "É", "´I": "Í", "´O": "Ó", "´U": "Ú",
        "\\'a": "á", "\\'e": "é", "\\'i": "í", "\\'o": "ó", "\\'u": "ú"
    }
    
    for i in range(len(runs)):
        if not runs[i].text: continue
            
        for old, new in replacements.items():
            if old in runs[i].text:
                runs[i].text = runs[i].text.replace(old, new)
                
        if i < len(runs) - 1 and runs[i+1].text:
            texto_actual = runs[i].text.rstrip() 
            if texto_actual.endswith("´") or texto_actual.endswith("\\'"):
                acento = "´" if texto_actual.endswith("´") else "\\'"
                
                texto_siguiente = runs[i+1].text.lstrip()
                if len(texto_siguiente) > 0: 
                    primera_letra = texto_siguiente[0]
                    combinacion = acento + primera_letra
                    
                    if combinacion in replacements:
                        runs[i].text = texto_actual[:-len(acento)]
                        resto_texto = texto_siguiente[1:]
                        runs[i+1].text = replacements[combinacion] + resto_texto

def process_document_with_pauses(docx_path):
    doc = Document(docx_path)
    
    segmenter = AdaptiveSegmenter()
    segmenter.train(doc)
    
    def process_glued_text(text):
        tokens = re.split(r'([^a-záéíóúñA-ZÁÉÍÓÚÑ]+)', text)
        result = []
        for token in tokens:
            if not token: continue
            if re.match(r'^[a-záéíóúñA-ZÁÉÍÓÚÑ]+$', token) and len(token) > 13:
                result.append(segmenter.segment(token))
            else:
                result.append(token)
        return "".join(result)

    for para in doc.paragraphs:
        for run in para.runs:
            if run.text and len(run.text) > 13:
                run.text = process_glued_text(run.text)
        _fix_latex_runs(para.runs)
        time.sleep(0.01)

    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    for run in para.runs:
                        if run.text and len(run.text) > 13:
                            run.text = process_glued_text(run.text)
                    _fix_latex_runs(para.runs)
                    time.sleep(0.005)
                    
    doc.save(docx_path)

# =====================================================================
# 3. ENRUTADOR Y CONVERSIÓN PRINCIPAL
# =====================================================================
def is_complex_latex(input_path: str) -> bool:
    try:
        doc = fitz.open(input_path)
        metadata = doc.metadata
        producer = metadata.get("producer", "").lower()
        creator = metadata.get("creator", "").lower()
        
        latex_signatures = ["tex", "latex", "dvips", "ghostscript", "miktex", "xetex"]
        for sig in latex_signatures:
            if sig in producer or sig in creator:
                doc.close()
                return True
                
        if len(doc) > 0:
            fonts = doc.get_page_fonts(0)
            for font in fonts:
                font_name = font[3].lower()
                if "cmr" in font_name or "cmmi" in font_name or "lmodern" in font_name or "cmsy" in font_name:
                    doc.close()
                    return True
                    
        doc.close()
        return False
    except Exception as e:
        print(f"Error leyendo metadatos: {e}")
        return False

def pdf_to_word_pipeline(input_path: str, output_path: str) -> bool:
    """Ejecuta la conversión utilizando el enrutamiento inteligente."""
    try:
        requires_heavy_processing = is_complex_latex(input_path)
        
        cv = Converter(input_path)
        config = {
            "line_overlap": 0.5, 
            "word_margin": 0.1,  
            "line_margin": 0.1,
            "connected_border_tolerance": 2.0,
            "exact_margin_tolerance": 10,
        }
        cv.convert(output_path, start=0, end=None, **config)
        cv.close()
        
        if requires_heavy_processing:
            print("Documento complejo detectado. Iniciando reparación profunda...")
            process_document_with_pauses(output_path)
        else:
            print("Documento estándar detectado. Omitiendo reparación pesada.")
            
        return True
    except Exception as e:
        print(f"Error al convertir PDF a Word: {e}")
        return False