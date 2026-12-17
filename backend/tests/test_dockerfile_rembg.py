from pathlib import Path

import pytest

DOCKERIGNORE = Path(__file__).resolve().parents[1] / ".dockerignore"


@pytest.mark.parametrize("pattern", [".env", ".env.*"])
def test_build_context_leaves_out_secrets(pattern):
    # `COPY . .` would otherwise bake a developer's .env into the image
    assert DOCKERIGNORE.exists(), "backend/.dockerignore must exist"
    assert pattern in DOCKERIGNORE.read_text().split()
