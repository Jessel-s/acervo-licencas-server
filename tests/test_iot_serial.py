import sys
import types
import unittest
from contextlib import nullcontext
from unittest.mock import patch

from flask import Flask, session

import utils


class FakeSerial:
    def __init__(self, responses=None):
        self.port = None
        self.baudrate = None
        self.timeout = None
        self.write_timeout = None
        self.dtr = None
        self.rts = None
        self.is_open = False
        self.commands = []
        self.responses = list(responses or [])

    def open(self):
        self.is_open = True

    def close(self):
        self.is_open = False

    def reset_input_buffer(self):
        self.responses.clear()

    def write(self, data):
        self.commands.append(data)
        response = {
            b"PING\n": b"PONG ACERVO-KIOSK\n",
            b"OPEN\n": b"OK OPEN\n",
        }.get(data, b"ERR UNKNOWN_COMMAND\n")
        self.responses.append(response)

    def flush(self):
        pass

    def readline(self):
        return self.responses.pop(0) if self.responses else b""


class FakeConfigSession:
    def __init__(self, port):
        self.port = port

    def get(self, _model, key):
        if key == "porta_serial_iot" and self.port:
            return types.SimpleNamespace(valor=self.port)
        return None


class IotSerialTests(unittest.TestCase):
    def setUp(self):
        self.flask_app = Flask(__name__)
        self.flask_app.secret_key = "test-only-key"
        self.previous_connection = utils._iot_serial_connection
        self.previous_port = utils._iot_serial_port
        utils._iot_serial_connection = None
        utils._iot_serial_port = None

    def tearDown(self):
        if utils._iot_serial_connection and utils._iot_serial_connection.is_open:
            utils._iot_serial_connection.close()
        utils._iot_serial_connection = self.previous_connection
        utils._iot_serial_port = self.previous_port

    def run_with_fake_serial(self, fake_serial, port="COM_TEST", iot_enabled=True):
        fake_module = types.ModuleType("serial")
        fake_module.Serial = lambda: fake_serial
        fake_application = types.ModuleType("app")
        fake_application.app = types.SimpleNamespace(app_context=lambda: nullcontext())
        fake_database = types.SimpleNamespace(session=FakeConfigSession(port))

        with (
            patch.dict(sys.modules, {"serial": fake_module, "app": fake_application}),
            patch.object(utils, "db", fake_database),
            patch.object(utils.time, "sleep"),
            self.flask_app.test_request_context("/")
        ):
            session["modules"] = {"iot": iot_enabled}
            return utils.trigger_iot_relay()

    def test_sends_ping_then_open_and_requires_acknowledgements(self):
        fake_serial = FakeSerial()

        result = self.run_with_fake_serial(fake_serial)

        self.assertTrue(result)
        self.assertEqual(fake_serial.port, "COM_TEST")
        self.assertEqual(fake_serial.baudrate, 115200)
        self.assertEqual(fake_serial.commands, [b"PING\n", b"OPEN\n"])

    def test_does_not_report_open_when_esp32_does_not_acknowledge(self):
        fake_serial = FakeSerial()
        fake_serial.write = lambda data: fake_serial.commands.append(data)

        result = self.run_with_fake_serial(fake_serial)

        self.assertFalse(result)
        self.assertFalse(fake_serial.is_open)
        self.assertEqual(fake_serial.commands, [b"PING\n"])

    def test_native_usb_port_opens_with_dtr_on(self):
        fake_serial = FakeSerial()
        with patch.object(utils, "_porta_usb_nativa", return_value=True):
            result = self.run_with_fake_serial(fake_serial)
        self.assertTrue(result)
        self.assertTrue(fake_serial.dtr)
        self.assertFalse(fake_serial.rts)

    def test_usb_serial_converter_keeps_dtr_off_to_avoid_resetting_the_board(self):
        fake_serial = FakeSerial()
        with patch.object(utils, "_porta_usb_nativa", return_value=False):
            result = self.run_with_fake_serial(fake_serial)
        self.assertTrue(result)
        self.assertFalse(fake_serial.dtr)

    def test_does_not_open_when_iot_module_is_disabled(self):
        fake_serial = FakeSerial()

        result = self.run_with_fake_serial(fake_serial, iot_enabled=False)

        self.assertFalse(result)
        self.assertEqual(fake_serial.commands, [])

    def test_does_not_open_when_serial_port_is_not_configured(self):
        fake_serial = FakeSerial()

        result = self.run_with_fake_serial(fake_serial, port="")

        self.assertFalse(result)
        self.assertEqual(fake_serial.commands, [])


if __name__ == "__main__":
    unittest.main()
