import io

from PIL import Image

from wedsnap_uploader import UploadError, Watcher


def jpeg_bytes(seed=0):
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (seed % 255, 10, 10)).save(buf, "JPEG")
    return buf.getvalue()


class FakeApi:
    def __init__(self):
        self.sent, self.fail = [], 0

    def upload(self, wedding_id, path):
        if self.fail:
            self.fail -= 1
            raise UploadError("network problem")
        self.sent.append(path.name)
        return {"status": "queued"}


class Clock:
    t = 1000.0
    def __call__(self): return self.t


def make(tmp_path, api=None):
    clock = Clock()
    return Watcher(api or FakeApi(), "w1", tmp_path / "in", tmp_path / "state.json", stable_seconds=3, clock=clock), clock


def test_waits_for_file_to_finish_copying(tmp_path):
    (tmp_path / "in").mkdir()
    w, clock = make(tmp_path)
    f = tmp_path / "in" / "a.jpg"
    f.write_bytes(jpeg_bytes()[:100])             # half-written
    w.scan(); clock.t += 2; w.scan()
    f.write_bytes(jpeg_bytes())                   # still growing: timer restarts
    clock.t += 2; w.scan(); clock.t += 2; w.scan()
    assert w.api.sent == []
    clock.t += 3; w.scan()
    assert w.api.sent == ["a.jpg"]


def test_ignores_non_jpeg_and_corrupt_and_hidden(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "raw.cr3").write_bytes(b"x" * 50)
    (tmp_path / "in" / ".hidden.jpg").write_bytes(jpeg_bytes())
    (tmp_path / "in" / "broken.jpg").write_bytes(b"not a jpeg at all")
    w, clock = make(tmp_path)
    for _ in range(3):
        w.scan(); clock.t += 4
    assert w.api.sent == [] and w.stats["rejected"] == 1


def test_no_duplicates_and_survives_restart(tmp_path):
    (tmp_path / "in").mkdir()
    data = jpeg_bytes(5)
    (tmp_path / "in" / "a.jpg").write_bytes(data)
    w, clock = make(tmp_path)
    for _ in range(3):
        w.scan(); clock.t += 4
    (tmp_path / "in" / "copy.jpg").write_bytes(data)      # same content, new name
    for _ in range(3):
        w.scan(); clock.t += 4
    assert w.api.sent == ["a.jpg"]
    w2, clock2 = make(tmp_path)                           # new run, same state file
    for _ in range(3):
        w2.scan(); clock2.t += 4
    assert w2.api.sent == []


def test_retries_with_backoff_after_network_error(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.jpg").write_bytes(jpeg_bytes(9))
    api = FakeApi(); api.fail = 2
    w, clock = make(tmp_path, api)
    w.scan(); clock.t += 4; w.scan()                      # attempt 1 fails -> wait 5s
    assert api.sent == [] and w.busy()
    clock.t += 1; w.scan(); assert api.sent == []         # too early
    clock.t += 5; w.scan()                                # attempt 2 fails -> wait 10s
    clock.t += 11; w.scan()
    assert api.sent == ["a.jpg"] and not w.busy()
