"""Reading pictures and writing the lists."""
import csv

import numpy as np
from PIL import Image

from photocurator import imaging, outputs


def test_16_bit_scans_are_not_all_white(tmp_path):
    ramp = np.linspace(0, 65535, 64 * 64).reshape(64, 64).astype(np.uint16)
    Image.fromarray(ramp).save(tmp_path / "scan.png")
    img, w, h, _ = imaging.load_for_analysis(str(tmp_path / "scan.png"))
    a = np.asarray(img)
    assert (w, h) == (64, 64) and a.min() < 5 and a.max() > 250 and 100 < a.mean() < 155


def test_see_through_pictures_get_a_white_background(tmp_path):
    Image.new("RGBA", (8, 8), (0, 0, 0, 0)).save(tmp_path / "clear.png")
    assert imaging.load_for_analysis(str(tmp_path / "clear.png"))[0].getpixel((3, 3)) == (255, 255, 255)


def test_print_copies_are_upright_and_full_size(tmp_path):
    exif = Image.Exif()
    exif[274] = 6                    # the camera was held on its side
    Image.new("RGB", (40, 30), "red").save(tmp_path / "a.jpg", exif=exif.tobytes())
    imaging.make_print_copy(str(tmp_path / "a.jpg"), tmp_path / "out" / "a.jpg")
    with Image.open(tmp_path / "out" / "a.jpg") as im:
        assert im.size == (30, 40) and im.getexif().get(274) == 1


def test_lists_cannot_run_formulas_and_survive_a_locked_file(tmp_path, monkeypatch):
    said = []
    p = tmp_path / "Delete list.csv"
    outputs.write_csv(p, ["Photo", "Size"], [["=cmd|' /C calc'!A0.jpg", -5]], said.append)
    with open(p, encoding="utf-8-sig", newline="") as f:
        assert list(csv.reader(f))[1] == ["'=cmd|' /C calc'!A0.jpg", "-5"]

    def locked(*a):
        raise PermissionError("open in Excel")
    monkeypatch.setattr(outputs.os, "replace", locked)
    outputs.write_csv(p, ["Photo"], [["new"]], said.append)       # must not stop the run
    assert said and "Delete list.csv" in said[0]
    assert [x.name for x in tmp_path.iterdir()] == ["Delete list.csv"]
