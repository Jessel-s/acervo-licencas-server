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


def trigger_iot_relay(force_open=False):
    """Aciona o relé do Kiosk pelo ESP32 conectado à USB do PDV."""
    global _iot_serial_connection, _iot_serial_port

    from flask import session
    if not session.get('modules', {}).get('iot', False):
        return False

    try:
        from app import app
        with app.app_context():
            config = db.session.get(ConfiguracaoSistema, 'porta_serial_iot')
            porta = config.valor.strip() if config and config.valor else os.getenv('KIOSK_SERIAL_PORT', '').strip()
    except Exception:
        logging.getLogger(__name__).exception('Falha ao ler a porta USB configurada para o ESP32.')
        return False

    if not porta:
        logging.getLogger(__name__).error('Abertura IoT bloqueada: configure a porta USB/COM do ESP32.')
        return False

    with _iot_serial_lock:
        try:
            import serial

            if (
                _iot_serial_connection is None
                or not _iot_serial_connection.is_open
                or _iot_serial_port != porta
            ):
                if _iot_serial_connection is not None and _iot_serial_connection.is_open:
                    _iot_serial_connection.close()
                connection = serial.Serial()
                connection.port = porta
                connection.baudrate = 115200
                connection.timeout = 3
                connection.write_timeout = 2
                connection.dtr = _porta_usb_nativa(porta)
                connection.rts = False
                connection.open()
                _iot_serial_connection = connection
                _iot_serial_port = porta
                time.sleep(1)

            connection = _iot_serial_connection
            connection.reset_input_buffer()
            connection.write(b'PING\n')
            connection.flush()
            resposta = connection.readline().decode('ascii', errors='ignore').strip()
            if resposta != 'PONG ACERVO-KIOSK':
                raise RuntimeError(f'Resposta USB inesperada do ESP32: {resposta or "sem resposta"}')

            connection.write(b'OPEN\n')
            connection.flush()
            resposta = connection.readline().decode('ascii', errors='ignore').strip()
            if resposta != 'OK OPEN':
                raise RuntimeError(f'O ESP32 nao confirmou a abertura: {resposta or "sem resposta"}')
            return True
        except Exception:
            logging.getLogger(__name__).exception('Falha ao acionar a fechadura pelo ESP32 USB na porta %s.', porta)
            if _iot_serial_connection is not None:
                try:
                    _iot_serial_connection.close()
                except Exception:
                    pass
            _iot_serial_connection = None
            _iot_serial_port = None
            return False
