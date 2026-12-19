import pytest
from scripts import trade_host


def test_third_student_receives_a_private_fixture_code(tmp_path):
    trade_host.deliver_classroom_code(tmp_path, "test.stuC@student.must.edu.mo", "123456")
    assert (tmp_path / "stuC.code").read_text() == "123456"
    with pytest.raises(ValueError):
        trade_host.deliver_classroom_code(tmp_path, "different@student.must.edu.mo", "123456")
    assert list(tmp_path.iterdir()) == [tmp_path / "stuC.code"]
