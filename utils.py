import socket
import os
import threading
import time
import subprocess
import logging
from functools import lru_cache
from flask import session
from models import db, ConfiguracaoSistema

_iot_serial_lock = threading.Lock()
_iot_serial_connection = None
_iot_serial_port = None

def obter_ip_local():
    try:
        # Tenta descobrir o IP usando a tabela de roteamento local (não requer internet liberada)
        # Conecta a um IP externo conhecido (Google DNS) para determinar o IP da interface de saída.
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        try:
            return socket.gethostbyname(socket.gethostname())
        except:
            return "127.0.0.1"

ESPRESSIF_USB_VID = 0x303A


def _porta_usb_nativa(porta):
    """True quando a porta e a USB nativa do ESP32-S3 (fabricante Espressif, VID 303A).
    Nessa porta a placa so transmite com o sinal DTR ligado; nas portas com conversor
    USB-serial (FTDI, CP210x, CH340) o DTR ligado poderia reiniciar a placa, entao la
    ele continua desligado."""
    try:
        from serial.tools import list_ports
        for info in list_ports.comports():
            if str(info.device).upper() == str(porta).upper():
                return info.vid == ESPRESSIF_USB_VID
    except Exception:
        pass
    return False


# Fabricantes (VID USB) dos chips usados em placas ESP32: Espressif (USB nativa),
# FTDI, Silicon Labs CP210x e WCH CH340. So portas desses chips sao testadas.
USB_VIDS_PLACAS = (0x303A, 0x0403, 0x10C4, 0x1A86)
RESPOSTA_PING = 'PONG ACERVO-KIOSK'


def _portas_candidatas(preferida=''):
    """Portas a testar, em ordem: a preferida (configurada/ultima que funcionou) e depois
    as portas USB de chips de placa ESP32 encontradas no computador."""
    portas = [preferida] if preferida else []
    try:
        from serial.tools import list_ports
        for info in sorted(list_ports.comports(), key=lambda i: str(i.device)):
            if info.vid in USB_VIDS_PLACAS and info.device not in portas:
                portas.append(info.device)
    except Exception:
        pass
    return portas


def _abrir_e_confirmar(porta):
    """Abre a porta e confirma que quem responde e a placa do totem (PING -> PONG).
    Devolve a conexao aberta ou None; nunca deixa a porta aberta em caso de falha."""
    import serial
    connection = None
    try:
        connection = serial.Serial()
        connection.port = porta
        connection.baudrate = 115200
        connection.timeout = 3
        connection.write_timeout = 2
        connection.dtr = _porta_usb_nativa(porta)
        connection.rts = False
        connection.open()
        time.sleep(1)
        connection.reset_input_buffer()
        connection.write(b'PING\n')
        connection.flush()
        if connection.readline().decode('ascii', errors='ignore').strip() == RESPOSTA_PING:
            return connection
    except Exception:
        logging.getLogger(__name__).info('Porta %s nao respondeu como a placa da fechadura.', porta)
    if connection is not None:
        try:
            connection.close()
        except Exception:
            pass
    return None


def trigger_iot_relay(force_open=False):
    """Aciona o relé do Kiosk pelo ESP32 conectado à USB do PDV.
    A porta e detectada sozinha; a configurada em Configuracoes (opcional) so tem prioridade."""
    global _iot_serial_connection, _iot_serial_port

    from flask import session
    if not session.get('modules', {}).get('iot', False):
        return False

    try:
        from app import app
        with app.app_context():
            config = db.session.get(ConfiguracaoSistema, 'porta_serial_iot')
            configurada = config.valor.strip() if config and config.valor else os.getenv('KIOSK_SERIAL_PORT', '').strip()
    except Exception:
        logging.getLogger(__name__).exception('Falha ao ler a porta USB configurada para o ESP32.')
        configurada = ''

    with _iot_serial_lock:
        try:
            connection = _iot_serial_connection
            if connection is not None and connection.is_open:
                # Conexao anterior ainda aberta: confirma que a placa continua ali.
                connection.reset_input_buffer()
                connection.write(b'PING\n')
                connection.flush()
                if connection.readline().decode('ascii', errors='ignore').strip() != RESPOSTA_PING:
                    connection.close()
                    connection = None
            else:
                connection = None
        except Exception:
            connection = None
        if connection is None:
            _iot_serial_connection = None
            lembrada = _iot_serial_port or ''
            for porta in _portas_candidatas(configurada or lembrada):
                connection = _abrir_e_confirmar(porta)
                if connection is not None:
                    _iot_serial_connection = connection
                    _iot_serial_port = porta
                    break
        if connection is None:
            logging.getLogger(__name__).error('Fechadura nao encontrada: nenhuma porta USB respondeu como a placa do totem.')
            return False

        try:
            connection.write(b'OPEN\n')
            connection.flush()
            resposta = connection.readline().decode('ascii', errors='ignore').strip()
            if resposta != 'OK OPEN':
                raise RuntimeError(f'O ESP32 nao confirmou a abertura: {resposta or "sem resposta"}')
            return True
        except Exception:
            logging.getLogger(__name__).exception('Falha ao acionar a fechadura pela porta %s.', _iot_serial_port)
            try:
                connection.close()
            except Exception:
                pass
            _iot_serial_connection = None
            _iot_serial_port = None
            return False
