"""Run in the ChangeDetection image: python /checks/check_fetch_guard.py."""
import socket
import sys
from unittest.mock import patch

sys.path.insert(0, "/app")
from urllib3.util import connection
from fetch_guard import install


original = connection.create_connection
try:
    with patch.object(connection, "create_connection") as connect:
        connect.return_value = "connected"
        install()
        guarded = connection.create_connection
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "224.0.0.1"):
            with patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", (ip, 80))]):
                try:
                    guarded(("public.example", 80))
                    raise AssertionError("Private destination allowed")
                except OSError:
                    pass
        connect.assert_not_called()
        with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]):
            assert guarded(("public.example", 443), timeout=3) == "connected"
            connect.assert_called_once_with(("93.184.216.34", 443), timeout=3)
finally:
    connection.create_connection = original
print("PASS: private destinations blocked and public DNS pinned at connection boundary")
