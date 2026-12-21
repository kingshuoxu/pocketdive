import io
from email.message import Message
import unittest

from tools.ios_acceptance import jpeg_parts


class Response(io.BytesIO):
    status = 200

    def __init__(self, body, boundary):
        super().__init__(body)
        self.headers = Message()
        self.headers["Content-Type"] = f"multipart/x-mixed-replace; boundary={boundary}"


def part(jpeg, separator=b"\r\n"):
    return (b"--BoundaryString\r\nContent-type: image/jpeg\r\nContent-Length: "
            + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + separator)


class MjpegWireTest(unittest.TestCase):
    def test_wda_and_standard_multipart_framing(self):
        frames = [b"\xff\xd8" + bytes([n]) + b"\xff\xd9" for n in range(3)]
        for parameter, separator in (("--BoundaryString", b"\r\n\r\n"),
                                     ("BoundaryString", b"\r\n")):
            with self.subTest(parameter=parameter):
                body = b"".join(part(jpeg, separator) for jpeg in frames)
                result = jpeg_parts(Response(body, parameter))
                self.assertEqual([next(result) for _ in frames], frames)
                with self.assertRaisesRegex(RuntimeError, "connection ended"):
                    next(result)

    def test_truncated_frame_is_not_counted(self):
        jpeg = b"\xff\xd8test\xff\xd9"
        result = jpeg_parts(Response(part(jpeg)[:-4], "--BoundaryString"))
        with self.assertRaisesRegex(RuntimeError, "truncated"):
            next(result)
