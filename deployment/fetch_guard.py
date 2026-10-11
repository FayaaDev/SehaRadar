"""Pin ChangeDetection's HTTP connections to public DNS answers, including redirects."""
import ipaddress
import socket

from urllib3.util import connection


def install():
    original = connection.create_connection

    def public_connection(address, *args, **kwargs):
        host, port = address
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = list(dict.fromkeys(answer[4][0] for answer in answers))
        if not addresses or any(not ipaddress.ip_address(ip).is_global
                                or ipaddress.ip_address(ip).is_multicast for ip in addresses):
            raise OSError("EpiNews blocks private-network source destinations")
        last_error = None
        for ip in addresses:
            try:
                # Connect to the validated numeric address; urllib3 retains the
                # original hostname for Host, certificate validation and TLS SNI.
                return original((ip, port), *args, **kwargs)
            except OSError as exc:
                last_error = exc
        raise last_error

    connection.create_connection = public_connection
