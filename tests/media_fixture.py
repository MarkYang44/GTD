"""Two distinct tones and a second default track for local export tests."""
import subprocess


def sample(path):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=2",
                    "-f", "lavfi", "-i", "sine=frequency=310:duration=2", "-f", "lavfi", "-i",
                    "sine=frequency=970:duration=2", "-map", "0:v", "-map", "1:a", "-map", "2:a",
                    "-disposition:a:0", "0", "-disposition:a:1", "default",
                    "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=zho",
                    "-c:v", "mpeg4", "-g", "120", "-q:v", "2", "-c:a", "aac", path], check=True, timeout=25)
