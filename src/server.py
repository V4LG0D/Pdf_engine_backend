import socket
import json
import time
import sys
import traceback
import convert

HOST = '127.0.0.1'  
PORT = 50051        

def process_and_stream(conn, request_data: dict):
    """Procesa la petición y envía actualizaciones de progreso en tiempo real."""
    action = request_data.get('action')
    payload = request_data.get('payload', {})
    
    try:
        if action == 'pdf_to_word':
            send_progress(conn, 10, "Iniciando lectura del PDF...")
            send_progress(conn, 40, "Convirtiendo estructura y corrigiendo LaTeX...")
            
            # Llamada al nuevo convert.py con matemáticas predictivas
            success = convert.pdf_to_word(payload['input_path'], payload['output_path'])
            
            if success:
                send_progress(conn, 100, "¡Conversión finalizada!")
                send_final_result(conn, "ok", "Archivo guardado exitosamente.")
            else:
                send_final_result(conn, "error", "Fallo durante la conversión en Python.")
        
        elif action == 'convert_excel':
            ultimo_pct = -1

            def reporte_progreso(porcentaje, mensaje):
                nonlocal ultimo_pct
                pct_int = int(porcentaje)
                if pct_int > ultimo_pct:
                    ultimo_pct = pct_int
                    send_progress(conn, pct_int, mensaje)
            # Le pasamos esta función a convert.py
            success = convert.pdf_to_excel(
                payload['input_path'], 
                payload['output_path'], 
                progress_callback=reporte_progreso
            )
            
            if success:
                send_progress(conn, 100, "¡Conversión a Excel finalizada!")
                send_final_result(conn, "ok", "Hojas de cálculo creadas exitosamente.")
            else:
                send_final_result(conn, "error", "Fallo durante la extracción de datos.")
                
        else:
            send_final_result(conn, "error", f"Acción '{action}' desconocida")
            
    except Exception as e:
        # Extrae la última línea del traceback (ej. "ValueError: ..." o "MemoryError")
        tb_lines = traceback.format_exc().strip().splitlines()
        detalle_error = tb_lines[-1] if tb_lines else str(e)
        print(f"[SERVER ERROR]\n{traceback.format_exc()}")
        send_final_result(conn, "error", detalle_error)

def send_progress(conn, percent: int, message: str):
    """Envía un paquete JSON de progreso."""
    data = {"type": "progress", "percent": percent, "message": message}
    conn.sendall((json.dumps(data) + "\n").encode('utf-8'))

def send_final_result(conn, status: str, message: str):
    """Envía el paquete JSON final."""
    data = {"type": "result", "status": status, "message": message}
    conn.sendall((json.dumps(data) + "\n").encode('utf-8'))

def start_server():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        # LÍNEA MÁGICA: Obliga a Linux a liberar el puerto si un zombie lo tiene
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        
        try:
            s.bind((HOST, PORT))
            s.listen()
            print(f"Backend asíncrono escuchando en {HOST}:{PORT}...")
        except Exception as e:
            print(f"ERROR CRÍTICO: No se pudo ocupar el puerto {PORT}. Detalles: {e}")
            sys.exit(1) # Matamos el proceso si no puede escuchar
            
        while True:
            try:
                conn, addr = s.accept()
                with conn:
                    data = conn.recv(4096)
                    if not data:
                        continue
                    
                    try:
                        request_str = data.decode('utf-8')
                        request_data = json.loads(request_str)
                        print(f"Iniciando tarea: {request_data['action']}")
                        
                        process_and_stream(conn, request_data)
                        
                    except json.JSONDecodeError:
                        send_final_result(conn, "error", "JSON inválido")
            except KeyboardInterrupt:
                print("\nApagando servidor Python...")
                break

if __name__ == "__main__":
    start_server()