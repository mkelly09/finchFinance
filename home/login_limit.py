import ipaddress


def client_ip(request):
    """Return the visitor's address, used to count failed logins.

    Behind Cloudflare every request reaches Django from the same local address. Cloudflare puts
    the real one in CF-Connecting-IP and overwrites any value the visitor sends.
    """
    raw = request.META.get("HTTP_CF_CONNECTING_IP") or request.META.get("REMOTE_ADDR")
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return None
    if ip.version == 6:
        # One IPv6 customer controls a whole /64, so count it as a single visitor.
        return str(ipaddress.ip_network((ip, 64), strict=False).network_address)
    return str(ip)
