from fractions import Fraction

import av
import numpy as np
import pytest


@pytest.fixture(scope="session")
def sample_video(tmp_path_factory):
    """A 2-second 320x240 test video (moving square), written with an encoder that ships with PyAV."""
    path = tmp_path_factory.mktemp("video") / "sample.mp4"
    with av.open(str(path), "w") as out:
        st = out.add_stream("mpeg4", rate=10)
        st.codec_context.width, st.codec_context.height, st.codec_context.pix_fmt = 320, 240, "yuv420p"
        for i in range(20):
            img = np.zeros((240, 320, 3), np.uint8)
            img[100:140, 10 + i * 12:50 + i * 12] = 255
            frame = av.VideoFrame.from_ndarray(img, format="bgr24")
            frame.pts, frame.time_base = i, Fraction(1, 10)
            for pkt in st.encode(frame):
                out.mux(pkt)
        for pkt in st.encode():
            out.mux(pkt)
    return path
