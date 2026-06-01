import pytest
from agentybenchy.adapters._stubs import OpenCodeAdapter, KimiAdapter

@pytest.mark.parametrize("cls", [OpenCodeAdapter, KimiAdapter])
def test_stub_command_raises_notimplemented(cls, tmp_path):
    with pytest.raises(NotImplementedError):
        cls().command(tmp_path)
