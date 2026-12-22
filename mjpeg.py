"""Strict length-delimited MJPEG reader shared between the driver and test harness."""

def jpeg_parts(response):
    """Read only length-delimited JPEG parts from the dedicated test endpoint."""
    if response.status != 200 or response.headers.get_content_type() != "multipart/x-mixed-replace":
        raise RuntimeError("WDA did not return an MJPEG multipart stream")
    boundary = response.headers.get_param("boundary")
    if not boundary or len(boundary) > 100:
        raise RuntimeError("missing or invalid MJPEG boundary")
    wire = boundary.encode("ascii")
    # WDA includes the delimiter prefix in its boundary parameter.
    markers = {b"--" + wire, wire} if wire.startswith(b"--") else {b"--" + wire}
    while True:
        # WDA 11.4.1 writes CRLF CRLF after each JPEG; standard senders
        # only need one separator. EOF is not a separator.
        for _ in range(3):
            raw = response.readline(256)
            if not raw:
                raise RuntimeError("MJPEG connection ended before the next frame")
            if raw not in {b"\r\n", b"\n"}:
                break
        line = raw.strip()
        if line not in markers:
            raise RuntimeError(f"MJPEG sent an unexpected boundary: {line[:120]!r}")
        headers = {}
        for _ in range(12):
            line = response.readline(1024)
            if line in {b"\r\n", b"\n"}:
                break
            key, _, value = line.strip().partition(b":")
            headers[key.lower()] = value.strip()
        else:
            raise RuntimeError("MJPEG part headers exceeded limit")
        length = int(headers.get(b"content-length", b"0"))
        if headers.get(b"content-type", b"").lower() != b"image/jpeg" or not 0 < length <= 8_000_000:
            raise RuntimeError("invalid JPEG headers")
        data = response.read(length)
        if len(data) != length or not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
            raise RuntimeError("truncated or invalid JPEG")
        yield data

