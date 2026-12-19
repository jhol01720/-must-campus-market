"""Build an explicitly labeled classroom response (synthetic clip)."""

from PIL import Image, ImageDraw, ImageOps
import av
import sys

source, dest = sys.argv[1:]
with Image.open(source) as f:
    img = ImageOps.fit(f.convert("RGB"), (640, 360))
with av.open(dest, "w") as output:
    stream = output.add_stream("libx264", rate=8)
    stream.width, stream.height, stream.pix_fmt = 640, 360, "yuv420p"
    for i in range(16):
        inset = i * 2
        frame = img.crop((inset, inset, 640 - inset, 360 - inset)).resize((640, 360))
        draw = ImageDraw.Draw(frame)
        draw.rectangle((0, 0, 640, 49), fill="white")
        draw.text(
            (16, 8),
            "CLASSROOM RESPONSE FIXTURE",
            fill="black",
            font_size=22,
        )
        for packet in stream.encode(av.VideoFrame.from_image(frame)):
            output.mux(packet)
    for packet in stream.encode():
        output.mux(packet)
