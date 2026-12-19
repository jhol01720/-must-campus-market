from pathlib import Path

import pytest

from gateway.media import MediaStore


@pytest.mark.parametrize(
    ("owners", "repeat", "missing", "error", "message"),
    [
        pytest.param([], False, False, None, "", id="P1-empty"),
        pytest.param([1] * 4, False, False, ValueError, "最多三张", id="P2-four"),
        pytest.param([1], True, False, ValueError, "不同照片", id="P3-duplicate"),
        pytest.param([2], False, False, PermissionError, "其他用户", id="P4-other"),
        pytest.param([1], False, True, ValueError, "文件缺失", id="P5-missing"),
        pytest.param([1], False, False, None, "", id="P6-one"),
        pytest.param([1] * 3, False, False, None, "", id="three-valid"),
        pytest.param([1, 2], False, False, PermissionError, "其他用户", id="second-other"),
    ],
)
def test_owned_paths(tmp_path, owners, repeat, missing, error, message):
    media = MediaStore(tmp_path)
    photo = (Path(__file__).parent / "fixtures" / "book.jpg").read_bytes()
    refs = [media.save(photo, owner) for owner in owners]
    if repeat:
        refs.append(refs[0])
    if missing:
        media.path(refs[0]).unlink()

    if error is None:
        media.owned(refs, 1)
    else:
        with pytest.raises(error, match=message):
            media.owned(refs, 1)
