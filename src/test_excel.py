from pdf_excel import pdf_to_excel_pipeline

# Pon la ruta de tu PDF aquí
input_pdf = "/home/valgod/Descargas/TareaClase.pdf" 
output_excel = "/home/valgod/Descargas/TareaClaseConvertido.xlsx"

print(f"Iniciando conversión de {input_pdf} a {output_excel}...")
resultado = pdf_to_excel_pipeline(input_pdf, output_excel)

if resultado:
    print("¡Conversión exitosa!")
else:
    print("La conversión falló. Revisa los errores impresos arriba.")